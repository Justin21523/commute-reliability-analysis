from __future__ import annotations

import argparse
import logging
import time

from dotenv import load_dotenv

from commute_reliability.config import load_settings
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cache all bus routes and stops-of-route into SQLite.")
    p.add_argument("--city", default=None, help="TDX city (default from config).")
    p.add_argument("--refresh", action="store_true", help="Force refresh from TDX.")
    p.add_argument("--max-routes", type=int, default=0, help="Limit number of routes (0 = all).")
    p.add_argument("--sleep", type=float, default=0.2, help="Sleep seconds between StopOfRoute requests.")
    return p.parse_args()


def main() -> None:
    load_dotenv()
    args = _parse_args()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    store = SQLiteStore(settings.storage.sqlite_path)
    client = TdxBusClient(settings)
    repo = BusRepository(settings=settings, store=store, client=client)

    city = args.city or settings.tdx.default_city
    routes = repo.list_routes(city=city, refresh=args.refresh)
    logger.info("Routes=%s city=%s", len(routes), city)

    max_routes = args.max_routes if args.max_routes and args.max_routes > 0 else None
    count = 0
    try:
        for r in routes:
            route_uid = r.get("route_uid")
            if not route_uid:
                continue
            repo.list_route_stops(route_uid=route_uid, city=city, refresh=args.refresh)
            count += 1
            if count % 50 == 0:
                logger.info("Cached stops-of-route for %s routes", count)
            if max_routes is not None and count >= max_routes:
                break
            if args.sleep:
                time.sleep(args.sleep)
    finally:
        client.close()

    logger.info("Done. Cached stops-of-route for %s routes", count)


if __name__ == "__main__":
    main()
