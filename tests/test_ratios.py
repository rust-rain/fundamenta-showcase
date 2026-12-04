import pytest

from fundamenta.domain.calculations import normalize_company
from fundamenta.domain.models import CompanyInput


def metric(inputs, name):
    company = CompanyInput(ticker="SYNTA", name="Synthetic", currency="EUR", metrics=inputs)
    return normalize_company(company, {"USD": 1}).metrics[name]


def annual(value, *, year=2025, end="2025-12-31"):
    return {"annual": {year: value}, "annual_periods": {year: end}}


@pytest.mark.parametrize(("fcf", "debt", "expected", "warning"), [
    (10, 0, 0, None),
    (10, 50, 5, None),
    (0, 50, None, "non_positive_free_cash_flow"),
    (-2, 50, None, "non_positive_free_cash_flow"),
    (None, 50, None, "missing_aligned_fiscal_year_inputs"),
    (10, -5, None, "invalid_negative_debt"),
    (float("nan"), 50, None, "missing_aligned_fiscal_year_inputs"),
])
def test_debt_to_fcf_has_meaningful_edge_cases(fcf, debt, expected, warning):
    result = metric({"total_debt": annual(debt), "free_cash_flow": annual(fcf)}, "debt_to_fcf")
    assert result.value == expected
    assert result.warnings == ([warning] if warning else [])


@pytest.mark.parametrize(("revenue", "fcf", "expected"), [(10, -2, -20), (10, 0, 0), (0, 4, None), (-1, 4, None)])
def test_fcf_margin_requires_positive_revenue(revenue, fcf, expected):
    result = metric({"revenue": annual(revenue), "free_cash_flow": annual(fcf)}, "fcf_margin_pct")
    assert result.value == expected


def test_ratios_refuse_mismatched_fiscal_dates_and_do_not_mix_periods():
    results = [
        metric({"revenue": annual(50), "free_cash_flow": annual(10, end="2025-09-30")}, "fcf_margin_pct"),
        metric({"revenue": annual(50), "free_cash_flow": {"annual": {2025: 10}}}, "fcf_margin_pct"),
        metric({"revenue": annual(50), "free_cash_flow": annual(10, year=2024, end="2024-12-31")}, "fcf_margin_pct"),
    ]
    assert [row.value for row in results] == [None] * 3
    assert [row.warnings[0] for row in results] == [
        "mismatched_fiscal_period_ends", "missing_fiscal_period_ends", "missing_aligned_fiscal_year_inputs",
    ]


def test_growth_does_not_skip_years_or_compare_materially_different_periods():
    gap = {"annual": {2025: 100, 2023: 50}}
    different = {"annual": {2025: 100, 2024: 50},
                 "annual_periods": {2025: "2025-06-30", 2024: "2024-12-31"}}
    assert metric({"revenue": gap}, "revenue").fy1_yoy_growth is None
    assert "non_comparable_fiscal_years" in metric({"revenue": different}, "revenue").warnings
