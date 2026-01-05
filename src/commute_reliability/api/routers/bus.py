from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from commute_reliability.api.deps import get_bus_repo, get_deps
from commute_reliability.ingestion.bus_repository import BusRepository

router = APIRouter(prefix="/bus", tags=["bus"])


@router.get("/routes")
def list_routes(
    request: Request,
    city: str | None = None,
    refresh: bool = False,
    repo: BusRepository = Depends(get_bus_repo),
):
    deps = get_deps(request)
    city = city or deps.settings.tdx.default_city
    try:
        routes = repo.list_routes(city=city, refresh=refresh)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"city": city, "routes": routes}


@router.get("/stops")
def list_stops(
    request: Request,
    route_id: str = Query(..., description="TDX RouteUID (route_id in the MVP API)."),
    city: str | None = None,
    direction: int | None = Query(None, description="0/1 direction; omit to return both."),
    refresh: bool = False,
    repo: BusRepository = Depends(get_bus_repo),
):
    deps = get_deps(request)
    city = city or deps.settings.tdx.default_city
    try:
        stops = repo.list_route_stops(route_uid=route_id, city=city, refresh=refresh)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    if direction is not None:
        stops = [s for s in stops if int(s.get("direction") or -1) == direction]
    return {"city": city, "route_id": route_id, "stops": stops}
