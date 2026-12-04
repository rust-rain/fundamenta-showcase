import json

import pandas as pd
import pytest

from fundamenta.domain.calculations import normalize_company
from fundamenta.ingestion.holdings import parse_issuer, provider_symbol
from fundamenta.ingestion.yfinance_adapter import ProviderUnavailable, read_company


def dataframe(raw):
    data = pd.DataFrame.from_dict(raw, orient="index")
    data.columns = pd.to_datetime(data.columns)
    return data


def statements_from(raw):
    return {key: (dataframe(values), dataframe(raw["quarterly"][key]))
            for key, values in raw["annual"].items()}


def test_yahoo_fixture_preserves_zero_currency_and_separate_periods(fixtures_dir):
    raw = json.loads((fixtures_dir / "yfinance_statements.json").read_text())
    company = read_company("SYNTA", raw["info"], statements_from(raw))
    result = normalize_company(company, {"USD": 1})
    assert result.source_currency == "EUR"
    assert result.metrics["total_debt"].ttm_value_usd is None
    assert company.metrics["total_debt"].ttm == 0
    assert result.metrics["revenue"].value_usd is None
    assert result.metrics["revenue"].fy1_yoy_growth == 20
    assert result.metrics["revenue"].ttm_yoy_growth == 27.08
    assert result.metrics["revenue"].period_end == "2025-12-31"
    assert result.metrics["revenue"].ttm_period_end == "2026-03-31"
    assert result.metrics["debt_to_fcf"].value == 0
    assert result.metrics["fcf_margin_pct"].value == 20


def test_yahoo_does_not_replace_missing_quarter_with_prior_period(fixtures_dir):
    raw = json.loads((fixtures_dir / "yfinance_statements.json").read_text())
    del raw["quarterly"]["income_statement"]["Total Revenue"]["2025-12-31"]
    company = read_company("SYNTA", raw["info"], statements_from(raw))
    assert company.metrics["revenue"].ttm is None
    assert company.metrics["revenue"].ttm_prior_year is None


def test_issuer_replay_checks_coverage_and_retains_unmapped_positions(fixtures_dir):
    vaneck = (fixtures_dir / "vaneck_sample.json").read_text()
    smh = parse_issuer(vaneck, "SMH")
    assert smh["coverage"] == "complete"
    assert smh["known_total"] == 3
    assert smh["total_weight_pct"] == 100
    assert smh["as_of"] == "2025-12-03"
    assert [row["ticker"] for row in smh["holdings"]] == ["SYNTA", "000660.KS", None, None]
    assert smh["holdings"][-1]["asset"] == "Cash"
    assert parse_issuer(vaneck.replace('"59.7"', '"22"'), "SMH")["coverage"] == "partial"

    globalx = (fixtures_dir / "globalx_sample.csv").read_text()
    bug = parse_issuer(globalx, "BUG")
    assert bug["coverage"] == "complete"
    assert [item["ticker"] for item in bug["holdings"]] == ["SYNTA", "0555.HK", None]
    assert provider_symbol("TSM US") == "TSM"
    assert provider_symbol("6055 JP") == "6055.T"
    assert provider_symbol("EXAMPLE UNKNOWN") is None
    with pytest.raises(ProviderUnavailable):
        parse_issuer(globalx.replace('As of,"Dec 03, 2025"', 'missing date'), "BUG")
    with pytest.raises(ProviderUnavailable):
        parse_issuer(vaneck.replace('"SMH"', '"OTHER"'), "SMH")
