from __future__ import annotations

"""
Ops router (Control Center).

Why this exists:
- This project intentionally starts with a "baseline" architecture (no Celery/Kafka) to stay simple.
- We still need operational workflows: cache reference data and poll ETA snapshots continuously.
- The simplest MVP approach is background daemon threads inside the FastAPI process.

Beginner-friendly warnings:
- Threads share memory with the web server, so race conditions are possible if you mutate shared state.
- Threads stop when the process stops; persist data (SQLite) if you want results to survive restarts.
- This approach is fine for a local MVP, but production systems usually isolate jobs into worker processes.
"""

# Import logging so job failures can be diagnosed from logs, not only from UI messages.
import logging
# Import threading because we implement background jobs with daemon threads (no external infra).
import threading
# Import time to add sleeps between requests (avoid rate limits and unnecessary upstream load).
import time
# Import uuid to generate unique job IDs for UI display and log correlation.
import uuid
# Import dataclass helpers to store job state in a structured, readable way.
from dataclasses import dataclass, field
# Import timezone-aware timestamps so job start/end times are consistent across environments.
from datetime import datetime, timezone
# Import Any because job progress is a JSON-like dict with mixed value types.
from typing import Any

# Import FastAPI primitives to define endpoints and return consistent error responses.
from fastapi import APIRouter, HTTPException, Request
# Import Pydantic to validate request bodies (helps beginners catch mistakes early).
from pydantic import BaseModel, Field

# Import dependency container so jobs can access Settings and the SQLite store.
from commute_reliability.api.deps import get_deps
# Import repositories/collectors that implement the actual caching and polling logic.
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.eta_snapshots import collect_eta_snapshot
from commute_reliability.ingestion.metro_repository import MetroRepository
# Import TDX clients (HTTP) used inside background workers.
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient

# All operational endpoints are grouped under /ops to keep concerns separated.
router = APIRouter(prefix="/ops", tags=["ops"])

# Create a module-level logger (standard Python practice) for consistent log naming.
logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    # We store timestamps in UTC to avoid confusion between local timezones in logs and UI.
    return datetime.now(timezone.utc).isoformat()


@dataclass
class _Job:
    # A stable job ID helps the UI show "this is the same job" and helps logs correlate events.
    id: str
    # A short label for the job type; the UI can show different kinds without parsing logic.
    kind: str
    # A small state machine for UI; keep values simple so beginners can reason about them.
    status: str = "idle"  # idle|running|done|stopped|error
    # Track start/end time so users can tell if a job is stuck or just slow.
    started_at: str | None = None
    finished_at: str | None = None
    # progress is a JSON-like bag for counters and last-seen identifiers.
    progress: dict[str, Any] = field(default_factory=dict)
    # Store a short error message (best-effort) for UI display when status == "error".
    error: str | None = None
    # stop is a cooperative cancellation flag; workers check it and exit cleanly when set.
    stop: threading.Event = field(default_factory=threading.Event, repr=False)
    # thread is stored only for observability; it is not JSON-serializable.
    thread: threading.Thread | None = field(default=None, repr=False)

    def public_dict(self) -> dict[str, Any]:
        # Convert internal job state into JSON-serializable primitives (no Thread/Event objects).
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "progress": self.progress,
            "error": self.error,
            # Expose stop state so the UI can show "stopping..." while the worker is exiting.
            "stop_requested": bool(self.stop.is_set()),
            # Expose liveness to help diagnose "job says running but thread died" situations.
            "thread_alive": bool(self.thread and self.thread.is_alive()),
        }


