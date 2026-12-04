from fastapi.testclient import TestClient

from fundamenta.api.app import create_app
from fundamenta.domain.models import CompanyInput
from fundamenta.ingestion.yfinance_adapter import ProviderUnavailable


def test_health_metrics_and_default_live_overview(client, engine):
    assert client.get("/api/health").json()["status"] == "ok"
    metrics = {row["key"]: row for row in client.get("/api/metrics").json()}
    assert metrics["debt_to_fcf"]["unit"] == "×"
    assert metrics["fcf_margin_pct"]["formula"]
    overview = client.get("/api/overview").json()
    assert overview["mode"] == "live"
    assert overview["rows"][0]["ticker"] == "NVDA"
    assert overview["rows"][0]["status"] == "Awaiting live data"
    assert overview["rows"][0]["revenue_usd"] is None
    engine.company_fetch.assert_not_called()


def test_explicit_demo_is_isolated_and_screenable(client, engine):
    ingest = client.post("/api/ingest", json={"tickers": ["DEMO-A"], "use_live": False})
    assert ingest.json()["mode"] == "demo"
    assert client.get("/api/overview?demo=true").json()["rows"][0]["status"] == "DEMO"
    assert client.get("/api/overview").json()["tracked_tickers"] == ["NVDA"]
    criterion = {"type": "criterion", "metric": "debt_to_fcf", "field": "value", "op": "<", "value": 4}
    payload = {"filter": {"operator": "AND", "children": [criterion]}}
    assert client.post("/api/screen", json=payload).json()["matched"] == 0
    demo = client.post("/api/screen", json={**payload, "demo": True}).json()
    assert [row["ticker"] for row in demo["rows"]] == ["DEMO-A"]
    assert not engine.repository.live_file.exists()


def test_live_ingest_retains_success_with_a_failed_ticker(client, engine):
    engine.company_fetch.side_effect = [
        CompanyInput(ticker="NVDA", name="Synthetic Nvidia test"),
        ProviderUnavailable("test failure"),
    ]
    response = client.post("/api/ingest", json={"tickers": ["NVDA", "BAD"]})
    assert response.status_code == 200
    assert response.json()["ingested"] == ["NVDA"]
    assert response.json()["failures"] == {"BAD": "test failure"}
    assert client.get("/api/overview").json()["refresh"]["failed"] == 1


def test_saved_filter_crud_and_legacy_fields(client):
    payload = {
        "name": "Test nested filter", "description": "Created by API test",
        "filter": {"operator": "OR", "children": [
            {"type": "criterion", "metric": "revenue", "field": "fy1_yoy_growth", "op": ">", "value": 10},
            {"type": "group", "operator": "AND", "children": [
                {"type": "criterion", "metric": "total_debt", "field": "value_usd", "op": "<", "value": 12},
            ]},
        ]},
    }
    created = client.post("/api/saved-filters", json=payload)
    assert created.status_code == 201
    filter_id = created.json()["id"]
    listed = client.get("/api/saved-filters").json()
    assert listed[0]["filter"]["children"][1]["children"][0]["field"] == "value_usd"
    updated = client.put(f"/api/saved-filters/{filter_id}", json={**payload, "name": "Updated"})
    assert updated.json()["name"] == "Updated"
    assert client.delete(f"/api/saved-filters/{filter_id}").status_code == 204
    assert client.get("/api/saved-filters").json() == []


def test_refresh_endpoint_and_local_request_guards(client, engine):
    engine.company_fetch.side_effect = None
    engine.company_fetch.return_value = CompanyInput(ticker="NVDA", name="Synthetic Nvidia test")
    started = client.post("/api/refresh", json={"force": False})
    assert started.status_code == 202
    assert started.json()["accepted"]
    engine.future.result(timeout=3)
    assert client.get("/api/overview").json()["refresh"]["loaded"] == 1
    assert not client.post("/api/refresh", json={"force": False}).json()["accepted"]
    assert client.post("/api/refresh", headers={"Origin": "https://example.test"}, json={}).status_code == 403
    assert client.post("/api/refresh", headers={"Sec-Fetch-Site": "cross-site"}, json={}).status_code == 403
    assert client.post("/api/refresh", content=b"{}").status_code == 415
    assert client.post("/api/screen", content=b'{"padding":"' + b"x" * 70_000 + b'"}',
                       headers={"Content-Type": "application/json"}).status_code == 413
    assert client.post("/api/ingest", json={"tickers": ["../path"]}).status_code == 422
    assert client.post("/api/screen", json={"filter": {"children": [
        {"metric": [], "op": ">", "value": "NaN"},
    ]}}).status_code == 422
    assert client.get("/", headers={"host": "malicious.example"}).status_code == 400
    assert client.get("/").headers["X-Frame-Options"] == "DENY"
    assert client.get("/api/overview").headers["Cache-Control"] == "no-store"
    assert engine.company_fetch.call_count == 1
