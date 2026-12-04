from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from threading import RLock
from time import sleep

from fundamenta.domain.calculations import normalize_company
from fundamenta.domain.models import CompanyInput
from fundamenta.domain.overview import EXPORT_COLUMNS, OVERVIEW_COLUMNS, overview_fields
from fundamenta.ingestion.fx import fetch_fx_to_usd
from fundamenta.ingestion.holdings import FUNDS, SYMBOL, fetch_issuer, fetch_partial_holdings
from fundamenta.ingestion.yfinance_adapter import ProviderRateLimited, ProviderUnavailable, fetch_ticker
from fundamenta.storage.repository import PACKAGE, Repository, demo_companies, read_json

LIVE_SOURCE = "Yahoo Finance via yfinance"
CACHE_TTL = timedelta(hours=24)
RETRY_TTL = timedelta(minutes=30)
YAHOO_BACKOFF = timedelta(minutes=15)
MIN_TICKER_INTERVAL = 0.35
MAX_TICKERS = 250


def now() -> datetime:
    return datetime.now(timezone.utc)


def expired(stamp: str | None, ttl: timedelta) -> bool:
    return not stamp or now() - datetime.fromisoformat(stamp) >= ttl


def pending_status() -> dict:
    return {"running": False, "started_at": None, "completed_at": None, "last_success_at": None,
            "done": 0, "total": 0, "loaded": 0, "failed": 0, "partial": 0, "error": None}


@dataclass(frozen=True)
class Universe:
    funds: tuple[str, ...]
    stocks: tuple[str, ...]
    listing_overrides: dict[str, str]

    @classmethod
    def load(cls, path: Path):
        raw = read_json(path, None)
        if not isinstance(raw, dict):
            raise ValueError(f"Universe configuration is missing or invalid at {path}")
        funds = tuple(dict.fromkeys(ticker.strip().upper() for ticker in raw["funds"]))
        stocks = tuple(dict.fromkeys(ticker.strip().upper() for ticker in raw["stocks"]))
        overrides = {key.strip().upper(): ticker.strip().upper()
                     for key, ticker in raw.get("listing_overrides", {}).items()}
        if len(funds) > 10 or any(ticker not in FUNDS for ticker in funds):
            raise ValueError("Universe funds must come from the supported issuers")
        if len(stocks) > MAX_TICKERS or any(not SYMBOL.fullmatch(ticker) for ticker in (*stocks, *overrides.values())):
            raise ValueError("Universe stock symbols are invalid or exceed the size limit")
        if set(stocks) & FUNDS.keys():
            raise ValueError("Configure supported funds under funds, not stocks")
        return cls(funds, stocks, overrides)


def error_message(exc: Exception) -> str:
    if isinstance(exc, (ProviderUnavailable, ProviderRateLimited)):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "Provider request timed out"
    return "Provider request failed or returned an unexpected response"