class OpsManager:
    # OpsManager stores job state for the current process and provides "single-flight" job execution.
    def __init__(self):
        # Protect job reference swaps with a lock to reduce races when multiple requests hit the API.
        self._lock = threading.Lock()
        # Keep one job slot per job type to avoid accidental duplicates in the MVP UI.
        self._cache_bus_job: _Job | None = None
        self._cache_metro_job: _Job | None = None
        self._poll_eta_job: _Job | None = None

    def snapshot(self) -> dict[str, Any]:
        # Snapshot is called frequently by the dashboard; keep it fast and JSON-friendly.
        with self._lock:
            return {
                "cache_bus_city": self._cache_bus_job.public_dict() if self._cache_bus_job else None,
                "cache_metro": self._cache_metro_job.public_dict() if self._cache_metro_job else None,
                "poll_eta_multi": self._poll_eta_job.public_dict() if self._poll_eta_job else None,
            }

    def stop_all(self) -> None:
        # Stop-all is used during application shutdown to request cooperative cancellation.
        with self._lock:
            # Copy references under lock so we do not race with job creation.
            jobs = [self._cache_bus_job, self._cache_metro_job, self._poll_eta_job]
        # Set stop flags outside the lock to keep lock hold times small.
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
        # Ensure only one "cache_bus_city" job runs at once (simple UX for MVP).
        with self._lock:
            if self._cache_bus_job and self._cache_bus_job.status == "running":
                return self._cache_bus_job
            # Create the job record now so the UI can display it immediately.
            job = _Job(id=str(uuid.uuid4()), kind="cache_bus_city", status="running", started_at=_utc_now_iso())
            self._cache_bus_job = job

        def _run() -> None:
            # Worker function runs in a background thread so HTTP requests stay responsive.
            try:
                # Use a fresh client so it reads current settings and maintains its own connection pool.
                client = TdxBusClient(settings)
                # Repository encapsulates TTL + SQLite cache logic so this worker stays high-level.
                repo = BusRepository(settings=settings, store=store, client=client)
                try:
                    # List routes (may fetch from TDX if refresh==True or cache is stale).
                    routes = repo.list_routes(city=city, refresh=refresh)
                    # Record totals so UI can show progress as a fraction.
                    total = len(routes)
                    job.progress.update({"city": city, "total_routes": total, "cached_routes": 0})

                    # Interpret 0 as "no limit" to keep UI inputs beginner-friendly.
                    limit = max_routes if max_routes and max_routes > 0 else None
                    cached = 0
                    for r in routes:
                        # Allow cooperative cancellation so "Stop" works without killing the server.
                        if job.stop.is_set():
                            job.status = "stopped"
                            job.finished_at = _utc_now_iso()
                            return
                        # RouteUID is the primary key for stop-of-route cache.
                        route_uid = r.get("route_uid")
                        if not route_uid:
                            continue
                        # Cache stops-of-route; candidate generation needs stop coordinates.
                        repo.list_route_stops(route_uid=route_uid, city=city, refresh=refresh)
                        cached += 1
                        # Update UI-facing progress so users can see that work is moving.
                        job.progress.update({"cached_routes": cached, "last_route_uid": route_uid})
                        # Respect max_routes limit if configured.
                        if limit is not None and cached >= limit:
                            break
                        # Add pacing to avoid hammering the upstream API.
                        if sleep_seconds:
                            time.sleep(max(0.0, float(sleep_seconds)))
                finally:
                    # Always close the client to release sockets (avoids resource leaks).
                    client.close()

                # If we reach here, the job completed successfully.
                job.status = "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                # On any exception, mark error state and log stack trace for debugging.
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("cache_bus_city failed")

        # Start a daemon thread so a process shutdown is not blocked by a long-running cache job.
        t = threading.Thread(target=_run, name="cache_bus_city", daemon=True)
        # Store thread reference for observability (we never serialize the Thread object).
        job.thread = t
        # Begin background work.
        t.start()
        # Return job record so the caller can display status immediately.
        return job

    def stop_cache_bus_city(self) -> None:
        # Request cancellation by setting the stop flag; the worker checks this between iterations.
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
        # Ensure only one "cache_metro" job runs at once.
        with self._lock:
            if self._cache_metro_job and self._cache_metro_job.status == "running":
                return self._cache_metro_job
            # Create the job record so UI can show "running" immediately.
            job = _Job(id=str(uuid.uuid4()), kind="cache_metro", status="running", started_at=_utc_now_iso())
            self._cache_metro_job = job

        def _run() -> None:
            # Worker: cache metro station metadata (used for bus→metro candidate generation).
            try:
                # Create a dedicated client so it uses current settings and closes cleanly.
                client = TdxMetroClient(settings)
                # Repository encapsulates caching and storage.
                repo = MetroRepository(settings=settings, store=store, client=client)
                try:
                    # List stations (may refresh from TDX depending on TTL/refresh flag).
                    stations = repo.list_stations(operator=operator, refresh=refresh)
                    # Record progress so the UI can confirm how many stations were cached.
                    job.progress.update({"operator": operator, "stations": len(stations)})
                finally:
                    # Close HTTP client to release connections.
                    client.close()
                # Mark successful completion.
                job.status = "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                # Capture error state and log stack trace.
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("cache_metro failed")

        # Run in a daemon thread to keep the web server responsive.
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
        # Deduplicate and sort routes so polling order is deterministic (helps debugging).
        route_ids = sorted({r for r in route_ids if r})
        if not route_ids:
            # Guard against empty inputs; the router also validates, but defense-in-depth is good.
            raise ValueError("No routes provided.")

        with self._lock:
            # Only allow one polling job because it already runs continuously.
            if self._poll_eta_job and self._poll_eta_job.status == "running":
                return self._poll_eta_job
            # Create a job record with initial progress counters.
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
            # Worker: repeatedly collect ETA snapshots for multiple routes and store into SQLite.
            try:
                # Reuse one client across routes; connection pooling reduces overhead.
                client = TdxBusClient(settings)
                try:
                    # Keep polling until cancelled.
                    while not job.stop.is_set():
                        # Track cycle start to maintain a stable polling interval.
                        cycle_start = datetime.now(timezone.utc)
                        inserted_cycle = 0
                        # Collect a snapshot per route (one call per route per cycle).
                        for route_uid in route_ids:
                            if job.stop.is_set():
                                break
                            # collect_eta_snapshot stores observations and prunes old rows (retention).
                            inserted = collect_eta_snapshot(
                                settings=settings,
                                store=store,
                                client=client,
                                route_uid=route_uid,
                                city=city,
                            )
                            inserted_cycle += inserted
                            # Update cumulative counters so the UI can show growth over time.
                            job.progress.update(
                                {
                                    "last_route_uid": route_uid,
                                    "inserted_total": int(job.progress.get("inserted_total") or 0) + int(inserted),
                                }
                            )
                            # Sleep between routes to reduce upstream pressure.
                            if between_routes_seconds:
                                time.sleep(max(0.0, float(between_routes_seconds)))

                        # Record per-cycle summary (handy when diagnosing why data is sparse).
                        job.progress.update(
                            {
                                "cycles": int(job.progress.get("cycles") or 0) + 1,
                                "last_cycle_inserted": inserted_cycle,
                                "last_cycle_at": _utc_now_iso(),
                            }
                        )

                        if job.stop.is_set():
                            break

                        # Sleep to maintain cycle interval (subtract the time spent inside this cycle).
                        elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
                        sleep_s = max(0.0, float(cycle_interval_seconds) - elapsed)
                        if sleep_s:
                            time.sleep(sleep_s)

                finally:
                    # Always close client to release sockets (avoids leaks on exceptions or stop).
                    client.close()

                # Mark job as stopped when cancelled; otherwise it is done (rare for polling jobs).
                job.status = "stopped" if job.stop.is_set() else "done"
                job.finished_at = _utc_now_iso()
            except Exception as e:  # pragma: no cover
                # Capture error state for UI and log stack trace for debugging.
                job.status = "error"
                job.error = str(e)
                job.finished_at = _utc_now_iso()
                logger.exception("poll_eta_multi failed")

        # Run polling in a daemon thread to avoid blocking web server request handling.
        t = threading.Thread(target=_run, name="poll_eta_multi", daemon=True)
        job.thread = t
        t.start()
        return job

    def stop_poll_eta_multi(self) -> None:
        # Request cancellation by setting the stop flag; the loop checks it each iteration.
        with self._lock:
            job = self._poll_eta_job
        if job and job.status == "running":
            job.stop.set()


