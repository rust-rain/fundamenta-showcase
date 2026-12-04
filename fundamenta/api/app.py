from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fundamenta.domain.filters import filter_rows
from fundamenta.domain.metrics import list_metric_definitions
from fundamenta.domain.models import SavedFilterCreate, ScreenRequest
from fundamenta.ingestion.holdings import FUNDS, SYMBOL
from fundamenta.pipeline import Screener, configured_universe
from fundamenta.storage.raw_export import export_fundamentals_snapshot
from fundamenta.storage.repository import LEGACY_FILTERS, PACKAGE, Repository, data_directory

STATIC_DIR = PACKAGE / "static"
VERSION = "0.2.0"
MAX_JSON = 64 * 1024


class RefreshRequest(BaseModel):
    force: bool = True


class IngestRequest(BaseModel):
    tickers: list[str] = Field(min_length=1, max_length=20)
    use_live: bool = True


def parse_payload(model, payload):
    try:
        return model.model_validate(payload)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise HTTPException(422, "Invalid filter or request data") from exc


async def json_body(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_JSON:
            raise HTTPException(413, "Request body is too large")
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Expected a JSON object") from None
    if not isinstance(payload, dict):
        raise HTTPException(422, "Expected a JSON object")
    return payload


def create_app(screener: Screener | None = None, *, allowed_hosts=("127.0.0.1", "localhost")) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.screener = screener or Screener(
            Repository(data_directory(), legacy_filters=LEGACY_FILTERS), configured_universe()
        )
        try:
            yield
        finally:
            app.state.screener.close()

    app = FastAPI(title="Fundamenta", version=VERSION, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def local_browser_guard(request: Request, call_next):
        if request.method in {"POST", "PUT", "DELETE", "PATCH"}:
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
                return JSONResponse({"detail": "Cross-origin mutation is disabled"}, status_code=403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "Cross-site mutation is disabled"}, status_code=403)
            if request.method != "DELETE" and request.headers.get(
                "content-type", ""
            ).split(";", 1)[0].strip().lower() != "application/json":
                return JSONResponse({"detail": "Expected application/json"}, status_code=415)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; "
                "script-src 'self' 'unsafe-eval'; "
                "style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:"
            )
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def service() -> Screener:
        return app.state.screener

    @app.get("/", response_class=FileResponse)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "app": "fundamenta", "version": VERSION}

    @app.get("/api/metrics")
    def metrics():
        return list_metric_definitions()

    @app.get("/api/overview")
    def overview(demo: bool = False):
        return service().overview(demo=demo)

    @app.post("/api/refresh", status_code=202)
    async def refresh(request: Request):
        payload = parse_payload(RefreshRequest, await json_body(request))
        _, accepted = service().start(force=payload.force)
        return {"accepted": accepted, **service().status()}

    @app.post("/api/raw/export")
    async def export_raw_snapshot(request: Request):
        from starlette.concurrency import run_in_threadpool

        payload = await json_body(request)
        demo = payload.get("demo") is True
        engine = service()
        rows = engine.overview(demo=demo)["rows"]
        files = await run_in_threadpool(export_fundamentals_snapshot, rows, engine.repository.directory /
                                        ("demo" if demo else "live") / "raw", demo=demo)
        return {"files": files, "rows_exported": len(rows)}

    @app.post("/api/ingest")
    async def ingest(request: Request):
        from starlette.concurrency import run_in_threadpool

        payload = parse_payload(IngestRequest, await json_body(request))
        tickers = tuple(dict.fromkeys(ticker.strip().upper() for ticker in payload.tickers))
        if any(not SYMBOL.fullmatch(ticker) or ticker in FUNDS for ticker in tickers):
            raise HTTPException(422, "Provide valid standalone ticker symbols")
        engine = service()
        if not payload.use_live:
            known = {company.ticker for company in engine.demo}
            if set(tickers) - known:
                raise HTTPException(404, "Unknown synthetic demo ticker")
            return {"mode": "demo", "ingested": list(tickers), "cached_total": 0}
        try:
            future, accepted = engine.start(force=True, tickers=tickers)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not accepted:
            raise HTTPException(409, "A refresh is already running")
        await run_in_threadpool(future.result)
        rows = {row["ticker"]: row for row in engine.overview()["rows"]}
        loaded = [ticker for ticker in tickers if rows[ticker]["status"] == "Live-sourced"]
        return {"mode": "live", "ingested": loaded, "failures": {
            ticker: rows[ticker]["warnings"] for ticker in tickers if ticker not in loaded
        }, "cached_total": len(engine.normalized_rows())}

    @app.post("/api/screen")
    async def screen(request: Request):
        payload = await json_body(request)
        screen_request = parse_payload(ScreenRequest, payload)
        engine = service()
        fund = payload.get("fund")
        if fund is not None and (not isinstance(fund, str) or fund not in engine.universe.funds):
            raise HTTPException(422, "Unknown fund")
        demo = payload.get("demo") is True
        with engine.lock:
            rows = engine.normalized_rows(demo=demo, fund=fund)
            metadata = {row["ticker"]: row for row in engine.overview(demo=demo)["rows"]}
        if screen_request.tickers is not None:
            tickers = screen_request.tickers
            if (not isinstance(tickers, list) or len(tickers) > 250 or
                    any(not isinstance(ticker, str) or not SYMBOL.fullmatch(ticker.upper()) for ticker in tickers)):
                raise HTTPException(422, "Invalid ticker filter")
            requested = {ticker.upper() for ticker in tickers}
            rows = [row for row in rows if row.ticker in requested]
        matched = filter_rows(rows, screen_request.filter)
        results = []
        for row in matched:
            provenance = metadata[row.ticker]
            details = {key: provenance[key] for key in ("source", "fetched_at", "status", "period", "memberships")}
            results.append({**row.model_dump(), **details, "overview_warnings": provenance["warnings"]})
        return {"rows": results, "total": len(rows), "matched": len(matched)}

    @app.get("/api/saved-filters")
    def saved_filters():
        return [item.model_dump() for item in service().repository.load_saved_filters()]

    async def filter_payload(request: Request):
        payload = await json_body(request)
        name, description = payload.get("name"), payload.get("description", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            raise HTTPException(422, "Filter name must contain 1–120 characters")
        if not isinstance(description, str) or len(description) > 500:
            raise HTTPException(422, "Description must contain at most 500 characters")
        return parse_payload(SavedFilterCreate, {**payload, "name": name.strip()})

    @app.post("/api/saved-filters", status_code=201)
    async def create_filter(request: Request):
        payload = await filter_payload(request)
        return service().repository.create_saved_filter(payload).model_dump()

    @app.put("/api/saved-filters/{filter_id}")
    async def replace_filter(filter_id: str, request: Request):
        payload = await filter_payload(request)
        updated = service().repository.replace_saved_filter(filter_id, payload)
        if updated is None:
            raise HTTPException(404, "Saved filter not found")
        return updated.model_dump()

    @app.delete("/api/saved-filters/{filter_id}", status_code=204)
    def remove_filter(filter_id: str):
        if not service().repository.delete_saved_filter(filter_id):
            raise HTTPException(404, "Saved filter not found")

    return app


app = create_app()
