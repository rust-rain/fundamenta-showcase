from fundamenta.domain.calculations import normalize_company, yoy_growth
from fundamenta.domain.models import CompanyInput


def test_yoy_growth_positive_discrete_annual():
    assert yoy_growth(120, 100) == 20


def test_yoy_growth_sign_crossing_is_not_meaningful():
    assert yoy_growth(10, -5) is None
    assert yoy_growth(-5, 10) is None


def test_normalize_company_warns_for_incomplete_data_and_derives_delta():
    company = CompanyInput(
        ticker="ABC",
        name="ABC Corp",
        currency="EUR",
        metrics={
            "revenue": {"annual": {2024: 120, 2023: 100}, "ttm": 150, "ttm_prior_year": 100},
            "free_cash_flow": {"annual": {2024: None, 2023: 50}},
        },
    )

    result = normalize_company(company, {"EUR": 1.1})

    assert result.metrics["revenue"].fy1_value_usd == 132
    assert result.metrics["revenue"].fy1_yoy_growth == 20
    assert result.metrics["revenue"].ttm_yoy_growth == 50
    assert result.metrics["revenue"].ttm_growth_minus_fy1_growth == 30
    assert "missing_latest_annual_value" in result.metrics["free_cash_flow"].warnings
    assert result.metrics["free_cash_flow"].fy1_yoy_growth is None
