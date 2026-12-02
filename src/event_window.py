"""Beijing display days are not the event's U.S. market date."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from src import config
from src.events_model import Event

VIEWER = ZoneInfo(config.VIEWER_TZ)
EASTERN = ZoneInfo("America/New_York")
US_DATED = {"earnings", "macro", "fed", "conference", "policy", "ipo", "options", "index"}


def run_clock(today: dt.date | None, now: dt.datetime | None) -> dt.datetime:
    if now is None:
        # Explicit dates are supported for deterministic replays and tests.
        return dt.datetime.combine(today, dt.time(18), VIEWER) if today else dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if today is not None and now.astimezone(VIEWER).date() != today:
        raise ValueError("today and now must agree in the viewer's timezone")
    return now


def display_span(e: Event) -> tuple[dt.date, dt.date]:
    """Inclusive display dates, without rewriting the real date or the ICS UID."""
    start = dt.date.fromisoformat(e.date)
    end = max(start, dt.date.fromisoformat(e.end_date)) if e.end_date else start
    if e.meta.get("viewer_date"):
        day = dt.date.fromisoformat(e.meta["viewer_date"])
        end += day - start
        start = day
    elif not e.end_date and e.time_et:
        try:
            when = dt.datetime.combine(start, dt.time.fromisoformat(e.time_et), EASTERN)
        except ValueError:  # e.g. 盘后, not a confirmed clock time
            pass
        else:
            start = when.astimezone(VIEWER).date()
            end = (when + dt.timedelta(hours=1)).astimezone(VIEWER).date()
    return start, end


def is_expired(e: Event, now: dt.datetime) -> bool:
    _, display_end = display_span(e)
    if display_end >= now.astimezone(VIEWER).date():
        return False
    tz = e.meta.get("event_timezone")
    if tz or e.category in US_DATED:
        local = now.astimezone(ZoneInfo(tz) if tz else EASTERN).date()
        if local <= dt.date.fromisoformat(e.end_date or e.date):
            return False
    return True


def visible_day(e: Event, today: dt.date) -> dt.date:
    """Place still-active carryovers in today's group, retaining real dates."""
    return max(display_span(e)[0], today)
