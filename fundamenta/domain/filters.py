from __future__ import annotations

from .metrics import METRIC_REGISTRY
from .models import CompanyResult, Criterion, FilterGroup, FilterNode

OPS = {
    ">": lambda left, right: left > right,
    ">=": lambda left, right: left >= right,
    "<": lambda left, right: left < right,
    "<=": lambda left, right: left <= right,
    "=": lambda left, right: left == right,
    "!=": lambda left, right: left != right,
}


def get_metric_field(row: CompanyResult, metric: str, field: str) -> float | None:
    if metric not in METRIC_REGISTRY or metric not in row.metrics:
        return None
    value = getattr(row.metrics[metric], field, None)
    if isinstance(value, (int, float)):
        return float(value)
    return None


def evaluate_criterion(row: CompanyResult, criterion: Criterion) -> bool:
    value = get_metric_field(row, criterion.metric, criterion.field)
    if value is None:
        return False
    return bool(OPS[criterion.op](value, criterion.value))


def evaluate_filter(row: CompanyResult, node: FilterNode | None) -> bool:
    if node is None:
        return True
    if isinstance(node, Criterion):
        return evaluate_criterion(row, node)
    child_results = [evaluate_filter(row, child) for child in node.children]
    if not child_results:
        return True
    if node.operator == "AND":
        return all(child_results)
    return any(child_results)


def filter_rows(rows: list[CompanyResult], filter_group: FilterGroup | None) -> list[CompanyResult]:
    return [row for row in rows if evaluate_filter(row, filter_group)]
