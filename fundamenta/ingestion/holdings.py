from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from io import StringIO
from math import isfinite
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .yfinance_adapter import ProviderRateLimited, ProviderUnavailable, fetch_with_deadline

SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}", re.ASCII)
MAX_BODY = 2_000_000


@dataclass(frozen=True)
class Fund:
    name: str
    issuer: str
    page: str
    download: str


FUNDS = {
    "BUG": Fund(
        "Global X Cybersecurity ETF", "Global X",
        "https://www.globalxetfs.com/funds/bug/",
        "https://www.globalxetfs.com/funds/BUG?download_full_holdings=true",
    ),
    "SMH": Fund(
        "VanEck Semiconductor ETF (US)", "VanEck",
        "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/holdings/",
        "https://www.vaneck.com/Main/HoldingsBlock/GetDataset/?blockId=144458&pageId=233107&ticker=SMH",
    ),
    "SOXX": Fund(
        "iShares Semiconductor ETF", "iShares",
        "https://www.ishares.com/us/products/239705/ishares-semiconductor-etf",
        "https://www.ishares.com/us/products/239705/ishares-semiconductor-etf/latest-holdings.csv",
    ),
}

# Explicit exchange tags supported by the issuers' disclosure formats.
SUFFIXES = {
    "HK": "HK", "JP": "T", "JT": "T", "KS": "KS", "KQ": "KQ", "TT": "TW",
    "LN": "L", "NA": "AS", "GY": "DE", "FP": "PA", "SW": "SW", "CT": "TO",
}


def provider_symbol(raw: str) -> str | None:
    parts = raw.upper().split()
    if len(parts) == 1 and SYMBOL.fullmatch(parts[0]):
        return parts[0]
    if len(parts) == 2 and SYMBOL.fullmatch(parts[0]):
        symbol, market = parts
        if market in {"US", "UN", "UW", "UQ", "NASDAQ", "NYSE"}:
            return symbol
        if market in SUFFIXES:
            suffix = SUFFIXES[market]
            if suffix == "HK" and symbol.isdigit():
                symbol = symbol.zfill(4)
            if suffix in {"KS", "KQ"} and symbol.isdigit():
                symbol = symbol.zfill(6)
            return f"{symbol}.{suffix}"
    return None


def percent(text: object) -> float | None:
    try:
        value = float(str(text).strip().rstrip("%").replace(",", ""))
    except ValueError:
        return None
    return value if isfinite(value) and -100 <= value <= 100 else None


def holding(symbol, name, weight, *, asset="Equity", isin="", identifier="", currency="", exchange=""):
    raw = str(symbol or "").strip()
    if exchange and " " not in raw and not "." in raw:
        raw = f"{raw} {exchange}"
    return {
        "raw_symbol": str(symbol or "").strip(),
        "ticker": provider_symbol(raw) if asset == "Equity" else None,
        "name": str(name or "").strip() or str(symbol or "").strip() or asset,
        "asset": asset,
        "isin": str(isin or "").strip() or None,
        "identifier": str(identifier or "").strip() or None,
        "currency": str(currency or "").strip() or None,
        "exchange": str(exchange or "").strip() or None,
        "weight_pct": percent(weight),
    }


def disclosure_date(value: str) -> str:
    value = value.strip()
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            day = datetime.strptime(value, pattern).date()
        except ValueError:
            continue
        if day > date.today():
            break
        return day.isoformat()
    raise ProviderUnavailable("Holdings disclosure date was missing or invalid")


def parse_vaneck(text: str, ticker: str):
    data = json.loads(text)
    rows = data["Holdings"]
    if not rows or any(row["Ticker"] != ticker for row in rows):
        raise ProviderUnavailable("Issuer payload did not identify this fund")
    return disclosure_date(data["AsOfDate"][:10]), [
        holding(
            row["Label"], row["HoldingName"], row["Weight"],
            asset="Equity" if row["AssetClass"] == "Stock" else row["AssetClass"] or "Other",
            isin=row.get("ISIN"), identifier=row.get("CUSIP"), currency=row.get("Currency"),
        )
        for row in rows
    ]


