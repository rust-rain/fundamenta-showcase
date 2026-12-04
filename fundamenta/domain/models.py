from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Literal


@dataclass
class MetricInput:
    annual: dict[int, float | None] = field(default_factory=dict)
    ttm: float | None = None
    ttm_prior_year: float | None = None

    annual_periods: dict[int, str] = field(default_factory=dict)
    ttm_period_end: str | None = None

    @classmethod
    def from_raw(cls, raw: "MetricInput | dict[str, Any] | None") -> "MetricInput":
        if isinstance(raw, cls):
            return raw
        raw = raw or {}
        annual = {int(year): value for year, value in raw.get("annual", {}).items()}
        return cls(
            annual=annual, ttm=raw.get("ttm"), ttm_prior_year=raw.get("ttm_prior_year"),
            annual_periods={int(year): value for year, value in raw.get("annual_periods", {}).items()},
            ttm_period_end=raw.get("ttm_period_end"),
        )

    def model_dump(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class CompanyInput:
    ticker: str
    name: str
    currency: str = "USD"
    metrics: dict[str, MetricInput] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.ticker = self.ticker.upper()
        self.currency = self.currency.upper()
        self.metrics = {key: MetricInput.from_raw(value) for key, value in self.metrics.items()}

    @classmethod
    def model_validate(cls, raw: dict[str, Any]) -> "CompanyInput":
        return cls(**raw)

    def model_dump(self) -> dict[str, Any]:
        return {"ticker": self.ticker, "name": self.name, "currency": self.currency, "metrics": {k: v.model_dump() for k, v in self.metrics.items()}}


@dataclass
class MetricResult:
    value: float | None = None
    period_end: str | None = None
    ttm_period_end: str | None = None
    value_usd: float | None = None
    fy1_year: int | None = None
    fy1_value_usd: float | None = None
    fy2_year: int | None = None
    fy2_value_usd: float | None = None
    fy1_yoy_growth: float | None = None
    ttm_value_usd: float | None = None
    ttm_prior_year_value_usd: float | None = None
    ttm_yoy_growth: float | None = None
    ttm_growth_minus_fy1_growth: float | None = None
    warnings: list[str] = field(default_factory=list)

    def model_dump(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class CompanyResult:
    ticker: str
    name: str
    source_currency: str
    metrics: dict[str, MetricResult]
    normalized_currency: Literal["USD"] = "USD"
    warnings: list[str] = field(default_factory=list)

    def model_dump(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "name": self.name,
            "source_currency": self.source_currency,
            "normalized_currency": self.normalized_currency,
            "metrics": {key: value.model_dump() for key, value in self.metrics.items()},
            "warnings": self.warnings,
        }


@dataclass
class Criterion:
    metric: str
    op: Literal[">", ">=", "<", "<=", "=", "!="]
    value: float
    type: Literal["criterion"] = "criterion"
    field: str = "fy1_yoy_growth"

    @classmethod
    def model_validate(cls, raw: dict[str, Any]) -> "Criterion":
        if raw.get("op") not in {">", ">=", "<", "<=", "=", "!="}:
            raise ValueError("Unsupported operator")
        metric, field = raw["metric"], raw.get("field", "fy1_yoy_growth")
        if not isinstance(metric, str) or not isinstance(field, str):
            raise ValueError("Invalid metric or field")
        value = float(raw["value"])
        if not isfinite(value):
            raise ValueError("Filter values must be finite")
        return cls(metric=metric, field=field, op=raw["op"], value=value)

    def model_dump(self) -> dict[str, Any]:
        return {"type": self.type, "metric": self.metric, "field": self.field, "op": self.op, "value": self.value}


@dataclass
class FilterGroup:
    operator: Literal["AND", "OR"] = "AND"
    children: list["FilterNode"] = field(default_factory=list)
    type: Literal["group"] = "group"

    @classmethod
    def model_validate(cls, raw: "FilterGroup | dict[str, Any] | None", depth: int = 0) -> "FilterGroup":
        if isinstance(raw, cls):
            return raw
        if depth > 12:
            raise ValueError("Filter groups may be at most 12 levels deep")
        raw = raw or {}
        operator = raw.get("operator", "AND")
        if operator not in {"AND", "OR"}:
            raise ValueError("Unsupported group operator")
        children = raw.get("children", [])
        if not isinstance(children, list) or len(children) > 40:
            raise ValueError("Each group must contain at most 40 filter nodes")
        return cls(operator=operator, children=[parse_filter_node(child, depth + 1) for child in children])

    def model_dump(self) -> dict[str, Any]:
        return {"type": self.type, "operator": self.operator, "children": [child.model_dump() for child in self.children]}


FilterNode = Criterion | FilterGroup


def parse_filter_node(raw: FilterNode | dict[str, Any], depth: int = 0) -> FilterNode:
    if isinstance(raw, (Criterion, FilterGroup)):
        return raw
    if raw.get("type") == "criterion" or "metric" in raw:
        return Criterion.model_validate(raw)
    return FilterGroup.model_validate(raw, depth)


@dataclass
class ScreenRequest:
    filter: FilterGroup | None = None
    tickers: list[str] | None = None

    @classmethod
    def model_validate(cls, raw: dict[str, Any]) -> "ScreenRequest":
        filter_raw = raw.get("filter")
        return cls(filter=FilterGroup.model_validate(filter_raw) if filter_raw else None, tickers=raw.get("tickers"))


@dataclass
class ScreenResponse:
    rows: list[CompanyResult]
    total: int
    matched: int

    def model_dump(self) -> dict[str, Any]:
        return {"rows": [row.model_dump() for row in self.rows], "total": self.total, "matched": self.matched}


@dataclass
class SavedFilter:
    id: str
    name: str
    filter: FilterGroup
    description: str = ""

    def __post_init__(self) -> None:
        self.filter = FilterGroup.model_validate(self.filter)

    @classmethod
    def model_validate(cls, raw: dict[str, Any]) -> "SavedFilter":
        return cls(**raw)

    def model_dump(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "description": self.description, "filter": self.filter.model_dump()}


@dataclass
class SavedFilterCreate:
    name: str
    filter: FilterGroup
    description: str = ""

    def __post_init__(self) -> None:
        self.filter = FilterGroup.model_validate(self.filter)

    @classmethod
    def model_validate(cls, raw: dict[str, Any]) -> "SavedFilterCreate":
        return cls(**raw)

    def model_dump(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "filter": self.filter.model_dump()}
