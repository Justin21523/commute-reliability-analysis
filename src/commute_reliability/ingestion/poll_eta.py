from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv

from commute_reliability.config import load_settings
from commute_reliability.ingestion.eta_snapshots import collect_eta_snapshot
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Poll TDX bus ETA and store observations (SQLite).")
    p.add_argument("--route-id", required=True, help="TDX RouteUID (used as route_id in the MVP API).")
    p.add_argument("--city", default=None, help="TDX city (default from config).")
    p.add_argument("--minutes", type=int, default=0, help="Stop after N minutes (0 = run forever).")
    p.add_argument("--interval", type=int, default=0, help="Polling interval seconds (0 = config default).")
    p.add_argument("--once", action="store_true", help="Collect a single snapshot and exit.")
    return p.parse_args()


def main() -> None:
    load_dotenv()
    args = _parse_args()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    store = SQLiteStore(settings.storage.sqlite_path)
    client = TdxBusClient(settings)

    interval = args.interval or settings.ingestion.eta_snapshot_interval_seconds
    deadline = None
    if args.minutes and args.minutes > 0:
        deadline = datetime.now(timezone.utc) + timedelta(minutes=args.minutes)

    try:
        while True:
            inserted = collect_eta_snapshot(
                settings=settings,
                store=store,
                client=client,
                route_uid=args.route_id,
                city=args.city,
            )
            logger.info("Inserted %s ETA observations", inserted)
            if args.once:
                return
            if deadline and datetime.now(timezone.utc) >= deadline:
                return
            time.sleep(interval)
    finally:
        client.close()


if __name__ == "__main__":
    main()

