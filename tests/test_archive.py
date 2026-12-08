"""Tests for the outcome archive (no network — outcome fetch stubbed)."""
import datetime as dt
import json

from src import archive


def _write_events(tmp_path, events):
    (tmp_path / "events.json").write_text(
        json.dumps({"generated": "2026-08-18", "events": events},
                   ensure_ascii=False), encoding="utf-8")


def _events_fixture():
    return [
        {"date": "2026-08-17", "category": "earnings", "title": "TestCo 财报",
         "meta": {"ticker": "TST"}},
        {"date": "2026-08-18", "category": "macro", "title": "CPI 发布", "meta": {}},
        {"date": "2026-08-19", "category": "earnings", "title": "LiveCo 财报",
         "meta": {"ticker": "LIV"}},   # today -> not expired
    ]


def test_archive_expired_writes_jsonl_and_skips_live(tmp_path, monkeypatch):
    _write_events(tmp_path, _events_fixture())
    monkeypatch.setattr(archive, "_earnings_outcome",
                        lambda ticker, d, sessions: {"eps_actual": 1.2, "eps_estimate": 1.0})
    n = archive.archive_expired(dt.date(2026, 8, 19), outputs_dir=tmp_path)
    assert n == 2
    lines = [json.loads(x) for x in
             (tmp_path / "archive.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    titles = {r["event"]["title"] for r in lines}
    assert titles == {"TestCo 财报", "CPI 发布"}          # live event not archived
    earn = next(r for r in lines if r["event"]["title"] == "TestCo 财报")
    assert earn["outcome"]["eps_actual"] == 1.2          # outcome attached
    macro = next(r for r in lines if r["event"]["title"] == "CPI 发布")
    assert macro["outcome"] is None                      # non-earnings: no fetch


def test_archive_is_idempotent_across_runs(tmp_path, monkeypatch):
    _write_events(tmp_path, _events_fixture())
    monkeypatch.setattr(archive, "_earnings_outcome", lambda ticker, d, sessions: None)
    assert archive.archive_expired(dt.date(2026, 8, 19), outputs_dir=tmp_path) == 2
    # second run, same events.json -> nothing new appended
    assert archive.archive_expired(dt.date(2026, 8, 19), outputs_dir=tmp_path) == 0
    lines = (tmp_path / "archive.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_archive_no_events_json_is_noop(tmp_path):
    assert archive.archive_expired(dt.date(2026, 8, 19), outputs_dir=tmp_path) == 0


def test_outcome_failure_never_blocks(tmp_path, monkeypatch):
    _write_events(tmp_path, _events_fixture())

    def boom(ticker, d, sessions):
        raise RuntimeError("yahoo down")
    monkeypatch.setattr(archive, "_earnings_outcome", boom)
    n = archive.archive_expired(dt.date(2026, 8, 19), outputs_dir=tmp_path,
                                fetch_outcomes=True)
    assert n == 2
    lines = [json.loads(x) for x in
             (tmp_path / "archive.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(r["outcome"] is None for r in lines)



def test_outcome_waits_until_next_regular_close_then_retries_in_place(tmp_path, monkeypatch):
    utc = dt.timezone.utc
    event = {"date": "2026-12-01", "category": "earnings", "title": "Credo 财报",
             "tickers": ["CRDO"]}
    _write_events(tmp_path, [event])
    requests = []

    def quotes(ticker, day, sessions):
        requests.append((ticker, sessions))
        # First completed-session lookup still lacks a provider bar. It must
        # stay pending and not substitute the wrong day.
        keys = ("prev", "on") if len(requests) == 1 else ("prev", "on", "next")
        return {"closes": {key: {"date": sessions[key].isoformat(), "close": 100}
                           for key in keys}}

    monkeypatch.setattr(archive, "_earnings_outcome", quotes)
    path = tmp_path / "archive.jsonl"
    assert archive.archive_expired(dt.date(2026, 12, 2), tmp_path,
                                   now=dt.datetime(2026, 12, 1, 16, 6, tzinfo=utc)) == 0
    assert not path.exists()
    assert archive.archive_expired(dt.date(2026, 12, 2), tmp_path,
                                   now=dt.datetime(2026, 12, 2, 15, 0, tzinfo=utc)) == 1
    assert json.loads(path.read_text())["outcome"] is None
    assert requests == []
    assert archive.archive_expired(dt.date(2026, 12, 3), tmp_path,
                                   now=dt.datetime(2026, 12, 2, 21, 14, tzinfo=utc)) == 0
    assert requests == []
    (tmp_path / "events.json").unlink()
    assert archive.archive_expired(dt.date(2026, 12, 3), tmp_path,
                                   now=dt.datetime(2026, 12, 2, 21, 15, tzinfo=utc)) == 0
    assert json.loads(path.read_text())["outcome_status"] == "pending_completed_sessions"
    assert archive.archive_expired(dt.date(2026, 12, 3), tmp_path,
                                   now=dt.datetime(2026, 12, 2, 22, 0, tzinfo=utc)) == 0
    row = json.loads(path.read_text())
    assert "outcome_status" not in row and row["outcome"]["closes"]["next"]["date"] == "2026-12-02"
    assert requests[0] == ("CRDO", {"prev": dt.date(2026, 11, 30),
                                    "on": dt.date(2026, 12, 1), "next": dt.date(2026, 12, 2)})


def test_exact_sessions_honor_holiday_and_early_close():
    utc = dt.timezone.utc
    thanksgiving = dt.date(2026, 11, 26)
    assert archive._outcome_sessions(thanksgiving, dt.datetime(2026, 11, 27, 18, 14, tzinfo=utc)) is None
    assert archive._outcome_sessions(thanksgiving, dt.datetime(2026, 11, 27, 18, 15, tzinfo=utc)) == {
        "prev": dt.date(2026, 11, 25), "next": dt.date(2026, 11, 27)}


def test_use_raw_regular_closes_and_never_substitute_a_different_day(monkeypatch):
    import pandas as pd
    import yfinance

    class Ticker:
        earnings_history = None
        def history(self, **kw):
            assert kw == {"start": "2026-11-30", "end": "2026-12-03",
                          "auto_adjust": False, "prepost": False}
            # The provider unexpectedly omits Dec 2 but sends a later bar.
            return pd.DataFrame({"Close": [100, 102, 110]},
                                index=pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-03"]))

    monkeypatch.setattr(yfinance, "Ticker", lambda _: Ticker())
    dates = {"prev": dt.date(2026, 11, 30), "on": dt.date(2026, 12, 1),
             "next": dt.date(2026, 12, 2)}
    got = archive._earnings_outcome("CRDO", dates["on"], dates)
    assert set(got["closes"]) == {"prev", "on"}
    assert not any(k.startswith("reaction_pct") for k in got)


def test_c3_ai_reports_after_close():
    closes = {"prev": {"date": "2026-12-01", "close": 10.79},
              "on": {"date": "2026-12-02", "close": 10.97},
              "next": {"date": "2026-12-03", "close": 7.19}}
    assert archive._reaction_fields(closes, "amc") == {
        "reaction_pct_if_amc": -34.458, "reaction_pct": -34.458,
        "reaction_window": {"from": "2026-12-02", "to": "2026-12-03"},
    }
    unknown = archive._reaction_fields(closes)
    assert "reaction_pct" not in unknown
    assert "reaction_pct_if_bmo" in unknown and "reaction_pct_if_amc" in unknown


def test_committed_c3_ai_replay_preserves_identity_and_excludes_legacy_value():
    from pathlib import Path

    outputs = Path(archive.__file__).resolve().parents[1] / "outputs"
    rows = [json.loads(line) for line in (outputs / archive.ARCHIVE_NAME).read_text().splitlines()]
    matching = [row for row in rows if row["event"]["meta"].get("event_id")
                == "15463078aba5cf03451b87a2"]
    assert len(matching) == 1
    row = matching[0]
    assert row["event"]["meta"]["ics_uid"] == "2026-12-09-earnings-36c04a042f@ai-earnings-calendar"
    assert row["outcome"]["reaction_pct"] == -34.458
    assert "reaction_pct_if_bmo" not in row["outcome"]
    assert row["outcome"]["closes"]["on"]["close"] == 10.97