def _get_ops(request: Request) -> OpsManager:
    # Store OpsManager on app.state so it behaves like a singleton per process.
    ops = getattr(request.app.state, "ops_manager", None)
    if ops is None:
        # Lazy initialization avoids side effects at import time.
        ops = OpsManager()
        request.app.state.ops_manager = ops
    return ops


@router.get("/status")
def ops_status(request: Request):
    # Return a JSON snapshot of all job slots for the dashboard.
    return _get_ops(request).snapshot()


class CacheBusCityRequest(BaseModel):
    # City is optional; default falls back to settings.tdx.default_city.
    city: str | None = None
    # refresh forces calls to TDX even if cache is fresh.
    refresh: bool = False
    # max_routes limits the amount of work for faster experiments (0 means unlimited).
    max_routes: int = Field(default=0, ge=0)
    # sleep_seconds paces requests and reduces the chance of being rate limited.
    sleep_seconds: float = Field(default=0.2, ge=0.0, le=10.0)


@router.post("/cache/bus_city/start")
def cache_bus_city_start(request: Request, body: CacheBusCityRequest):
    # Load dependencies so we can access current settings and the SQLite store.
    deps = get_deps(request)
    # Default to configured city to keep the dashboard inputs optional.
    city = body.city or deps.settings.tdx.default_city
    # Get (or create) the singleton OpsManager.
    ops = _get_ops(request)
    try:
        # Start the job and return job state so the UI can render it immediately.
        job = ops.start_cache_bus_city(
            settings=deps.settings,
            store=deps.store,
            city=city,
            refresh=body.refresh,
            max_routes=int(body.max_routes),
            sleep_seconds=float(body.sleep_seconds),
        )
    except RuntimeError as e:
        # Use 503 to indicate a runtime dependency is missing (e.g., missing credentials).
        raise HTTPException(status_code=503, detail=str(e)) from e
    return job.public_dict()


