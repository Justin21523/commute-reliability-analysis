from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
import yaml

from commute_reliability.analytics.candidates import generate_commute_candidates
from commute_reliability.analytics.commute import recommend_commute_plans
from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.config import CommutePlan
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


@router.get("/candidates")
def commute_candidates(
    request: Request,
    origin_lat: float = Query(..., ge=-90, le=90),
    origin_lon: float = Query(..., ge=-180, le=180),
    dest_lat: float = Query(..., ge=-90, le=90),
    dest_lon: float = Query(..., ge=-180, le=180),
    city: str | None = None,
    metro_operator: str | None = None,
    store: SQLiteStore = Depends(get_store),
):
    deps = get_deps(request)
    city = city or deps.settings.tdx.default_city
    try:
        return generate_commute_candidates(
            settings=deps.settings,
            store=store,
            city=city,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            metro_operator=metro_operator,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/candidates/recommendations")
def commute_candidate_recommendations(
    request: Request,
    origin_lat: float = Query(..., ge=-90, le=90),
    origin_lon: float = Query(..., ge=-180, le=180),
    dest_lat: float = Query(..., ge=-90, le=90),
    dest_lon: float = Query(..., ge=-180, le=180),
    start: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    end: str = Query(..., description="ISO datetime; if no timezone, interpreted as app timezone."),
    city: str | None = None,
    metro_operator: str | None = None,
    top_n: int | None = Query(None, ge=1, le=200),
    horizon_seconds: int | None = Query(None, ge=0, le=3600),
    store: SQLiteStore = Depends(get_store),
):
    deps = get_deps(request)
    city = city or deps.settings.tdx.default_city

    tz = ZoneInfo(deps.settings.app.timezone)
    try:
        start_utc = parse_iso_datetime(start, default_tz=tz)
        end_utc = parse_iso_datetime(end, default_tz=tz)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        candidates = generate_commute_candidates(
            settings=deps.settings,
            store=store,
            city=city,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            metro_operator=metro_operator,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    candidate_plans = []
    for k in ("bus_direct", "bus_to_metro", "bus_to_bus"):
        candidate_plans.extend(candidates.get(k) or [])
    try:
        validated = [CommutePlan.model_validate(p) for p in candidate_plans]
    except Exception as e:  # noqa: BLE001 - candidate generation should produce valid plans
        raise HTTPException(status_code=500, detail=f"Failed to validate candidates: {e}") from e

    try:
        recs = recommend_commute_plans(
            settings=deps.settings,
            store=store,
            start_utc=start_utc,
            end_utc=end_utc,
            city=city,
            top_n=top_n,
            horizon_seconds=horizon_seconds,
            plans_override=validated,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    return {"candidates": candidates, "recommendations": recs}


class SavePlansRequest(BaseModel):
    plans: list[dict] = Field(default_factory=list, description="List of CommutePlan dicts.")


@router.post("/plans/save")
def save_commute_plans(request: Request, body: SavePlansRequest):
    deps = get_deps(request)
    path = deps.settings.commute.plans_path
    if not path:
        raise HTTPException(
            status_code=400, detail="commute.plans_path is not set in config."
        )

    try:
        validated = [CommutePlan.model_validate(p) for p in body.plans]
        plans = [p.model_dump() for p in validated]
    except Exception as e:  # noqa: BLE001 - return validation errors as 400
        raise HTTPException(status_code=400, detail=f"Invalid plans payload: {e}") from e

    payload = {"commute": {"plans": plans}}
    try:
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(payload, f, allow_unicode=True, sort_keys=False)
    except OSError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    deps.settings.commute.plans = validated
    return {"saved": len(plans), "path": path}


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
