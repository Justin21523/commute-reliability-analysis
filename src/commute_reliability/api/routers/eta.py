from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from commute_reliability.analytics.eta_accuracy import compute_eta_accuracy_report
from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime

router = APIRouter(prefix="/eta", tags=["eta"])


@router.get("/metrics")
def eta_metrics(
    request: Request,
    route_id: str = Query(..., description="TDX RouteUID (route_id in the MVP API)."),
    start: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    end: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    stop_id: str | None = Query(None, description="TDX StopUID (optional)."),
    direction: int | None = Query(None, description="0/1 direction (optional)."),
    city: str | None = None,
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
        return compute_eta_accuracy_report(
            settings=deps.settings,
            store=store,
            route_uid=route_id,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            stop_uid=stop_id,
            direction=direction,
            horizon_seconds=horizon_seconds,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
