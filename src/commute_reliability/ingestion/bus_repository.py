from __future__ import annotations

"""
BusRepository: cache-first access to TDX bus reference data.

This repository sits in the ingestion layer and provides a beginner-friendly contract:
- Prefer reading from local SQLite cache for speed and reproducibility.
- Refresh from TDX only when cache is stale or when the caller forces `refresh=True`.
- Allow "offline mode" (client is None) so the app can still function with existing cache.

Why a repository instead of calling the client directly from routers:
- Routers should orchestrate HTTP I/O, not own caching rules or persistence details.
- Centralizing TTL/refresh logic prevents subtle inconsistencies across endpoints.
- It becomes easier to test behavior without network access by swapping `client=None`.
"""

# Import logging to emit operational logs when refreshing cache (useful for debugging and demos).
import logging
# Import datetime utilities to compute cache age in a timezone-safe way (use UTC internally).
from datetime import datetime, timezone

# Import Settings so TTLs and default city come from config (no hard-coded constants).
from commute_reliability.config import Settings
# Import the TDX client interface; it may be None to support offline/cache-only mode.
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
# Import SQLiteStore so this repository can persist and read cached reference data.
from commute_reliability.storage.sqlite import SQLiteStore

# Create a module-level logger so log records include the repository module path.
logger = logging.getLogger(__name__)


class BusRepository:
    def __init__(self, *, settings: Settings, store: SQLiteStore, client: TdxBusClient | None):
        # Store Settings so TTLs/default city can be read for every call without reloading config.
        self._settings = settings
        # Store SQLite handle so all reads/writes go through the same persistence abstraction.
        self._store = store
        # Store the optional network client; when None we can still serve cached data.
        self._client = client

    @staticmethod
    def _age_seconds(updated_at: datetime) -> float:
        # Compute cache age in seconds using UTC so daylight saving/local timezone does not matter.
        return (datetime.now(timezone.utc) - updated_at).total_seconds()

    def list_routes(self, *, city: str | None = None, refresh: bool = False) -> list[dict]:
        # Default city is configured in Settings so UI inputs can be optional.
        city = city or self._settings.tdx.default_city

        # When refresh is False, we first try to serve from SQLite if the cache is still fresh.
        if not refresh:
            # Ask the store for the newest `updated_at` in the cache for this city.
            status = self._store.cache_status("bus_routes", "city = ?", (city,))
            # Only treat cache as usable when we actually have an updated timestamp.
            if status.is_fresh and status.updated_at:
                # Compare cache age against the configured TTL (no magic numbers in code).
                if self._age_seconds(status.updated_at) <= self._settings.cache.routes_ttl_seconds:
                    # Return cached routes (fast, offline-friendly, deterministic for analytics).
                    return self._store.list_routes(city)

        # If we do not have a network client, we can only return cached data (offline mode).
        if self._client is None:
            # Try cache anyway (even if stale) because stale data is better than nothing for demos.
            cached = self._store.list_routes(city)
            # If we have anything cached and the caller did not force refresh, return it.
            if cached and not refresh:
                return cached
            # If refresh is forced or cache is empty, we must fail because we cannot call TDX.
            raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

        # At this point we have a client, so we can fetch fresh data from TDX and update the cache.
        logger.info("Refreshing routes cache for city=%s", city)
        # Fetch the latest routes list from TDX (network I/O).
        routes = self._client.list_routes(city=city)
        # Upsert into SQLite so future calls (and analytics) use persisted reference data.
        self._store.upsert_routes(city, routes)
        # Return the normalized list view from SQLite (keeps output consistent between cache/refresh).
        return self._store.list_routes(city)

    def list_route_stops(
        self,
        *,
        route_uid: str,
        city: str | None = None,
        refresh: bool = False,
    ) -> list[dict]:
        # Default city from Settings to keep call sites simple.
        city = city or self._settings.tdx.default_city

        # When refresh is False, prefer SQLite cache if the TTL has not expired yet.
        if not refresh:
            # Route stops are cached per (city, route_uid) because a route can differ by city.
            status = self._store.cache_status(
                "bus_route_stops", "city = ? AND route_uid = ?", (city, route_uid)
            )
            # Only consider cache valid when we have a timestamp.
            if status.is_fresh and status.updated_at:
                # Use configured TTL for stop lists; stops change less frequently than ETAs.
                if self._age_seconds(status.updated_at) <= self._settings.cache.route_stops_ttl_seconds:
                    # Return cached stops-of-route for UI candidate selection and analytics joins.
                    return self._store.list_route_stops(city, route_uid)

        # If the network client is missing, fall back to cache-only behavior (same pattern as routes).
        if self._client is None:
            # Return cached data if available and the caller did not explicitly request refresh.
            cached = self._store.list_route_stops(city, route_uid)
            if cached and not refresh:
                return cached
            # Without cached data (or with refresh forced), we cannot proceed without TDX.
            raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

        # Refresh from TDX when cache is stale or when explicitly requested.
        logger.info("Refreshing route stops cache for city=%s route_uid=%s", city, route_uid)
        # Fetch stop-of-route records from TDX; response typically includes direction groups.
        records = self._client.stop_of_route(route_uid=route_uid, city=city)
        # Normalize each direction group into SQLite rows so later queries are simple.
        for r in records:
            # Direction is expected to be 0/1; default to 0 when missing to be defensive.
            direction = int(r.get("Direction") or 0)
            # Stops is the list of stop metadata for that direction.
            stops = r.get("Stops") or []
            # Replace stops for this (city, route_uid, direction) so the cache stays coherent.
            self._store.replace_route_stops(city, route_uid, direction, stops)
        # Return the flattened stops list view from SQLite (consistent output across code paths).
        return self._store.list_route_stops(city, route_uid)
