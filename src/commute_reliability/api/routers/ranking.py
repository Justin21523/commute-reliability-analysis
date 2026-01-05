from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from commute_reliability.analytics.ranking import rank_bus_routes
from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime

router = APIRouter(prefix="/ranking", tags=["ranking"])


@router.get("/bus")
def bus_ranking(
    request: Request,
    start: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    end: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    city: str | None = None,
    top_n: int | None = Query(None, ge=1, le=200),
    min_observations: int | None = Query(None, ge=0, le=1_000_000),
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
        return rank_bus_routes(
            settings=deps.settings,
            store=store,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            top_n=top_n,
            min_observations=min_observations,
            horizon_seconds=horizon_seconds,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

