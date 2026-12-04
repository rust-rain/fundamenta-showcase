from __future__ import annotations

import re

from fundamenta.domain.calculations import number

from .yfinance_adapter import fetch_with_deadline


def fetch_fx_to_usd(currency: str) -> dict[str, object] | None:
    if not re.fullmatch(r"[A-Z]{3}", currency):
        return None

    def load(yf, session):
        history = yf.Ticker(f"{currency}USD=X", session=session).history(period="5d", raise_errors=True)
        for day, close in reversed(list(history["Close"].items())):
            rate = number(float(close))
            if rate is not None and rate > 0:
                return {"rate": rate, "date": day.date().isoformat(), "source": "Yahoo Finance"}
        return None

    return fetch_with_deadline(load)
