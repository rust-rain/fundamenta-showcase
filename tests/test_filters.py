from fundamenta.domain.calculations import normalize_company
from fundamenta.domain.filters import evaluate_filter
from fundamenta.domain.models import CompanyInput, FilterGroup


def row(ticker="ABC"):
    return normalize_company(
        CompanyInput(
            ticker=ticker,
            name="ABC Corp",
            currency="USD",
            metrics={
                "revenue": {"annual": {2024: 130, 2023: 100}, "ttm": 150, "ttm_prior_year": 100},
                "total_debt": {"annual": {2024: 40, 2023: 60}, "ttm": 40, "ttm_prior_year": 60},
            },
        ),
        {"USD": 1},
    )


def test_nested_and_or_filter_evaluation():
    filter_group = FilterGroup.model_validate(
        {
            "operator": "AND",
            "children": [
                {"type": "criterion", "metric": "revenue", "field": "fy1_yoy_growth", "op": ">=", "value": 25},
                {
                    "type": "group",
                    "operator": "OR",
                    "children": [
                        {"type": "criterion", "metric": "total_debt", "field": "value_usd", "op": "<", "value": 50},
                        {"type": "criterion", "metric": "revenue", "field": "ttm_growth_minus_fy1_growth", "op": ">", "value": 10},
                    ],
                },
            ],
        }
    )

    assert evaluate_filter(row(), filter_group) is True


def test_null_metric_values_do_not_match_criteria():
    filter_group = FilterGroup.model_validate(
        {"children": [{"type": "criterion", "metric": "net_income", "field": "fy1_yoy_growth", "op": ">", "value": 0}]}
    )
    assert evaluate_filter(row(), filter_group) is False
