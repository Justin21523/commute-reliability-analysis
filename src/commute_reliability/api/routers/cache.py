from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from commute_reliability.api.deps import get_deps, get_store
from commute_reliability.storage.sqlite import SQLiteStore

router = APIRouter(prefix="/cache", tags=["cache"])


def _iso(dt) -> str | None:
    return dt.isoformat() if dt is not None else None


@router.get("/status")
def cache_status(
    request: Request,
    city: str | None = None,
    metro_operator: str | None = None,
    store: SQLiteStore = Depends(get_store),
):
    deps = get_deps(request)
    city = city or deps.settings.tdx.default_city
    operator = metro_operator or deps.settings.tdx.default_metro_operator

    routes_status = store.cache_status("bus_routes", "city = ?", (city,))
    stops_status = store.cache_status("bus_route_stops", "city = ?", (city,))
    metro_status = store.cache_status("metro_stations", "operator = ?", (operator,))

    with store.connect() as conn:
        routes_rows = conn.execute("SELECT COUNT(*) AS c FROM bus_routes WHERE city = ?", (city,)).fetchone()["c"]
        stops_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM bus_route_stops WHERE city = ?", (city,)
        ).fetchone()["c"]
        metro_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM metro_stations WHERE operator = ?", (operator,)
        ).fetchone()["c"]

    return {
        "city": city,
        "metro_operator": operator,
        "bus_routes": {
            "rows": int(routes_rows),
            "updated_at": _iso(routes_status.updated_at),
        },
        "bus_route_stops": {
            "rows": int(stops_rows),
            "updated_at": _iso(stops_status.updated_at),
        },
        "metro_stations": {
            "rows": int(metro_rows),
            "updated_at": _iso(metro_status.updated_at),
        },
    }

