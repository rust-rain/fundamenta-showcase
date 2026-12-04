import csv
import json
from pathlib import Path

import pandas as pd

from fundamenta.storage.raw_export import export_fundamentals_snapshot


def test_overview_exposes_periods_and_warnings(engine):
    payload = engine.overview(demo=True)
    keys = {column["key"] for column in payload["columns"]}
    assert {"ticker", "period", "source", "fetched_at", "fcf_margin_pct", "debt_to_fcf", "warnings"} <= keys
    assert payload["total"] == 2
    assert payload["rows"][0]["ratio_periods"]["debt_to_fcf"] == "2025-12-31"
    assert payload["rows"][0]["debt_to_fcf"] == 3
    assert payload["rows"][1]["debt_to_fcf"] is None


def test_raw_export_writes_inspectable_csv_json_and_parquet(tmp_path, engine):
    rows = engine.overview(demo=True)["rows"]
    rows[0]["company_name"] = "=example"
    files = export_fundamentals_snapshot(rows, tmp_path, demo=True)
    with Path(files["csv"]).open(newline="", encoding="utf-8") as handle:
        records = list(csv.DictReader(handle))
    assert records[0]["Company"] == "'=example"
    assert records[0]["Ticker"] == "DEMO-A"
    assert records[0]["Data status"] == "DEMO"
    assert pd.read_parquet(files["parquet"]).shape[0] == 2
    raw = json.loads(Path(files["json"]).read_text())
    assert raw["mode"] == "demo"
    assert raw["rows"][0]["company_name"] == "=example"


def test_api_keeps_live_and_demo_exports_separate(client, engine):
    demo = client.post("/api/raw/export", json={"demo": True}).json()
    live = client.post("/api/raw/export", json={}).json()
    assert demo["rows_exported"] == 2
    assert live["rows_exported"] == 1
    for mode, payload in (("live", live), ("demo", demo)):
        path = Path(payload["files"]["json"])
        assert path.is_relative_to(engine.repository.directory / mode / "raw")
        assert json.loads(path.read_text())["mode"] == mode
