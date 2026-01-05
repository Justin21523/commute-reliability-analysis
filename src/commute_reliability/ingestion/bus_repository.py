from __future__ import annotations

import logging
from datetime import datetime, timezone

from commute_reliability.config import Settings
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.storage.sqlite import SQLiteStore

logger = logging.getLogger(__name__)


class BusRepository:
    def __init__(self, *, settings: Settings, store: SQLiteStore, client: TdxBusClient | None):
        self._settings = settings
        self._store = store
        self._client = client

    @staticmethod
    def _age_seconds(updated_at: datetime) -> float:
        return (datetime.now(timezone.utc) - updated_at).total_seconds()

    def list_routes(self, *, city: str | None = None, refresh: bool = False) -> list[dict]:
        city = city or self._settings.tdx.default_city

        if not refresh:
            status = self._store.cache_status("bus_routes", "city = ?", (city,))
            if status.is_fresh and status.updated_at:
                if self._age_seconds(status.updated_at) <= self._settings.cache.routes_ttl_seconds:
                    return self._store.list_routes(city)

        if self._client is None:
            cached = self._store.list_routes(city)
            if cached and not refresh:
                return cached
            raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

        logger.info("Refreshing routes cache for city=%s", city)
        routes = self._client.list_routes(city=city)
        self._store.upsert_routes(city, routes)
        return self._store.list_routes(city)

    def list_route_stops(
        self,
        *,
        route_uid: str,
        city: str | None = None,
        refresh: bool = False,
    ) -> list[dict]:
        city = city or self._settings.tdx.default_city

        if not refresh:
            status = self._store.cache_status(
                "bus_route_stops", "city = ? AND route_uid = ?", (city, route_uid)
            )
            if status.is_fresh and status.updated_at:
                if self._age_seconds(status.updated_at) <= self._settings.cache.route_stops_ttl_seconds:
                    return self._store.list_route_stops(city, route_uid)

        if self._client is None:
            cached = self._store.list_route_stops(city, route_uid)
            if cached and not refresh:
                return cached
            raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

        logger.info("Refreshing route stops cache for city=%s route_uid=%s", city, route_uid)
        records = self._client.stop_of_route(route_uid=route_uid, city=city)
        for r in records:
            direction = int(r.get("Direction") or 0)
            stops = r.get("Stops") or []
            self._store.replace_route_stops(city, route_uid, direction, stops)
        return self._store.list_route_stops(city, route_uid)
