from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from commute_reliability.api.deps import get_deps, get_metro_repo
from commute_reliability.ingestion.metro_repository import MetroRepository

router = APIRouter(prefix="/metro", tags=["metro"])


@router.get("/stations")
def list_metro_stations(
    request: Request,
    operator: str | None = None,
    refresh: bool = False,
    repo: MetroRepository = Depends(get_metro_repo),
):
    deps = get_deps(request)
    operator = operator or deps.settings.tdx.default_metro_operator
    try:
        stations = repo.list_stations(operator=operator, refresh=refresh)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"operator": operator, "count": len(stations), "stations": stations}

