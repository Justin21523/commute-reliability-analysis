from __future__ import annotations

"""
FastAPI application bootstrap (app factory).

This module is intentionally small but important:
- It wires together configuration, logging, storage, routers, and static web assets.
- It owns process-level lifecycle hooks (startup/shutdown) so resources are cleaned up.

Beginner-friendly note:
- We use an "app factory" (`create_app`) so importing this module does not immediately
  perform network I/O or heavy work. Uvicorn can import `app` safely, and tests can
  create isolated app instances when needed.
"""

# Import logging so we can record lifecycle and shutdown failures in a consistent place.
import logging
# Import Path to locate `web/` assets in a platform-safe way (Windows/macOS/Linux).
from pathlib import Path

# Load `.env` for local development so users can keep secrets out of git (TDX credentials).
from dotenv import load_dotenv
# Import FastAPI to create the ASGI app and register routes and lifecycle hooks.
from fastapi import FastAPI
# Import FileResponse to serve `web/index.html` as the dashboard entry point.
from fastapi.responses import FileResponse
# Import StaticFiles to serve `/static/*` assets (JS/CSS) without a separate web server.
from fastapi.staticfiles import StaticFiles

# Import our dependency container type; we store it on `app.state` for request-time access.
from commute_reliability.api.deps import AppDeps
# Import routers so endpoints are grouped by domain (bus/eta/ops/etc) instead of one huge file.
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
# Import settings loader so environment/config files become a strongly-typed Settings object.
from commute_reliability.config import load_settings
# Import logging config helper so log level/format can be controlled by Settings.
from commute_reliability.logging_setup import configure_logging
# Import SQLite store because our MVP persists cached reference data + ETA observations locally.
from commute_reliability.storage.sqlite import SQLiteStore


def create_app() -> FastAPI:
    # Load environment variables from `.env` *before* reading Settings so local dev "just works".
    load_dotenv()
    # Load typed settings; this is the single source of truth for timeouts, TTLs, weights, etc.
    settings = load_settings()
    # Configure logging early so any subsequent initialization errors are visible in the console.
    configure_logging(settings)
    # Create a module-specific logger (namespaced by module path) for better log filtering.
    logger = logging.getLogger(__name__)

    # Initialize the SQLite store and create tables if missing (safe to call repeatedly).
    store = SQLiteStore(settings.storage.sqlite_path)

    # Create the FastAPI application; `title` is used by OpenAPI docs and the Swagger UI header.
    app = FastAPI(title=settings.app.name)
    # Store dependencies on `app.state` so request handlers can access them via `Request`.
    app.state.deps = AppDeps(settings=settings, store=store)

    # Define where the static dashboard lives (served directly by FastAPI for MVP simplicity).
    web_root = Path("web")
    # Static assets (JS/CSS/icons) are typically under `web/static/`.
    static_dir = web_root / "static"
    # Only mount static routes when assets exist (keeps API-only deployments working).
    if static_dir.exists():
        # Mount `/static` so the browser can load JS/CSS referenced by `index.html`.
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # Serve the dashboard entry HTML at `/` (not listed in OpenAPI because it's not an API route).
    @app.get("/", include_in_schema=False)
    def dashboard():
        # Resolve the expected path to `index.html` relative to the repo root.
        index = web_root / "index.html"
        # If the dashboard file is missing, return a friendly JSON message instead of 404 HTML.
        if not index.exists():
            return {"status": "ok", "message": "Dashboard not found. Expected web/index.html."}
        # FileResponse streams the file efficiently and sets appropriate headers.
        return FileResponse(index)

    # Ensure resources are cleaned up when the process stops (Ctrl+C, container shutdown, etc.).
    @app.on_event("shutdown")
    def _shutdown():
        # Best-effort stop background jobs so daemon threads do not keep working after shutdown.
        ops = getattr(app.state, "ops_manager", None)
        if ops is not None:
            try:
                # OpsManager uses cooperative cancellation flags; this requests all jobs to stop.
                ops.stop_all()
            except Exception:  # pragma: no cover
                # Log the stack trace for debugging; shutdown should continue even if this fails.
                logger.exception("Failed to stop ops manager")

        # Close the cached bus client so HTTP connections are released (avoids resource leaks).
        bus_client = getattr(app.state, "tdx_client", None)
        if bus_client is not None:
            try:
                # Closing the client shuts down the underlying connection pool cleanly.
                bus_client.close()
            except Exception:  # pragma: no cover
                # Do not crash shutdown; just record the failure for investigation.
                logger.exception("Failed to close TDX client")
        # Close the cached metro client for the same reason (separate client, separate pool).
        metro_client = getattr(app.state, "tdx_metro_client", None)
        if metro_client is not None:
            try:
                # Close the metro client connection pool.
                metro_client.close()
            except Exception:  # pragma: no cover
                # Log and continue; failing to close is not fatal for process exit.
                logger.exception("Failed to close TDX metro client")

    # Register routers so endpoints are available under their respective prefixes.
    app.include_router(bus_router)
    app.include_router(cache_router)
    app.include_router(commute_router)
    app.include_router(eta_router)
    app.include_router(metro_router)
    app.include_router(ops_router)
    app.include_router(ranking_router)
    app.include_router(settings_router)
    app.include_router(transfer_router)
    # Return the fully configured app instance (used by Uvicorn and by in-process tests).
    return app


# Expose a module-level `app` for `uvicorn commute_reliability.api.main:app`.
app = create_app()
