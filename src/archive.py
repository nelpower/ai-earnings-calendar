"""Outcome archive — append expired events to ``outputs/archive.jsonl``.

Rationale (borrowed from a good line in someone else's checklist): "archive past
catalysts with the actual outcome — builds pattern recognition over time". This
module gives that idea an actual mechanism:

- Each pipeline run, events from the *previous* committed ``events.json`` whose
  local and display dates have passed are recorded in a JSONL file,
  which the daily workflow commits alongside ``events.json``. Outcomes may be
  filled in later, when the exact surrounding regular sessions have closed.
- Earnings events get best-effort EPS and date-aligned regular-session closes.
  Without verified release timing, both comparisons are explicitly hypothetical.
  A sourced replay can select and label the actual timing.
- Failures never block: an event with ``outcome: null`` still gets archived.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
from functools import lru_cache
import time
from pathlib import Path

from src import config
from src.events_model import Event
from src.event_window import is_expired, run_clock

ARCHIVE_NAME = "archive.jsonl"
OUTCOME_GRACE = dt.timedelta(minutes=15)
RETRY_DAYS = 14


@lru_cache(maxsize=1)
def _market_calendar():
    import exchange_calendars as xc

    return xc.get_calendar("XNYS")


def _outcome_sessions(event_date: dt.date, now: dt.datetime) -> dict[str, dt.date] | None:
    """Only exact surrounding sessions, after the last has actually closed."""
    cal = _market_calendar()
    day = event_date.isoformat()
    if cal.is_session(day):
        labels = {"prev": cal.previous_session(day), "on": cal.date_to_session(day),
                  "next": cal.next_session(day)}
    else:
        labels = {"prev": cal.date_to_session(day, direction="previous"),
                  "next": cal.date_to_session(day, direction="next")}
    if now < cal.session_close(labels["next"]).to_pydatetime() + OUTCOME_GRACE:
        return None
    return {key: value.date() for key, value in labels.items()}


def _as_float(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _earnings_outcome(ticker: str, event_date: dt.date,
                      sessions: dict[str, dt.date]) -> dict | None:
    """Best-effort: actual-vs-estimate EPS + closes around the report date.
    Returns whatever it managed to fetch; None only if nothing at all."""
    out: dict = {}
    try:
        import yfinance as yf
    except ImportError:
        return None
    t = yf.Ticker(ticker)
    try:
        eh = t.earnings_history
        if eh is not None and len(eh) > 0:
            eh = eh.sort_index()
            for idx, row in eh.iterrows():
                d = dt.date.fromisoformat(str(idx)[:10])
                if d == event_date:
                    out["eps_actual"] = _as_float(row.get("epsActual"))
                    out["eps_estimate"] = _as_float(row.get("epsEstimate"))
                    out["reported_date"] = str(idx)[:10]
                    break
    except Exception as exc:  # noqa: BLE001
        print(f"[archive] {ticker}: eps lookup failed ({exc})")
    try:
        hist = t.history(start=sessions["prev"].isoformat(),
                         end=(sessions["next"] + dt.timedelta(days=1)).isoformat(),
                         auto_adjust=False, prepost=False)
        closes = {}
        for i, c in hist["Close"].items():
            f = _as_float(c)
            if f is not None and f > 0:
                closes[dt.date.fromisoformat(str(i)[:10])] = round(f, 4)
        pt = {key: {"date": day.isoformat(), "close": closes[day]}
              for key, day in sessions.items() if day in closes}
        if pt:
            out["closes"] = pt
            if len(pt) == len(sessions):
                out.update(_reaction_fields(pt))
    except Exception as exc:  # noqa: BLE001
        print(f"[archive] {ticker}: price reaction failed ({exc})")
    return out or None


def _reaction_fields(closes: dict, release_session: str | None = None) -> dict:
    """Separate hypothetical comparisons from a verified earnings reaction."""
    windows = {"bmo": ("prev", "on"), "amc": ("on", "next")}
    fields = {}
    for session, (before, after) in windows.items():
        if release_session is not None and release_session != session:
            continue
        if before not in closes or after not in closes:
            continue
        previous = closes[before]
        following = closes[after]
        pct = round((following["close"] / previous["close"] - 1) * 100, 3)
        fields[f"reaction_pct_if_{session}"] = pct
        if release_session is not None:
            fields["reaction_pct"] = pct
            fields["reaction_window"] = {"from": previous["date"], "to": following["date"]}
    return fields


def _archive_key(event: dict) -> tuple:
    return event.get("date"), event.get("title")


def _fill_outcome(row: dict, now: dt.datetime) -> bool:
    """Return true only when every required close is present and date-aligned."""
    event = row["event"]
    ticker = (event.get("meta") or {}).get("ticker") or next(iter(event.get("tickers", [])), "")
    day = dt.date.fromisoformat(event["date"])
    try:
        sessions = _outcome_sessions(day, now)
        if not sessions:
            return False
        outcome = _earnings_outcome(ticker, day, sessions)
        if outcome:
            row["outcome"] = outcome
        closes = (outcome or {}).get("closes", {})
        return all(closes.get(key, {}).get("date") == value.isoformat()
                   for key, value in sessions.items())
    except Exception as exc:  # one failed outcome cannot erase the rest of the archive
        print(f"[archive] {ticker}: outcome unavailable ({type(exc).__name__})")
        return False


def archive_expired(today: dt.date,
                    outputs_dir: Path = config.OUTPUTS_DIR,
                    throttle: float = 0.0,
                    fetch_outcomes: bool = True,
                    now: dt.datetime | None = None) -> int:
    """Archive expired occurrences and retry recent outcomes after the next close.

    The previous events snapshot must still be on disk when this runs. A row
    can be archived before its post-event close is available, never with a live
    session's quote. Retries update that same row rather than duplicating it.
    """
    now = run_clock(today, now)
    events_path = outputs_dir / config.EVENTS_JSON.name
    arch_path = outputs_dir / ARCHIVE_NAME
    lines = arch_path.read_text(encoding="utf-8").splitlines() if arch_path.exists() else []
    original = list(lines)
    seen = set()
    pending = []
    for index, line in enumerate(lines):
        try:
            row = json.loads(line)
            event = row["event"]
            seen.add(_archive_key(event))
            if row.get("outcome_status") == "pending_completed_sessions":
                pending.append((index, row))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    try:
        previous = json.loads(events_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}

    count = 0
    for e in previous.get("events", []):
        key = _archive_key(e)
        if key in seen or not is_expired(Event.from_dict(e), now):
            continue
        meta = e.get("meta") or {}
        occurrence = ("cancelled" if meta.get("status") == "cancelled" else
                      "date_passed_unverified" if meta.get("date_confirmed") is False else
                      "scheduled_date_passed")
        row = {"archived_at": today.isoformat(), "event": e,
               "occurrence_status": occurrence, "outcome": None}
        if (fetch_outcomes and e.get("category") == "earnings" and occurrence != "cancelled"
                and (meta.get("ticker") or e.get("tickers"))):
            row["outcome_status"] = "pending_completed_sessions"
            pending.append((len(lines), row))
        lines.append(json.dumps(row, ensure_ascii=False))
        seen.add(key)
        count += 1

    if fetch_outcomes:
        for i, (index, row) in enumerate(pending):
            day = dt.date.fromisoformat(row["event"]["date"])
            if (today - day).days > RETRY_DAYS:
                row["outcome_status"] = "missing_completed_sessions"
            elif _fill_outcome(row, now):
                row.pop("outcome_status")
            lines[index] = json.dumps(row, ensure_ascii=False)
            if throttle and i < len(pending) - 1:
                time.sleep(throttle)

    if lines != original:
        tmp = arch_path.with_suffix(".jsonl.tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, arch_path)
    if count:
        print(f"[archive] {count} event(s) archived -> {arch_path.name}")
    return count
