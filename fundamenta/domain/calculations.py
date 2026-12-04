from __future__ import annotations

from datetime import date
from math import isfinite

from .metrics import METRIC_REGISTRY
from .models import CompanyInput, CompanyResult, MetricInput, MetricResult


def number(value: float | None) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return value
    return None


def converted(value: float | None, rate: float | None) -> float | None:
    if value is None or rate is None:
        return None
    return number(round(value * rate, 2))


def yoy_growth(current: float | None, previous: float | None) -> float | None:
    current, previous = number(current), number(previous)
    if current is None or previous is None or previous <= 0 or current < 0:
        return None
    return number(round((current / previous - 1) * 100, 2))


def annual_result(metric: MetricInput, rate: float | None) -> MetricResult:
    years = sorted(metric.annual, reverse=True)
    year = years[0] if years else None
    prior_year = year - 1 if year is not None else None
    current = number(metric.annual.get(year))
    prior = number(metric.annual.get(prior_year))
    period = metric.annual_periods.get(year)
    prior_period = metric.annual_periods.get(prior_year)
    comparable = not (period and prior_period) or 350 <= (
        date.fromisoformat(period) - date.fromisoformat(prior_period)
    ).days <= 380
    growth = yoy_growth(current, prior) if comparable else None
    warnings = []
    if current is None:
        warnings.append("missing_latest_annual_value")
    if prior is None:
        warnings.append("missing_prior_or_consecutive_annual_value")
    elif not comparable:
        warnings.append("non_comparable_fiscal_years")
    elif growth is None:
        warnings.append("fy1_yoy_not_meaningful")

    ttm, ttm_prior = number(metric.ttm), number(metric.ttm_prior_year)
    ttm_growth = yoy_growth(ttm, ttm_prior)
    if ttm is None or ttm_prior is None:
        warnings.append("missing_ttm_comparison")
    elif ttm_growth is None:
        warnings.append("ttm_yoy_not_meaningful")

    return MetricResult(
        value_usd=converted(ttm if ttm is not None else current, rate),
        fy1_year=year,
        fy1_value_usd=converted(current, rate),
        fy2_year=prior_year if prior_year in metric.annual else None,
        fy2_value_usd=converted(prior, rate),
        fy1_yoy_growth=growth,
        ttm_value_usd=converted(ttm, rate),
        ttm_prior_year_value_usd=converted(ttm_prior, rate),
        ttm_yoy_growth=ttm_growth,
        ttm_growth_minus_fy1_growth=round(ttm_growth - growth, 2)
        if ttm_growth is not None and growth is not None else None,
        period_end=metric.annual_periods.get(year),
        ttm_period_end=metric.ttm_period_end,
        warnings=warnings,
    )


def ratio_result(company: CompanyInput, key: str) -> MetricResult:
    definition = METRIC_REGISTRY[key]
    numerator_key, denominator_key = definition.inputs
    numerator = company.metrics.get(numerator_key, MetricInput())
    denominator = company.metrics.get(denominator_key, MetricInput())
    latest_year = max(numerator.annual.keys() | denominator.annual.keys(), default=None)
    top = number(numerator.annual.get(latest_year))
    bottom = number(denominator.annual.get(latest_year))
    numerator_end = numerator.annual_periods.get(latest_year)
    denominator_end = denominator.annual_periods.get(latest_year)
    result = MetricResult(fy1_year=latest_year, period_end=numerator_end)
    if top is None or bottom is None:
        result.warnings.append("missing_aligned_fiscal_year_inputs")
    elif not numerator_end or not denominator_end:
        result.warnings.append("missing_fiscal_period_ends")
    elif numerator_end != denominator_end:
        result.warnings.append("mismatched_fiscal_period_ends")
    elif not company.currency:
        result.warnings.append("unknown_reporting_currency")
    elif bottom <= 0:
        result.warnings.append(f"non_positive_{denominator_key}")
    elif key == "debt_to_fcf" and top < 0:
        result.warnings.append("invalid_negative_debt")
    else:
        result.value = number(top / bottom * definition.scale)
        if result.value is None:
            result.warnings.append("non_finite_ratio")
    return result


def normalize_company(company: CompanyInput, fx_rates: dict[str, float]) -> CompanyResult:
    rate = number(fx_rates.get(company.currency))
    if rate is not None and rate <= 0:
        rate = None
    warnings = [] if rate is not None else [
        f"USD amounts unavailable: no verified rate for {company.currency or 'unknown reporting currency'}"
    ]
    metrics = {}
    for key, definition in METRIC_REGISTRY.items():
        metrics[key] = (
            ratio_result(company, key) if definition.inputs
            else annual_result(company.metrics.get(key, MetricInput()), rate)
        )
    return CompanyResult(
        ticker=company.ticker,
        name=company.name,
        source_currency=company.currency,
        metrics=metrics,
        warnings=warnings,
    )
