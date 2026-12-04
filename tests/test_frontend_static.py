from pathlib import Path

STATIC = Path("fundamenta/static")
FRONTEND = (STATIC / "index.html").read_text(encoding="utf-8")
SCRIPT = (STATIC / "app.js").read_text(encoding="utf-8")


def test_frontend_defaults_to_live_overview():
    assert "activePage: 'overview'" in SCRIPT
    assert "Fundamentals table" in FRONTEND
    assert "Advanced screener" in FRONTEND
    assert "'/api/overview'" in SCRIPT
    assert "DEMO · Fictional" in FRONTEND


def test_frontend_keeps_secondary_screener_and_editable_presets():
    assert 'x-model.number="preset.value"' in FRONTEND
    assert "field: 'fy1_yoy_growth'" in SCRIPT
    assert "field: 'ttm_yoy_growth'" in SCRIPT
    assert "Debt < $" not in SCRIPT
    assert "FCF > $" not in SCRIPT
    assert "+ AND" in FRONTEND
    assert "+ OR" in FRONTEND
    assert "No filters yet" in FRONTEND


def test_frontend_exposes_sorting_raw_export_and_data_warnings():
    assert "setOverviewSort(column.key)" in FRONTEND
    assert "Write CSV/Parquet" in FRONTEND
    assert "'/api/raw/export'" in SCRIPT
    assert "Refresh live data" in FRONTEND
    assert "Holdings as of" in FRONTEND
    assert "CET" in SCRIPT and "CEST" in SCRIPT
    assert "does not provide investment advice" in FRONTEND
    assert FRONTEND.count("integrity=") == 1
    assert 'src="/static/vendor/alpine-' in FRONTEND
    assert 'href="/static/site.css"' in FRONTEND
    assert 'src="https://' not in FRONTEND
