from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from commute_reliability.analytics.commute import recommend_commute_plans
from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime

router = APIRouter(prefix="/commute", tags=["commute"])


@router.get("/plans")
def list_commute_plans(request: Request, city: str | None = None):
    deps = get_deps(request)
    plans = deps.settings.commute.plans
    if city:
        plans = [p for p in plans if (p.city or deps.settings.tdx.default_city) == city]
    return {"count": len(plans), "plans": [p.model_dump() for p in plans]}


@router.get("/recommendations")
def commute_recommendations(
    request: Request,
    start: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    end: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    city: str | None = None,
    top_n: int | None = Query(None, ge=1, le=200),
    horizon_seconds: int | None = Query(None, ge=0, le=3600),
    plan_id: str | None = Query(None, description="Optional: only evaluate a specific plan id."),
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
        return recommend_commute_plans(
            settings=deps.settings,
            store=store,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            top_n=top_n,
            horizon_seconds=horizon_seconds,
            plan_id=plan_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
