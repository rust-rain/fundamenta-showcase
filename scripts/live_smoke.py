from __future__ import annotations

import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime

from fundamenta.pipeline import Screener, configured_universe
from fundamenta.storage.repository import Repository


def central_time(stamp):
    return datetime.fromisoformat(stamp).astimezone(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d %H:%M:%S %Z")


def main():
    with TemporaryDirectory(prefix="fundamenta-live-smoke-") as directory:
        engine = Screener(Repository(Path(directory)), configured_universe())
        try:
            future, _ = engine.start(force=True)
            status = future.result() if future else engine.status()
            result = engine.overview()
        finally:
            engine.close()

    funds = result["funds"]
    rows = result["rows"]
    loaded = sum(row["status"] == "Live-sourced" for row in rows)
    failed = sum(row["status"] == "Unavailable" for row in rows)
    unmapped = sum(row["status"] == "Unmapped listing" for row in rows)
    print(f"Completed {central_time(status['completed_at']) if status['completed_at'] else '—'}")
    print(f"Equities: {loaded} loaded · {failed} failed · {unmapped} unmapped")
    print("Fundamentals source: Yahoo Finance via yfinance")
    for fund in funds:
        count = fund["equity_count"]
        expected = fund["known_total"]
        print(f"{fund['ticker']}: {fund['coverage']} · {count} of {expected if expected is not None else 'unknown'} "
              f"equities · {fund['source']} · holdings as of {fund['as_of'] or 'unknown'}"
              f"{' · ' + (fund['error'] or fund['warning']) if fund['error'] or fund['warning'] else ''}")
    if loaded:
        print("First successful fetch:", central_time(min(row["fetched_at"] for row in rows if row["fetched_at"])))
    if failed:
        failures = [row["ticker"] for row in rows if row["status"] == "Unavailable"]
        print("Failed equities:", ", ".join(failures))
    if unmapped:
        print("Unmapped equities:", ", ".join(row["company_name"] for row in rows if row["status"] == "Unmapped listing"))
    sys.exit(0 if loaded and not failed and not unmapped and
             all(fund["coverage"] == "complete" for fund in funds) else 1)


if __name__ == "__main__":
    main()