@router.post("/cache/bus_city/stop")
def cache_bus_city_stop(request: Request):
    # Ask the background worker to stop; it checks a stop flag between iterations.
    ops = _get_ops(request)
    ops.stop_cache_bus_city()
    return {"stopped": True}


class CacheMetroRequest(BaseModel):
    # Operator is optional; default falls back to settings.tdx.default_metro_operator.
    operator: str | None = None
    # refresh forces calls to TDX even if cache is fresh.
    refresh: bool = False


@router.post("/cache/metro/start")
def cache_metro_start(request: Request, body: CacheMetroRequest):
    # Load current dependencies for defaults.
    deps = get_deps(request)
    # Default to settings operator for beginner-friendly UI.
    operator = body.operator or deps.settings.tdx.default_metro_operator
    ops = _get_ops(request)
    try:
        # Start metro cache job in the background.
        job = ops.start_cache_metro(
            settings=deps.settings,
            store=deps.store,
            operator=operator,
            refresh=body.refresh,
        )
    except RuntimeError as e:
        # Return 503 when the job cannot start due to missing runtime dependencies.
        raise HTTPException(status_code=503, detail=str(e)) from e
    return job.public_dict()


class PollEtaMultiRequest(BaseModel):
    # City is optional; default falls back to settings.tdx.default_city.
    city: str | None = None
    # route_ids are RouteUID strings; the UI can provide explicit routes to poll.
    route_ids: list[str] = Field(default_factory=list)
    # If true, we also poll routes referenced in configured commute plans (convenience feature).
    from_commute_plans: bool = False
    # Optional overrides; 0 means "use config default" to keep UI simple.
    cycle_interval_seconds: int = Field(default=0, ge=0, le=3600)
    between_routes_seconds: int = Field(default=0, ge=0, le=60)


def _routes_from_plans(settings) -> list[str]:
    # Extract RouteUIDs from configured commute plans so polling can cover "important" routes.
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
    # Load dependencies so we can read defaults from settings.
    deps = get_deps(request)
    city = body.city or deps.settings.tdx.default_city

    # Start with explicit routes from the request body.
    routes: list[str] = list(body.route_ids or [])
    # Optionally include routes referenced by configured commute plans.
    if body.from_commute_plans:
        routes.extend(_routes_from_plans(deps.settings))
    # Deduplicate and drop empty strings to avoid wasted API calls.
    routes = sorted({r for r in routes if r})
    if not routes:
        # Fail fast so the UI can show an actionable error (select routes or enable from_commute_plans).
        raise HTTPException(status_code=400, detail="No routes provided.")

    # Use overrides when present; otherwise fall back to config defaults.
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
        # Start background polling and return job state for UI feedback.
        job = ops.start_poll_eta_multi(
            settings=deps.settings,
            store=deps.store,
            city=city,
            route_ids=routes,
            cycle_interval_seconds=cycle,
            between_routes_seconds=between,
        )
    except RuntimeError as e:
        # 503 signals missing runtime prerequisites (credentials/offline).
        raise HTTPException(status_code=503, detail=str(e)) from e
    except ValueError as e:
        # 400 signals a user input problem (e.g., empty route list).
        raise HTTPException(status_code=400, detail=str(e)) from e
    return job.public_dict()


@router.post("/poll_eta_multi/stop")
def poll_eta_multi_stop(request: Request):
    # Stop the polling loop by setting a stop flag; the worker exits cooperatively.
    ops = _get_ops(request)
    ops.stop_poll_eta_multi()
    return {"stopped": True}
