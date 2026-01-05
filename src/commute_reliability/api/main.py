from __future__ import annotations

import logging
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from commute_reliability.api.deps import AppDeps
from commute_reliability.api.routers import (
    bus_router,
    cache_router,
    commute_router,
    eta_router,
    metro_router,
    ops_router,
    ranking_router,
    settings_router,
    transfer_router,
)
from commute_reliability.config import load_settings
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore


def create_app() -> FastAPI:
    load_dotenv()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    store = SQLiteStore(settings.storage.sqlite_path)

    app = FastAPI(title=settings.app.name)
    app.state.deps = AppDeps(settings=settings, store=store)

    web_root = Path("web")
    static_dir = web_root / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/", include_in_schema=False)
    def dashboard():
        index = web_root / "index.html"
        if not index.exists():
            return {"status": "ok", "message": "Dashboard not found. Expected web/index.html."}
        return FileResponse(index)

    @app.on_event("shutdown")
    def _shutdown():
        ops = getattr(app.state, "ops_manager", None)
        if ops is not None:
            try:
                ops.stop_all()
            except Exception:  # pragma: no cover
                logger.exception("Failed to stop ops manager")

        bus_client = getattr(app.state, "tdx_client", None)
        if bus_client is not None:
            try:
                bus_client.close()
            except Exception:  # pragma: no cover
                logger.exception("Failed to close TDX client")
        metro_client = getattr(app.state, "tdx_metro_client", None)
        if metro_client is not None:
            try:
                metro_client.close()
            except Exception:  # pragma: no cover
                logger.exception("Failed to close TDX metro client")

    app.include_router(bus_router)
    app.include_router(cache_router)
    app.include_router(commute_router)
    app.include_router(eta_router)
    app.include_router(metro_router)
    app.include_router(ops_router)
    app.include_router(ranking_router)
    app.include_router(settings_router)
    app.include_router(transfer_router)
    return app


app = create_app()
