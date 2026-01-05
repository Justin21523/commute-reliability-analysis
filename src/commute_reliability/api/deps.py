from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request

from commute_reliability.config import Settings
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.storage.sqlite import SQLiteStore


@dataclass(frozen=True)
class AppDeps:
    settings: Settings
    store: SQLiteStore


def get_deps(request: Request) -> AppDeps:
    return request.app.state.deps  # type: ignore[attr-defined]


def get_tdx_client(request: Request) -> TdxBusClient:
    client = getattr(request.app.state, "tdx_client", None)
    if client is not None:
        return client
    deps = get_deps(request)
    try:
        client = TdxBusClient(deps.settings)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    request.app.state.tdx_client = client
    return client


def get_bus_repo(request: Request) -> BusRepository:
    deps = get_deps(request)
    try:
        client = get_tdx_client(request)
    except HTTPException:
        client = None
    return BusRepository(settings=deps.settings, store=deps.store, client=client)


def get_store(request: Request) -> SQLiteStore:
    return get_deps(request).store