class Screener:
    def __init__(
        self, repository: Repository, universe: Universe, *, company_fetch=fetch_ticker,
        issuer_fetch=fetch_issuer, partial_fetch=fetch_partial_holdings, fx_fetch=fetch_fx_to_usd,
        pause=sleep,
    ):
        self.repository = repository
        self.universe = universe
        self.company_fetch = company_fetch
        self.issuer_fetch = issuer_fetch
        self.partial_fetch = partial_fetch
        self.fx_fetch = fx_fetch
        self.pause = pause
        self.lock = RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fundamenta-refresh")
        saved = self.repository.load_live()
        self.state = {"companies": {}, "funds": {}, "failures": {}, "fx": {}, "extras": {},
                      "status": pending_status(), "yahoo_backoff_until": None, **saved}
        self.state["status"]["running"] = False
        self.future = None

    @cached_property
    def demo(self):
        return demo_companies()

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)

    def _save(self):
        self.repository.save_live(self.state)

    def status(self):
        with self.lock:
            return dict(self.state["status"])

    def _affected(self, key: str, record: dict, force: bool) -> bool:
        failure = self.state["failures"].get(key)
        if force:
            return True
        if failure and not expired(failure["at"], RETRY_TTL):
            return False
        return expired(record.get("fetched_at"), CACHE_TTL) or bool(failure)

    def _yahoo_backoff(self):
        until = self.state["yahoo_backoff_until"]
        return bool(until and now() < datetime.fromisoformat(until))

    def _defer_yahoo(self):
        with self.lock:
            self.state["yahoo_backoff_until"] = (now() + YAHOO_BACKOFF).isoformat()

    def start(self, *, force=False, tickers=()):
        with self.lock:
            if self.state["status"]["running"]:
                return self.future, False
            if tickers and len(set(tickers) | self.state["extras"].keys()) > MAX_TICKERS:
                raise ValueError("Standalone ticker limit reached")
            if tickers:
                funds = ()
                stocks = tuple(dict.fromkeys(tickers))
            else:
                funds = tuple(ticker for ticker in self.universe.funds
                              if self._affected(f"fund:{ticker}", self.state["funds"].get(ticker, {}), force))
                stocks = tuple(key for key, row in self._universe_rows().items() if row["mapped"])
                needs_stocks = any(self._affected(ticker, self.state["companies"].get(ticker, {}), force)
                                   for ticker in stocks)
                if not funds and not needs_stocks:
                    return None, False
            if (force and not tickers
                    and not expired(self.state["status"]["completed_at"], timedelta(seconds=30))):
                return None, False
            status = pending_status()
            status.update(running=True, started_at=now().isoformat(),
                          last_success_at=self.state["status"]["last_success_at"], total=len(funds) + len(stocks))
            self.state["status"] = status
            self.future = self.executor.submit(self._run, funds, stocks if tickers else None, force)
            return self.future, True

    def _record(self, key, *, error=None, partial=False):
        status = self.state["status"]
        status["done"] += 1
        status["loaded" if error is None else "failed"] += 1
        status["partial"] += int(partial)
        if error is None:
            status["last_success_at"] = now().isoformat()
            self.state["failures"].pop(key, None)
        else:
            self.state["failures"][key] = {"reason": error, "at": now().isoformat()}
        self._save()

    def _fund(self, ticker):
        key = f"fund:{ticker}"
        try:
            record = self.issuer_fetch(ticker)
        except Exception as issuer_exc:
            reason = error_message(issuer_exc)
            previous = self.state["funds"].get(ticker, {})
            if previous.get("coverage") == "complete" or self._yahoo_backoff():
                with self.lock:
                    self._record(key, error=reason)
                return
            try:
                record = self.partial_fetch(ticker)
                record["warning"] = f"Issuer unavailable: {reason}. {record['warning']}"
            except Exception as fallback_exc:
                if isinstance(fallback_exc, ProviderRateLimited):
                    self._defer_yahoo()
                with self.lock:
                    self._record(key, error=f"{reason}; fallback: {error_message(fallback_exc)}")
                return

        with self.lock:
            record["fetched_at"] = now().isoformat()
            previous = self.state["funds"].get(ticker, {})
            if previous.get("coverage") == "complete" and (
                record["coverage"] != "complete" or record["as_of"] < previous["as_of"]
            ):
                self._record(key, error="New disclosure was incomplete or older; retained last complete disclosure")
                return
            self.state["funds"][ticker] = record
            self._record(key, partial=record["coverage"] == "partial")

    def _stock(self, ticker):
        attempt = now().isoformat()
        try:
            if self._yahoo_backoff():
                raise ProviderRateLimited("Yahoo Finance refresh deferred during rate-limit cooldown")
            self.pause(MIN_TICKER_INTERVAL)
            company = self.company_fetch(ticker)
        except Exception as exc:
            if isinstance(exc, ProviderRateLimited) and not self._yahoo_backoff():
                self._defer_yahoo()
            with self.lock:
                self._record(ticker, error=error_message(exc))
            return
        with self.lock:
            self.state["companies"][ticker] = {"company": company.model_dump(), "fetched_at": now().isoformat()}
            self._record(ticker)
        self._update_fx(company.currency, attempt)

    def _update_fx(self, currency, attempt):
        entry = self.state["fx"].get(currency, {})
        if not currency or currency == "USD" or not expired(entry.get("attempted_at"), CACHE_TTL):
            return
        try:
            self.pause(MIN_TICKER_INTERVAL)
            fresh = self.fx_fetch(currency)
        except ProviderRateLimited:
            self._defer_yahoo()
            fresh = None
        except Exception:
            fresh = None
        with self.lock:
            self.state["fx"][currency] = {**(fresh or entry), "attempted_at": attempt}
            self._save()

    def _run(self, funds, explicit_stocks, force):
        try:
            with self.lock:
                if explicit_stocks is not None:
                    self.state["extras"].update({ticker: True for ticker in explicit_stocks})
            for ticker in funds:
                self._fund(ticker)
            with self.lock:
                stocks = explicit_stocks if explicit_stocks is not None else tuple(
                    ticker for ticker, row in self._universe_rows().items()
                    if row["mapped"] and self._affected(ticker, self.state["companies"].get(ticker, {}), force)
                )
                self.state["status"]["total"] = len(funds) + len(stocks)
            for ticker in stocks[MAX_TICKERS:]:
                with self.lock:
                    self._record(ticker, error="Refresh ticker limit reached")
            for ticker in stocks[:MAX_TICKERS]:
                self._stock(ticker)
        except Exception:
            with self.lock:
                self.state["status"]["error"] = "Refresh interrupted. Check runtime storage and retry."
            raise
        finally:
            with self.lock:
                self.state["status"].update(running=False, completed_at=now().isoformat())
                self._save()
        return self.status()

    def _universe_rows(self):
        rows = {ticker: {"name": ticker, "memberships": [], "mapped": True, "isin": None}
                for ticker in (*self.universe.stocks, *self.state["extras"])}
        for fund in self.universe.funds:
            record = self.state["funds"].get(fund, {})
            for index, position in enumerate(record.get("holdings", [])):
                if position["asset"] != "Equity":
                    continue
                identity = position["isin"] or position["identifier"]
                ticker = (self.universe.listing_overrides.get(identity)
                          or self.universe.listing_overrides.get(position["raw_symbol"].upper())
                          or position["ticker"])
                existing = rows.get(ticker)
                conflict = existing and existing["isin"] and position["isin"] and existing["isin"] != position["isin"]
                mapped = bool(ticker and not conflict)
                key = ticker if mapped else f"{fund}:unmapped:{index}"
                row = rows.setdefault(key, {"name": position["name"], "memberships": [], "mapped": mapped,
                                            "isin": position["isin"]})
                row["isin"] = row["isin"] or position["isin"]
                if row["name"] == ticker:
                    row["name"] = position["name"]
                row["memberships"].append({
                    "fund": fund, "weight_pct": position["weight_pct"], "as_of": record["as_of"],
                    "raw_symbol": position["raw_symbol"], "isin": position["isin"], "currency": position["currency"],
                    "exchange": position["exchange"], "identifier": position["identifier"],
                })
        return rows

    def fund_summaries(self):
        summaries = []
        for ticker in self.universe.funds:
            record = self.state["funds"].get(ticker, {})
            holdings = record.get("holdings", [])
            failure = self.state["failures"].get(f"fund:{ticker}")
            summaries.append({
                "ticker": ticker, "name": FUNDS[ticker].name, "source_url": FUNDS[ticker].page,
                "source": FUNDS[ticker].issuer, "as_of": None, "fetched_at": None, "coverage": "unavailable",
                "known_total": None, "warning": None, "total_weight_pct": None,
                **{key: value for key, value in record.items() if key != "holdings"},
                "equity_count": sum(row["asset"] == "Equity" for row in holdings),
                "other": [{"name": row["name"], "weight_pct": row["weight_pct"]} for row in holdings
                          if row["asset"] != "Equity"],
                "error": failure["reason"] if failure else None,
                "stale": bool(record and (failure or expired(record["fetched_at"], CACHE_TTL))),
            })
        return summaries

    def _live_rows(self):
        data = self._universe_rows()
        for ticker, row in data.items():
            snapshot = self.state["companies"].get(ticker)
            row["ticker"] = ticker if row["mapped"] else None
            row["failure"] = self.state["failures"].get(ticker)
            row["snapshot"] = snapshot
            if snapshot:
                row["company"] = CompanyInput.model_validate(snapshot["company"])
            else:
                row["company"] = None
        return data

    def _fx_entry(self, company):
        return self.state["fx"].get(company.currency, {}) if company else {}

    def _normalized(self, company, *, demo=False):
        fx = self._fx_entry(company) if not demo else {}
        recent_fx = fx.get("date") and 0 <= (now().date() - date.fromisoformat(fx["date"])).days <= 7
        rate = fx.get("rate") if recent_fx else None
        rates = {"USD": 1.0, **({company.currency: rate} if rate is not None else {})}
        return normalize_company(company, rates)

    def normalized_rows(self, *, demo=False, fund=None):
        with self.lock:
            if demo:
                return [self._normalized(company, demo=True) for company in self.demo]
            return [self._normalized(row["company"]) for row in self._live_rows().values()
                    if row["company"] and (not fund or any(item["fund"] == fund for item in row["memberships"]))]

    def _overview_row(self, key, row):
        company = row["company"]
        snapshot = row["snapshot"] or {}
        failure = row["failure"]
        if not row["mapped"]:
            status = "Unmapped listing"
        elif not snapshot:
            status = "Unavailable" if failure else "Awaiting live data"
        else:
            status = "Stale" if failure or expired(snapshot.get("fetched_at"), CACHE_TTL) else "Live-sourced"
        fields = overview_fields(self._normalized(company)) if company else {}
        warnings = [item for item in [
            fields.get("warnings"), failure["reason"] if failure else None,
            "Issuer holding needs a confirmed provider listing" if not row["mapped"] else None,
        ] if item]
        memberships = row["memberships"]
        return {
            **dict.fromkeys(column["key"] for column in EXPORT_COLUMNS),
            "company_name": row["name"], **fields, "id": key, "ticker": row["ticker"],
            "status": status, "source": LIVE_SOURCE if row["mapped"] else None,
            "fetched_at": snapshot.get("fetched_at"), "warnings": "; ".join(warnings),
            "memberships": memberships,
            "memberships_text": ", ".join(member["fund"] + (
                f" {member['weight_pct']:g}%" if member["weight_pct"] is not None else ""
            ) for member in memberships),
            "fx_date": self._fx_entry(company).get("date"),
            "fx_source": self._fx_entry(company).get("source"),
        }

    def overview(self, *, demo=False):
        with self.lock:
            if demo:
                rows = [{"id": row.ticker, **overview_fields(row), "source": "Synthetic fixture",
                         "status": "DEMO", "fetched_at": None, "memberships": [], "memberships_text": ""}
                        for row in self.normalized_rows(demo=True)]
                funds, status = [], pending_status()
            else:
                rows = [self._overview_row(key, row) for key, row in self._live_rows().items()]
                funds, status = self.fund_summaries(), self.status()
        return {"mode": "demo" if demo else "live", "columns": OVERVIEW_COLUMNS, "rows": rows,
                "total": len(rows), "funds": funds, "refresh": status,
                "tracked_tickers": [row["ticker"] for row in rows if row["ticker"]]}


def configured_universe() -> Universe:
    path = Path(os.environ.get("FUNDAMENTA_UNIVERSE_FILE") or PACKAGE / "universe.json")
    return Universe.load(path)