def parse_holdings_csv(text: str, issuer: str):
    def key(value):
        return re.sub(r"[^a-z0-9]", "", value.lower())

    rows = list(csv.reader(StringIO(text.lstrip("\ufeff"))))
    as_of = None
    parsed = []
    headers = None
    for row in rows:
        if not any(row):
            continue
        first = row[0].strip()
        match = re.search(r"(?:holdings )?as of(?: date)?\b[: ,]*(.*)", first, re.IGNORECASE)
        if headers is None and match:
            candidates = [match[1], ",".join(row[1:]), row[1] if len(row) > 1 else ""]
            for candidate in filter(None, candidates):
                try:
                    as_of = disclosure_date(candidate)
                    break
                except ProviderUnavailable:
                    continue
        normalized = [key(value) for value in row]
        weight_keys = {"weight", "weightpct", "netassets", "netassetspct", "percentageofnetassets"}
        if headers is None and {"ticker", "symbol"} & set(normalized) and weight_keys & set(normalized):
            headers = normalized
            continue
        if headers is None:
            continue
        if len(row) < len(headers):
            if parsed:
                break
            continue
        item = dict(zip(headers, row))
        raw_symbol = item.get("ticker") or item.get("symbol") or ""
        name = item.get("name") or item.get("holdingname") or item.get("securityname") or ""
        asset_label = item.get("assetclass", "").strip()
        if raw_symbol.strip().lower() in {"total", "totals"}:
            break
        if not asset_label and (raw_symbol.strip().upper() in {"CASH", "USD", "USD CASH"} or
                                "cash" in name.lower()):
            asset_label = "Cash"
        asset = "Equity" if asset_label.lower() in {"", "equity", "stock"} else asset_label
        weight = next((item[column] for column in headers if column in weight_keys), "")
        # iShares publishes descriptive exchange names. Only use explicit tags we can map.
        exchange = item.get("exchange", "").strip()
        if issuer == "iShares":
            exchange = {"NASDAQ": "US", "New York Stock Exchange Inc.": "US",
                        "NYSE": "US", "Toronto Stock Exchange": "CT"}.get(exchange, exchange)
        if raw_symbol or name:
            parsed.append(holding(
                raw_symbol, name, weight, asset=asset, isin=item.get("isin"),
                identifier=item.get("sedol") or item.get("cusip"),
                currency=item.get("marketcurrency") or item.get("currency"),
                exchange=exchange,
            ))
    if not as_of or not parsed:
        raise ProviderUnavailable("Issuer did not return a dated holdings CSV with recognizable columns")
    return as_of, parsed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def download_disclosure(url: str) -> str:
    req = Request(url, headers={"User-Agent": "Fundamenta/0.2 (local research)", "Accept": "text/csv, application/json"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=9) as response:
            body = response.read(MAX_BODY + 1)
    except HTTPError as exc:
        if exc.code == 429:
            raise ProviderRateLimited(f"Issuer HTTP {exc.code}") from exc
        raise ProviderUnavailable(f"Issuer HTTP {exc.code}") from exc
    if len(body) > MAX_BODY:
        raise ProviderUnavailable("Issuer response exceeded the size limit")
    return body.decode("utf-8-sig")


def parse_issuer(text: str, ticker: str) -> dict:
    fund = FUNDS[ticker]
    as_of, positions = (
        parse_vaneck(text, ticker) if fund.issuer == "VanEck"
        else parse_holdings_csv(text, fund.issuer)
    )
    equities = sum(position["asset"] == "Equity" for position in positions)
    if not equities:
        raise ProviderUnavailable("Issuer disclosure had no equity rows")
    weights = [position["weight_pct"] for position in positions]
    known_total = all(weight is not None for weight in weights)
    total_weight = round(sum(weight for weight in weights if weight is not None), 3)
    complete = known_total and 98.5 <= total_weight <= 101.5
    return {
        "ticker": ticker, "name": fund.name, "source": fund.issuer,
        "source_url": fund.page, "as_of": as_of,
        "coverage": "complete" if complete else "partial",
        "known_total": equities if complete else None, "holdings": positions,
        "total_weight_pct": total_weight if known_total else None,
        "warning": None if complete else "Disclosure weights are missing or do not reconcile to approximately 100%",
    }


def fetch_issuer(ticker: str) -> dict:
    try:
        return parse_issuer(download_disclosure(FUNDS[ticker].download), ticker)
    except (ValueError, KeyError, TypeError, csv.Error) as exc:
        raise ProviderUnavailable("Issuer file format was not recognized") from exc


def fetch_partial_holdings(ticker: str) -> dict:
    def load(yf, session):
        return yf.Ticker(ticker, session=session).funds_data.top_holdings

    table = fetch_with_deadline(load)
    positions = [
        holding(raw, item.get("Name"), float(item["Holding Percent"]) * 100)
        for raw, item in table.iterrows()
    ]
    if not positions:
        raise ProviderUnavailable("Yahoo Finance returned no ETF holdings")
    return {
        "ticker": ticker, "name": FUNDS[ticker].name, "source": "Yahoo Finance top holdings",
        "source_url": f"https://finance.yahoo.com/quote/{ticker}/holdings/",
        "as_of": None, "coverage": "partial", "known_total": None, "holdings": positions,
        "total_weight_pct": None, "warning": "Yahoo Finance did not provide a disclosure date or holdings total",
    }
