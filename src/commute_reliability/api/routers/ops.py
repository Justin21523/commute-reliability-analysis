from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from commute_reliability.api.deps import get_deps
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.eta_snapshots import collect_eta_snapshot
from commute_reliability.ingestion.metro_repository import MetroRepository
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient

router = APIRouter(prefix="/ops", tags=["ops"])

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class _Job:
    id: str
    kind: str
    status: str = "idle"  # idle|running|done|stopped|error
    started_at: str | None = None
    finished_at: str | None = None
    progress: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    stop: threading.Event = field(default_factory=threading.Event, repr=False)
    thread: threading.Thread | None = field(default=None, repr=False)

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "error": self.error,
            "stop_requested": bool(self.stop.is_set()),
            "thread_alive": bool(self.thread and self.thread.is_alive()),
        }


class OpsManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._cache_bus_job: _Job | None = None
        self._cache_metro_job: _Job | None = None
        self._poll_eta_job: _Job | None = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "cache_bus_city": self._cache_bus_job.public_dict() if self._cache_bus_job else None,
                "cache_metro": self._cache_metro_job.public_dict() if self._cache_metro_job else None,
                "poll_eta_multi": self._poll_eta_job.public_dict() if self._poll_eta_job else None,
            }

    def stop_all(self) -> None:
        with self._lock:
            jobs = [self._cache_bus_job, self._cache_metro_job, self._poll_eta_job]
        for j in jobs:
            if j and j.status == "running":
                j.stop.set()

    def start_cache_bus_city(
        self,
        *,
        settings,
        store,
        city: str,
        refresh: bool,
        max_routes: int,
        sleep_seconds: float,
    ) -> _Job:
        with self._lock:
            if self._cache_bus_job and self._cache_bus_job.status == "running":
                return self._cache_bus_job
            job = _Job(id=str(uuid.uuid4()), kind="cache_bus_city", status="running", started_at=_utc_now_iso())
            self._cache_bus_job = job

        def _run() -> None:
            try:
                client = TdxBusClient(settings)
                repo = BusRepository(settings=settings, store=store, client=client)
                try:
                    routes = repo.list_routes(city=city, refresh=refresh)
                    total = len(routes)
                    job.progress.update({"city": city, "total_routes": total, "cached_routes": 0})

                    limit = max_routes if max_routes and max_routes > 0 else None
                    cached = 0
                    for r in routes:
                        if job.stop.is_set():
                            job.status = "stopped"
                            job.finished_at = _utc_now_iso()
                            return
                        route_uid = r.get("route_uid")
                        if not route_uid:
                            continue
                        repo.list_route_stops(route_uid=route_uid, city=city, refresh=refresh)
                        cached += 1
                        job.progress.update({"cached_routes": cached, "last_route_uid": route_uid})
                        if limit is not None and cached >= limit:
                            break
                        if sleep_seconds:
                            time.sleep(max(0.0, float(sleep_seconds)))
                finally:
                    client.close()

                job.status = "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("cache_bus_city failed")

        t = threading.Thread(target=_run, name="cache_bus_city", daemon=True)
        job.thread = t
        t.start()
        return job

    def stop_cache_bus_city(self) -> None:
        with self._lock:
            job = self._cache_bus_job
        if job and job.status == "running":
            job.stop.set()

    def start_cache_metro(
        self,
        *,
        settings,
        store,
        operator: str,
        refresh: bool,
    ) -> _Job:
        with self._lock:
            if self._cache_metro_job and self._cache_metro_job.status == "running":
                return self._cache_metro_job
            job = _Job(id=str(uuid.uuid4()), kind="cache_metro", status="running", started_at=_utc_now_iso())
            self._cache_metro_job = job

        def _run() -> None:
            try:
                client = TdxMetroClient(settings)
                repo = MetroRepository(settings=settings, store=store, client=client)
                try:
                    stations = repo.list_stations(operator=operator, refresh=refresh)
                    job.progress.update({"operator": operator, "stations": len(stations)})
                finally:
                    client.close()
                job.status = "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("cache_metro failed")

        t = threading.Thread(target=_run, name="cache_metro", daemon=True)
        job.thread = t
        t.start()
        return job

    def start_poll_eta_multi(
        self,
        *,
        settings,
        store,
        city: str,
        route_ids: list[str],
        cycle_interval_seconds: int,
        between_routes_seconds: int,
    ) -> _Job:
        route_ids = sorted({r for r in route_ids if r})
        if not route_ids:
            raise ValueError("No routes provided.")

        with self._lock:
            if self._poll_eta_job and self._poll_eta_job.status == "running":
                return self._poll_eta_job
            job = _Job(id=str(uuid.uuid4()), kind="poll_eta_multi", status="running", started_at=_utc_now_iso())
            job.progress.update(
                {
                    "city": city,
                    "routes": route_ids,
                    "route_count": len(route_ids),
                    "cycle_interval_seconds": int(cycle_interval_seconds),
                    "between_routes_seconds": int(between_routes_seconds),
                    "inserted_total": 0,
                    "cycles": 0,
                }
            )
            self._poll_eta_job = job

        def _run() -> None:
            try:
                client = TdxBusClient(settings)
                try:
                    while not job.stop.is_set():
                        cycle_start = datetime.now(timezone.utc)
                        inserted_cycle = 0
                        for route_uid in route_ids:
                            if job.stop.is_set():
                                break
                            inserted = collect_eta_snapshot(
                                settings=settings,
                                store=store,
                                client=client,
                                route_uid=route_uid,
                                city=city,
                            )
                            inserted_cycle += inserted
                            job.progress.update(
                                {
                                    "last_route_uid": route_uid,
                                    "inserted_total": int(job.progress.get("inserted_total") or 0) + int(inserted),
                                }
                            )
                            if between_routes_seconds:
                                time.sleep(max(0.0, float(between_routes_seconds)))

                        job.progress.update(
                            {
                                "cycles": int(job.progress.get("cycles") or 0) + 1,
                                "last_cycle_inserted": inserted_cycle,
                                "last_cycle_at": _utc_now_iso(),
                            }
                        )

                        if job.stop.is_set():
                            break

                        elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
                        sleep_s = max(0.0, float(cycle_interval_seconds) - elapsed)
                        if sleep_s:
                            time.sleep(sleep_s)

                finally:
                    client.close()

                job.status = "stopped" if job.stop.is_set() else "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("poll_eta_multi failed")

        t = threading.Thread(target=_run, name="poll_eta_multi", daemon=True)
        job.thread = t
        t.start()
        return job

    def stop_poll_eta_multi(self) -> None:
        with self._lock:
            job = self._poll_eta_job
        if job and job.status == "running":
            job.stop.set()


