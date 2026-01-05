from __future__ import annotations

import logging
from datetime import datetime, timezone

from commute_reliability.config import Settings
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient
from commute_reliability.storage.sqlite import SQLiteStore

logger = logging.getLogger(__name__)


class MetroRepository:
    def __init__(self, *, settings: Settings, store: SQLiteStore, client: TdxMetroClient | None):
        self._settings = settings
        self._store = store
        self._client = client

    @staticmethod
    def _age_seconds(updated_at: datetime) -> float:
        return (datetime.now(timezone.utc) - updated_at).total_seconds()

    def list_stations(self, *, operator: str | None = None, refresh: bool = False) -> list[dict]:
        operator = operator or self._settings.tdx.default_metro_operator
        if not refresh:
            status = self._store.cache_status(
                "metro_stations", "operator = ?", (operator,)
            )
            if status.is_fresh and status.updated_at:
                if self._age_seconds(status.updated_at) <= self._settings.cache.metro_stations_ttl_seconds:
                    return self._store.list_metro_stations(operator)

        if self._client is None:
            cached = self._store.list_metro_stations(operator)
            if cached and not refresh:
                return cached
            raise RuntimeError("TDX client is unavailable (missing credentials or offline).")

        logger.info("Refreshing metro stations cache for operator=%s", operator)
        stations = self._client.list_stations(operator=operator)
        self._store.upsert_metro_stations(operator, stations)
        return self._store.list_metro_stations(operator)

