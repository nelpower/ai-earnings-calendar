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
    assert set(got["closes"]) == {"prev", "on"} and got["reaction_pct_if_bmo"] == 2
    assert "reaction_pct_if_amc" not in got
