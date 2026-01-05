from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from commute_reliability.analytics.transfer_risk import compute_transfer_risk_report
from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime

router = APIRouter(prefix="/transfer", tags=["transfer"])


@router.get("/risk")
def transfer_risk(
    request: Request,
    route_id: str = Query(..., description="TDX RouteUID (route_id in the MVP API)."),
    stop_id: str = Query(..., description="TDX StopUID at the transfer stop."),
    direction: int | None = Query(None, description="0/1 direction (optional)."),
    start: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    end: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    city: str | None = None,
    buffer_seconds: float | None = Query(
        None, description="Slack seconds between predicted arrival (+ walk/buffer) and departure."
    ),
    eta_seconds: int | None = Query(
        None,
        ge=0,
        le=3600 * 6,
        description="Optional: predicted ETA seconds at `as_of` (used with `departure` to compute buffer).",
    ),
    departure: str | None = Query(
        None, description="Optional: connection departure time (ISO). Used with eta_seconds."
    ),
    as_of: str | None = Query(
        None,
        description="Optional: when the ETA was observed (ISO). Defaults to now. Used with eta_seconds.",
    ),
    walking_seconds: int | None = Query(None, ge=0, le=3600, description="Optional walking time seconds."),
    platform_buffer_seconds: int | None = Query(
        None, ge=0, le=3600, description="Optional station/platform buffer seconds."
    ),
    headway_seconds: int | None = Query(None, ge=0, le=3600, description="Optional metro headway seconds."),
    horizon_seconds: int | None = Query(None, ge=0, le=3600),
    store: SQLiteStore = Depends(get_store),
):
    deps = get_deps(request)
    tz = ZoneInfo(deps.settings.app.timezone)
    try:
        start_utc = parse_iso_datetime(start, default_tz=tz)
        end_utc = parse_iso_datetime(end, default_tz=tz)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        return compute_transfer_risk_report(
            settings=deps.settings,
            store=store,
            route_uid=route_id,
            stop_uid=stop_id,
            direction=direction,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            buffer_seconds=buffer_seconds,
            eta_seconds=eta_seconds,
            departure=departure,
            as_of=as_of,
            walking_seconds=walking_seconds,
            platform_buffer_seconds=platform_buffer_seconds,
            headway_seconds=headway_seconds,
            horizon_seconds=horizon_seconds,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
