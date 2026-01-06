from __future__ import annotations

"""
FastAPI dependency injection helpers (request-scoped access to app-scoped resources).

Why this module exists:
- Routers should stay "thin": they orchestrate calls, but do not own global state creation.
- Creating HTTP clients on every request is slow; reusing a client keeps connections pooled.
- We keep app-wide singletons (Settings, SQLiteStore, HTTP clients) on `app.state`.

Beginner-friendly warning:
- `app.state` is per-process. If you run multiple Uvicorn workers, each worker has its own state.
  That means caches/clients in memory are NOT shared between workers (SQLite is shared on disk).
"""

# Import dataclass to define a tiny immutable container for app-level dependencies.
from dataclasses import dataclass

# Import FastAPI types for raising HTTP errors and accessing the current Request object.
from fastapi import HTTPException, Request

# Import Settings so dependencies are strongly typed and validated.
from commute_reliability.config import Settings
# Import repositories that implement caching/persistence logic on top of SQLite + optional TDX clients.
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.metro_repository import MetroRepository
# Import HTTP clients that talk to TDX (bus + metro are separate APIs/credentials scopes).
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient
# Import SQLiteStore so handlers can read/write cached reference data and ETA observations.
from commute_reliability.storage.sqlite import SQLiteStore


@dataclass(frozen=True)
class AppDeps:
    # Settings are loaded once at app startup and can be swapped at runtime via `/settings/apply`.
    settings: Settings
    # Store is initialized once and reused; it creates tables and provides DB helper methods.
    store: SQLiteStore


def get_deps(request: Request) -> AppDeps:
    # `app.state` is a dynamic namespace, so type checkers cannot prove `.deps` exists.
    # We create it in `create_app()` and treat it as the canonical runtime dependency container.
    return request.app.state.deps  # type: ignore[attr-defined]


def get_tdx_client(request: Request) -> TdxBusClient:
    # Reuse a cached client if it already exists to benefit from HTTP connection pooling.
    client = getattr(request.app.state, "tdx_client", None)
    if client is not None:
        # Returning the same instance is safe because httpx clients are designed for reuse.
        return client
    # Load Settings so we can build a client with the correct base URL, credentials, and timeouts.
    deps = get_deps(request)
    try:
        # Construct the bus client lazily so missing credentials do not block the whole app.
        client = TdxBusClient(deps.settings)
    except RuntimeError as e:
        # 503 means "service unavailable": the server is up, but a runtime dependency is missing.
        raise HTTPException(status_code=503, detail=str(e)) from e
    # Cache the client on app.state so subsequent requests do not rebuild it.
    request.app.state.tdx_client = client
    # Return the new client to the caller (router or repository factory).
    return client


def get_bus_repo(request: Request) -> BusRepository:
    # Load app-level dependencies (Settings + SQLite) for repository construction.
    deps = get_deps(request)
    try:
        # Try to attach a live TDX client so the repository can refresh cache when needed.
        client = get_tdx_client(request)
    except HTTPException:
        # If TDX is unavailable (missing credentials), we still return a repo that can read SQLite.
        client = None
    # Repository encapsulates "TTL + refresh + persistence" so routers stay thin and testable.
    return BusRepository(settings=deps.settings, store=deps.store, client=client)


def get_metro_client(request: Request) -> TdxMetroClient:
    # Metro client is cached separately because it uses a different API surface than bus.
    client = getattr(request.app.state, "tdx_metro_client", None)
    if client is not None:
        # Reuse the existing connection pool for efficiency.
        return client
    # Read Settings so metro client respects configured operator defaults and timeouts.
    deps = get_deps(request)
    try:
        # Construct lazily for the same reason as bus: allow API-only usage without credentials.
        client = TdxMetroClient(deps.settings)
    except RuntimeError as e:
        # Translate missing credential/config into a predictable HTTP response for the UI.
        raise HTTPException(status_code=503, detail=str(e)) from e
    # Cache the metro client so all requests in this process share one connection pool.
    request.app.state.tdx_metro_client = client
    # Return the cached instance.
    return client


def get_metro_repo(request: Request) -> MetroRepository:
    # Build a MetroRepository that can read cached station data from SQLite and refresh via TDX.
    deps = get_deps(request)
    try:
        # Attempt to attach the live metro client; on failure we fall back to cache-only mode.
        client = get_metro_client(request)
    except HTTPException:
        # Cache-only mode is useful for offline demos and for UI exploration without credentials.
        client = None
    # Repositories keep business logic in one place (good for maintainability and documentation).
    return MetroRepository(settings=deps.settings, store=deps.store, client=client)


def get_store(request: Request) -> SQLiteStore:
    # Expose the SQLiteStore directly for routers that only need persistence helpers.
    return get_deps(request).store