def _get_ops(request: Request) -> OpsManager:
    ops = getattr(request.app.state, "ops_manager", None)
    if ops is None:
        ops = OpsManager()
        request.app.state.ops_manager = ops
    return ops


@router.get("/status")
def ops_status(request: Request):
    return _get_ops(request).snapshot()


class CacheBusCityRequest(BaseModel):
    city: str | None = None
    refresh: bool = False
    max_routes: int = Field(default=0, ge=0)
    sleep_seconds: float = Field(default=0.2, ge=0.0, le=10.0)


@router.post("/cache/bus_city/start")
def cache_bus_city_start(request: Request, body: CacheBusCityRequest):
    deps = get_deps(request)
    city = body.city or deps.settings.tdx.default_city
    ops = _get_ops(request)
    try:
        job = ops.start_cache_bus_city(
            settings=deps.settings,
            store=deps.store,
            city=city,
            refresh=body.refresh,
            max_routes=int(body.max_routes),
            sleep_seconds=float(body.sleep_seconds),
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return job.public_dict()


@router.post("/cache/bus_city/stop")
def cache_bus_city_stop(request: Request):
    ops = _get_ops(request)
    ops.stop_cache_bus_city()
    return {"stopped": True}


class CacheMetroRequest(BaseModel):
    operator: str | None = None
    refresh: bool = False


@router.post("/cache/metro/start")
def cache_metro_start(request: Request, body: CacheMetroRequest):
    deps = get_deps(request)
    operator = body.operator or deps.settings.tdx.default_metro_operator
    ops = _get_ops(request)
    try:
        job = ops.start_cache_metro(
            settings=deps.settings,
            store=deps.store,
            operator=operator,
            refresh=body.refresh,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return job.public_dict()


class PollEtaMultiRequest(BaseModel):
    city: str | None = None
    route_ids: list[str] = Field(default_factory=list)
    from_commute_plans: bool = False
    cycle_interval_seconds: int = Field(default=0, ge=0, le=3600)
    between_routes_seconds: int = Field(default=0, ge=0, le=60)


def _routes_from_plans(settings) -> list[str]:
    out: set[str] = set()
    for plan in settings.commute.plans:
        if plan.legs:
            for leg in plan.legs:
                if leg.mode == "bus" and leg.bus is not None:
                    out.add(leg.bus.route_id)
        elif plan.bus is not None:
            out.add(plan.bus.route_id)
    return sorted(out)


@router.post("/poll_eta_multi/start")
def poll_eta_multi_start(request: Request, body: PollEtaMultiRequest):
    deps = get_deps(request)
    city = body.city or deps.settings.tdx.default_city

    routes: list[str] = list(body.route_ids or [])
    if body.from_commute_plans:
        routes.extend(_routes_from_plans(deps.settings))
    routes = sorted({r for r in routes if r})
    if not routes:
        raise HTTPException(status_code=400, detail="No routes provided.")

    cycle = (
        int(body.cycle_interval_seconds)
        if body.cycle_interval_seconds
        else deps.settings.ingestion.eta_multi_cycle_interval_seconds
    )
    between = (
        int(body.between_routes_seconds)
        if body.between_routes_seconds
        else deps.settings.ingestion.eta_multi_between_routes_seconds
    )

    ops = _get_ops(request)
    try:
        job = ops.start_poll_eta_multi(
            settings=deps.settings,
            store=deps.store,
            city=city,
            route_ids=routes,
            cycle_interval_seconds=cycle,
            between_routes_seconds=between,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return job.public_dict()


@router.post("/poll_eta_multi/stop")
def poll_eta_multi_stop(request: Request):
    ops = _get_ops(request)
    ops.stop_poll_eta_multi()
    return {"stopped": True}
