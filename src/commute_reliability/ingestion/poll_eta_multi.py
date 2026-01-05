from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from commute_reliability.config import load_settings
from commute_reliability.ingestion.eta_snapshots import collect_eta_snapshot
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Poll TDX bus ETA for multiple routes and store observations (SQLite).")
    p.add_argument("--city", default=None, help="TDX city (default from config).")
    p.add_argument("--route-id", action="append", default=[], help="TDX RouteUID (repeatable).")
    p.add_argument("--routes-file", default=None, help="Text file with one RouteUID per line.")
    p.add_argument(
        "--from-commute-plans",
        action="store_true",
        help="Extract unique RouteUIDs from configured commute plans (commute.plans / commute.plans_path).",
    )
    p.add_argument("--minutes", type=int, default=0, help="Stop after N minutes (0 = run forever).")
    p.add_argument("--cycle-interval", type=int, default=0, help="Seconds per full route cycle (0 = config default).")
    p.add_argument("--between-routes", type=int, default=0, help="Seconds between routes (0 = config default).")
    p.add_argument("--once", action="store_true", help="Collect a single cycle and exit.")
    return p.parse_args()


def _load_routes_from_file(path: str) -> list[str]:
    p = Path(path)
    lines = p.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def _extract_routes_from_plans(settings) -> list[str]:
    routes: set[str] = set()
    for plan in settings.commute.plans:
        if plan.legs:
            for leg in plan.legs:
                if leg.mode == "bus" and leg.bus is not None:
                    routes.add(leg.bus.route_id)
        elif plan.bus is not None:
            routes.add(plan.bus.route_id)
    return sorted(routes)


def main() -> None:
    load_dotenv()
    args = _parse_args()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    routes: list[str] = list(args.route_id or [])
    if args.routes_file:
        routes.extend(_load_routes_from_file(args.routes_file))
    if args.from_commute_plans:
        routes.extend(_extract_routes_from_plans(settings))

    routes = sorted(set(r for r in routes if r))
    if not routes:
        raise SystemExit("No routes provided. Use --route-id, --routes-file, or --from-commute-plans.")

    store = SQLiteStore(settings.storage.sqlite_path)
    client = TdxBusClient(settings)

    city = args.city or settings.tdx.default_city
    cycle_interval = args.cycle_interval or settings.ingestion.eta_multi_cycle_interval_seconds
    between_routes = args.between_routes or settings.ingestion.eta_multi_between_routes_seconds

    deadline = None
    if args.minutes and args.minutes > 0:
        deadline = datetime.now(timezone.utc) + timedelta(minutes=args.minutes)

    logger.info("Polling %s routes (city=%s)", len(routes), city)

    try:
        while True:
            cycle_start = datetime.now(timezone.utc)
            inserted_total = 0
            for route_uid in routes:
                inserted = collect_eta_snapshot(
                    settings=settings,
                    store=store,
                    client=client,
                    route_uid=route_uid,
                    city=city,
                )
                inserted_total += inserted
                logger.info("Route %s: inserted %s ETA observations", route_uid, inserted)
                if between_routes:
                    time.sleep(between_routes)

            logger.info("Cycle inserted total=%s", inserted_total)
            if args.once:
                return
            if deadline and datetime.now(timezone.utc) >= deadline:
                return

            elapsed = (datetime.now(timezone.utc) - cycle_start).total_seconds()
            sleep_s = max(0.0, float(cycle_interval) - elapsed)
            if sleep_s:
                time.sleep(sleep_s)
    finally:
        client.close()


if __name__ == "__main__":
    main()
