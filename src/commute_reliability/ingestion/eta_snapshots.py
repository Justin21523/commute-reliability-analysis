from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from commute_reliability.config import Settings
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.storage.sqlite import SQLiteStore

logger = logging.getLogger(__name__)


def collect_eta_snapshot(
    *,
    settings: Settings,
    store: SQLiteStore,
    client: TdxBusClient,
    route_uid: str,
    city: str | None = None,
) -> int:
    city = city or settings.tdx.default_city
    captured_at = datetime.now(timezone.utc).isoformat()

    raw_records = client.estimated_time_of_arrival(route_uid=route_uid, city=city)
    observations: list[dict[str, Any]] = []

    for r in raw_records:
        observations.append(
            {
                "captured_at": captured_at,
                "city": city,
                "route_uid": r.get("RouteUID") or route_uid,
                "route_id": r.get("RouteID"),
                "route_name_zh": (r.get("RouteName") or {}).get("Zh_tw"),
                "direction": r.get("Direction"),
                "stop_uid": r.get("StopUID"),
                "stop_id": r.get("StopID"),
                "stop_name_zh": (r.get("StopName") or {}).get("Zh_tw"),
                "plate_numb": r.get("PlateNumb"),
                "estimate_time_seconds": r.get("EstimateTime"),
                "stop_status": r.get("StopStatus"),
                "src_update_time": r.get("SrcUpdateTime"),
                "tdx_update_time": r.get("UpdateTime"),
                "raw": r,
            }
        )

    inserted = store.insert_eta_observations(observations)

    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.ingestion.retention_days)
    pruned = store.prune_eta_observations(cutoff.isoformat())
    if pruned:
        logger.info("Pruned %s old ETA observations", pruned)

    return inserted

