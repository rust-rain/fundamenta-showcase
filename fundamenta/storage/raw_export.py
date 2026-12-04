from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from fundamenta.domain.overview import EXPORT_COLUMNS
from fundamenta.storage.repository import write_json

EXPORT_LOCK = Lock()


def csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_fundamentals_snapshot(
    records: list[dict[str, Any]], raw_dir: Path, *, demo: bool = False
) -> dict[str, str]:
    with EXPORT_LOCK:
        stamp = datetime.now(timezone.utc)
        path = raw_dir / stamp.strftime("%Y-%m-%d-%H%M%S-%f")
        path.mkdir(parents=True, mode=0o700)
        csv_path, json_path, parquet_path = (path / f"fundamentals.{ext}" for ext in ("csv", "json", "parquet"))
        headers = [column["key"] for column in EXPORT_COLUMNS]
        with csv_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow([column["label"] for column in EXPORT_COLUMNS])
            writer.writerows([[csv_cell(row.get(key)) for key in headers] for row in records])
        write_json(json_path, {
            "generated_at": stamp.isoformat(), "mode": "demo" if demo else "live",
            "columns": EXPORT_COLUMNS, "rows": records,
        })
        import pandas as pd

        pd.DataFrame([{key: row.get(key) for key in headers} for row in records],
                     columns=headers).to_parquet(parquet_path, index=False)
        return {"csv": str(csv_path), "json": str(json_path), "parquet": str(parquet_path)}
