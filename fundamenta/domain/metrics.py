from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDefinition:
    key: str
    label: str
    source_statement: str
    source_field: str
    normalize_to_usd: bool = True
    supports_growth: bool = True
    unit: str = "USD"
    inputs: tuple[str, ...] = ()
    scale: int = 1
    formula: str | None = None
    basis: str | None = None
    warning_reasons: tuple[str, ...] = ()


METRIC_REGISTRY: dict[str, MetricDefinition] = {
    "revenue": MetricDefinition("revenue", "Revenue", "income_statement", "Total Revenue"),
    "net_income": MetricDefinition("net_income", "Net income", "income_statement", "Net Income"),
    "free_cash_flow": MetricDefinition("free_cash_flow", "Free cash flow", "cash_flow", "Free Cash Flow"),
    "capex": MetricDefinition("capex", "Capex", "cash_flow", "Capital Expenditure"),
    "total_debt": MetricDefinition("total_debt", "Total debt", "balance_sheet", "Total Debt"),
    "debt_to_fcf": MetricDefinition(
        "debt_to_fcf", "Debt / FCF (FY)", "derived", "value",
        normalize_to_usd=False, supports_growth=False, unit="×",
        inputs=("total_debt", "free_cash_flow"),
        formula="Fiscal year-end debt / fiscal year free cash flow",
        basis="Latest fiscal year, with aligned dated inputs",
        warning_reasons=("missing or mismatched periods", "unknown currency", "non-positive FCF", "negative debt"),
    ),
    "fcf_margin_pct": MetricDefinition(
        "fcf_margin_pct", "FCF margin (FY)", "derived", "value",
        normalize_to_usd=False, supports_growth=False, unit="%",
        inputs=("free_cash_flow", "revenue"), scale=100,
        formula="100 × fiscal year free cash flow / fiscal year revenue",
        basis="Latest fiscal year, with aligned dated inputs",
        warning_reasons=("missing or mismatched periods", "unknown currency", "non-positive revenue"),
    ),
}


def list_metric_definitions() -> list[dict[str, object]]:
    return [definition.__dict__ for definition in METRIC_REGISTRY.values()]
