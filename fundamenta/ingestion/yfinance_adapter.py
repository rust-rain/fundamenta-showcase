from __future__ import annotations

from datetime import date
from time import monotonic, sleep
from typing import Any

from fundamenta.domain.calculations import number
from fundamenta.domain.metrics import METRIC_REGISTRY
from fundamenta.domain.models import CompanyInput, MetricInput


class ProviderUnavailable(Exception):
    """The provider returned no usable financial statements."""


class ProviderRateLimited(Exception):
    """The provider requested a slower request rate."""


def fetch_with_deadline(load, seconds: float = 25):
    import yfinance as yf
    from curl_cffi.requests import Session
    from yfinance.exceptions import YFRateLimitError

    deadline = monotonic() + seconds

    class DeadlineSession(Session):
        last_request = 0.0

        def request(self, method, url, **kwargs):
            sleep(max(0.0, 0.2 - (monotonic() - self.last_request)))
            self.last_request = monotonic()
            remaining = deadline - self.last_request
            if remaining <= 0:
                raise TimeoutError("Yahoo Finance request deadline reached")
            kwargs["timeout"] = min(8, remaining)
            return super().request(method, url, **kwargs)

    with DeadlineSession(impersonate="chrome") as session:
        try:
            result = load(yf, session)
        except YFRateLimitError as exc:
            raise ProviderRateLimited("Yahoo Finance rate limit") from exc
    if monotonic() > deadline:
        raise TimeoutError("Yahoo Finance request deadline reached")
    return result


def dated_values(table: Any, field: str) -> dict[date, float | None]:
    if field not in table.index:
        return {}
    values = {}
    for period, raw in table.loc[field].items():
        if isinstance(period, date):
            day = date.fromisoformat(period.isoformat()[:10])
            try:
                values[day] = number(float(raw))
            except (TypeError, ValueError, OverflowError):
                values[day] = None
    return values


def annual_values(values: dict[date, float | None]):
    periods = {}
    annual = {}
    for day in sorted(values):
        periods[day.year] = day.isoformat()
        annual[day.year] = values[day]
    return annual, periods


def quarterly_total(items: list[tuple[date, float | None]]) -> float | None:
    if len(items) != 4 or any(value is None for _, value in items):
        return None
    if any(not 65 <= (recent - earlier).days <= 115 for (recent, _), (earlier, _) in zip(items, items[1:])):
        return None
    return number(sum(value for _, value in items))


def read_company(ticker: str, info: dict, statements: dict) -> CompanyInput:
    metrics = {}
    for key, definition in METRIC_REGISTRY.items():
        if definition.inputs:
            continue
        annual_table, quarterly_table = statements[definition.source_statement]
        annual, periods = annual_values(dated_values(annual_table, definition.source_field))
        quarters = sorted(dated_values(quarterly_table, definition.source_field).items(), reverse=True)
        ttm = prior = None
        if key == "total_debt":
            ttm = quarters[0][1] if quarters else None
        else:
            ttm = quarterly_total(quarters[:4])
            if ttm is not None and len(quarters) >= 8 and 350 <= (quarters[0][0] - quarters[4][0]).days <= 380:
                if 65 <= (quarters[3][0] - quarters[4][0]).days <= 115:
                    prior = quarterly_total(quarters[4:8])
        metrics[key] = MetricInput(
            annual=annual, annual_periods=periods, ttm=ttm, ttm_prior_year=prior,
            ttm_period_end=quarters[0][0].isoformat() if ttm is not None else None,
        )
    if not any(any(value is not None for value in metric.annual.values()) or metric.ttm is not None
               for metric in metrics.values()):
        raise ProviderUnavailable("Yahoo Finance returned no financial statements")
    return CompanyInput(
        ticker=ticker, name=info.get("longName") or info.get("shortName") or ticker,
        currency=info.get("financialCurrency") or "", metrics=metrics,
    )


def fetch_ticker(ticker: str) -> CompanyInput:
    def load(yf, session):
        instrument = yf.Ticker(ticker, session=session)
        info = instrument.get_info() or {}
        statements = {
            "income_statement": (instrument.income_stmt, instrument.quarterly_income_stmt),
            "cash_flow": (instrument.cashflow, instrument.quarterly_cashflow),
            "balance_sheet": (instrument.balance_sheet, instrument.quarterly_balance_sheet),
        }
        return read_company(ticker, info, statements)

    return fetch_with_deadline(load)
