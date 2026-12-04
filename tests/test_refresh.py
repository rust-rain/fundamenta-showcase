from copy import deepcopy
from datetime import timedelta
from threading import Event

from fundamenta.domain.models import CompanyInput
from fundamenta.ingestion.holdings import parse_issuer
from fundamenta.ingestion.yfinance_adapter import ProviderRateLimited, ProviderUnavailable
from fundamenta.pipeline import Screener, Universe, now


def company(ticker):
    return CompanyInput(ticker=ticker, name=f"Synthetic {ticker}")


def test_refresh_coalesces_reuses_cache_and_retains_stale_values(engine):
    started = Event()
    release = Event()

    def blocked(ticker):
        started.set()
        assert release.wait(5)
        return company(ticker)

    engine.company_fetch.side_effect = blocked
    future, accepted = engine.start()
    assert accepted and started.wait(5)
    try:
        assert engine.status()["running"]
        assert engine.start(force=True) == (future, False)
    finally:
        release.set()
    assert future.result(timeout=5)["loaded"] == 1
    assert engine.start() == (None, False)
    original = engine.overview()["rows"][0]
    assert original["status"] == "Live-sourced"
    with engine.lock:
        engine.state["companies"]["NVDA"]["fetched_at"] = (now() - timedelta(days=2)).isoformat()

    engine.company_fetch.side_effect = ProviderUnavailable("test outage")
    failed, accepted = engine.start()
    assert accepted and failed.result(timeout=5)["failed"] == 1
    stale = engine.overview()["rows"][0]
    assert stale["status"] == "Stale"
    assert stale["source"] == original["source"]
    assert stale["fetched_at"] != original["fetched_at"]
    assert "test outage" in stale["warnings"]
    assert engine.start() == (None, False)
    reopened = Screener(engine.repository, engine.universe, pause=lambda _: None)
    try:
        assert reopened.overview()["rows"][0]["status"] == "Stale"
        assert not reopened.status()["running"]
    finally:
        reopened.close()


def test_yahoo_rate_limit_stops_following_requests(engine):
    engine.universe = Universe((), ("ONE", "TWO"), {})
    engine.company_fetch.side_effect = ProviderRateLimited("Yahoo Finance rate limit")
    future, _ = engine.start()
    assert future.result(timeout=5)["failed"] == 2
    engine.company_fetch.assert_called_once_with("ONE")
    assert "cooldown" in engine.overview()["rows"][1]["warnings"]


def test_holdings_include_overlap_unmapped_partial_and_cash(engine, fixtures_dir):
    engine.universe = Universe(("BUG", "SMH"), ("SYNTA",), {"KR0000000002": "000660.KS"})
    smh = parse_issuer((fixtures_dir / "vaneck_sample.json").read_text(), "SMH")
    bug = parse_issuer((fixtures_dir / "globalx_sample.csv").read_text(), "BUG")
    partial = {**bug, "holdings": bug["holdings"][:1], "coverage": "partial",
               "as_of": None, "known_total": 2, "warning": "synthetic partial feed"}
    engine.issuer_fetch.side_effect = [ProviderRateLimited("issuer HTTP 429"), smh]
    engine.partial_fetch.side_effect = None
    engine.partial_fetch.return_value = partial
    engine.company_fetch.side_effect = company
    future, _ = engine.start()
    assert future.result(timeout=5)["partial"] == 1

    overview = engine.overview()
    assert len(overview["rows"]) == 3
    assert engine.company_fetch.call_count == 2
    syn = next(row for row in overview["rows"] if row["ticker"] == "SYNTA")
    assert {item["fund"]: item["weight_pct"] for item in syn["memberships"]} == {"BUG": 49.5, "SMH": 59.7}
    unmapped = next(row for row in overview["rows"] if row["ticker"] is None)
    assert unmapped["status"] == "Unmapped listing"
    assert unmapped["memberships"][0]["weight_pct"] == 10.1
    assert [row.ticker for row in engine.normalized_rows(fund="BUG")] == ["SYNTA"]
    assert overview["funds"][0]["as_of"] is None
    assert overview["funds"][0]["known_total"] == 2
    assert overview["funds"][1]["other"] == [{"name": "Synthetic cash", "weight_pct": 0.1}]


def test_worse_issuer_disclosure_keeps_last_complete_snapshot(engine, fixtures_dir):
    engine.universe = Universe(("SMH",), (), {})
    complete = parse_issuer((fixtures_dir / "vaneck_sample.json").read_text(), "SMH")
    older = {**deepcopy(complete), "as_of": "2025-11-01"}
    engine.issuer_fetch.side_effect = [complete, older]
    engine.company_fetch.side_effect = company
    future, _ = engine.start()
    future.result(timeout=5)
    with engine.lock:
        engine.state["funds"]["SMH"]["fetched_at"] = (now() - timedelta(days=2)).isoformat()
    second, _ = engine.start()
    assert second.result(timeout=5)["failed"] == 1
    fund = engine.overview()["funds"][0]
    assert fund["stale"] and fund["coverage"] == "complete"
    assert fund["as_of"] == "2025-12-03"
    assert "older" in fund["error"]


def test_matching_ticker_does_not_merge_conflicting_security_identifiers(engine, fixtures_dir):
    engine.universe = Universe(("BUG", "SMH"), (), {})
    smh = parse_issuer((fixtures_dir / "vaneck_sample.json").read_text(), "SMH")
    bug = parse_issuer((fixtures_dir / "globalx_sample.csv").read_text(), "BUG")
    bug["holdings"][0]["isin"] = "XS0000000010"
    engine.issuer_fetch.side_effect = [bug, smh]
    engine.company_fetch.side_effect = company
    future, _ = engine.start()
    future.result(timeout=5)
    rows = engine.overview()["rows"]
    assert sum(row["ticker"] == "SYNTA" for row in rows) == 1
    assert any(row["ticker"] is None and row["company_name"] == "Synthetic Systems" for row in rows)
