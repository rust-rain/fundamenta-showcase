from __future__ import annotations

from typing import Any

from .models import CompanyResult

OVERVIEW_COLUMNS = [
    {"key": "ticker", "label": "Ticker", "kind": "text"},
    {"key": "company_name", "label": "Company", "kind": "text"},
    {"key": "debt_to_fcf", "label": "Debt / FCF (FY)", "kind": "multiple"},
    {"key": "fcf_margin_pct", "label": "FCF margin (FY)", "kind": "growth"},
    {"key": "revenue_growth_pct", "label": "Revenue growth (FY YoY)", "kind": "growth"},
    {"key": "revenue_ttm_growth_pct", "label": "Revenue growth (TTM YoY)", "kind": "growth"},
    {"key": "memberships_text", "label": "ETF membership", "kind": "text"},
    {"key": "currency", "label": "Reporting currency", "kind": "text"},
    {"key": "period", "label": "Fiscal period", "kind": "text"},
    {"key": "source", "label": "Fundamentals source", "kind": "text"},
    {"key": "fetched_at", "label": "Data fetched", "kind": "datetime"},
    {"key": "status", "label": "Data status", "kind": "text"},
    {"key": "warnings", "label": "Warnings", "kind": "text"},
]

EXPORT_COLUMNS = [
    *OVERVIEW_COLUMNS,
    {"key": "revenue_usd", "label": "Revenue (USD)", "kind": "money"},
    {"key": "net_income_usd", "label": "Net income (USD)", "kind": "money"},
    {"key": "free_cash_flow_usd", "label": "Free cash flow (USD)", "kind": "money"},
    {"key": "capex_usd", "label": "Capex (USD)", "kind": "money"},
    {"key": "total_debt_usd", "label": "Total debt (USD)", "kind": "money"},
    {"key": "fx_date", "label": "FX observation date", "kind": "text"},
    {"key": "fx_source", "label": "FX source", "kind": "text"},
]


def overview_fields(row: CompanyResult) -> dict[str, Any]:
    revenue = row.metrics["revenue"]
    warnings = list(row.warnings)
    for metric_key in ("revenue", "debt_to_fcf", "fcf_margin_pct"):
        warnings.extend(f"{metric_key}: {warning.replace('_', ' ')}" for warning in row.metrics[metric_key].warnings)
    return {
        "ticker": row.ticker,
        "company_name": row.name,
        "currency": row.source_currency or None,
        "period": revenue.period_end or (str(revenue.fy1_year) if revenue.fy1_year is not None else None),
        "ttm_period_end": revenue.ttm_period_end,
        "debt_to_fcf": row.metrics["debt_to_fcf"].value,
        "fcf_margin_pct": row.metrics["fcf_margin_pct"].value,
        "ratio_periods": {
            key: row.metrics[key].period_end or row.metrics[key].fy1_year
            for key in ("debt_to_fcf", "fcf_margin_pct")
        },
        "revenue_growth_pct": revenue.fy1_yoy_growth,
        "revenue_ttm_growth_pct": revenue.ttm_yoy_growth,
        "ttm_growth_minus_fy1_growth_pct": revenue.ttm_growth_minus_fy1_growth,
        **{f"{key}_usd": row.metrics[key].value_usd
           for key in ("revenue", "net_income", "free_cash_flow", "capex", "total_debt")},
        "warnings": "; ".join(warnings),
    }
