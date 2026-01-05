from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

from commute_reliability.analytics.candidates import generate_commute_candidates
from commute_reliability.analytics.commute import recommend_commute_plans
from commute_reliability.config import CommutePlan, load_settings
from commute_reliability.ingestion.bus_repository import BusRepository
from commute_reliability.ingestion.metro_repository import MetroRepository
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore
from commute_reliability.utils.time import parse_iso_datetime


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Bootstrap an end-to-end commute workflow: cache geometry, generate candidates, "
            "save plans, and optionally score candidates."
        )
    )
    p.add_argument("--city", default=None, help="TDX city (default from config).")
    p.add_argument("--origin-lat", type=float, required=True)
    p.add_argument("--origin-lon", type=float, required=True)
    p.add_argument("--dest-lat", type=float, required=True)
    p.add_argument("--dest-lon", type=float, required=True)
    p.add_argument("--metro-operator", default=None, help="Metro operator (default from config, e.g., TRTC).")

    p.add_argument("--cache-bus", action="store_true", help="Cache bus routes and stops-of-route.")
    p.add_argument("--cache-metro", action="store_true", help="Cache metro station metadata.")
    p.add_argument("--refresh", action="store_true", help="Force refresh caches from TDX.")
    p.add_argument("--max-routes", type=int, default=0, help="Limit bus routes to cache (0 = all).")
    p.add_argument("--sleep", type=float, default=0.2, help="Sleep seconds between StopOfRoute requests.")

    p.add_argument("--save-plans", action="store_true", help="Write generated candidates to commute.plans_path.")
    p.add_argument("--plans-path", default=None, help="Override commute.plans_path for this run.")

    p.add_argument("--score", action="store_true", help="Score generated candidates (requires ETA observations).")
    p.add_argument("--score-start", default=None, help="ISO datetime (optional).")
    p.add_argument("--score-end", default=None, help="ISO datetime (optional).")
    p.add_argument("--score-window-minutes", type=int, default=180, help="If no start/end, score last N minutes.")
    p.add_argument("--top-n", type=int, default=20, help="Top N plans to print when scoring.")
    p.add_argument("--horizon-seconds", type=int, default=0, help="Override ETA horizon seconds (0 = default).")
    return p.parse_args()


def _write_plans(path: str | Path, plans: list[CommutePlan]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {"commute": {"plans": [pl.model_dump() for pl in plans]}}
    with p.open("w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, allow_unicode=True, sort_keys=False)


def _cache_bus(
    *,
    logger: logging.Logger,
    settings,
    store: SQLiteStore,
    city: str,
    refresh: bool,
    max_routes: int,
    sleep_s: float,
) -> None:
    client = TdxBusClient(settings)
    repo = BusRepository(settings=settings, store=store, client=client)
    try:
        routes = repo.list_routes(city=city, refresh=refresh)
        logger.info("Bus routes=%s city=%s", len(routes), city)
        limit = max_routes if max_routes and max_routes > 0 else None
        count = 0
        for r in routes:
            route_uid = r.get("route_uid")
            if not route_uid:
                continue
            repo.list_route_stops(route_uid=route_uid, city=city, refresh=refresh)
            count += 1
            if count % 50 == 0:
                logger.info("Cached stops-of-route for %s routes", count)
            if limit is not None and count >= limit:
                break
            if sleep_s:
                time.sleep(sleep_s)
        logger.info("Cached stops-of-route for %s routes", count)
    finally:
        client.close()


def _cache_metro(
    *,
    logger: logging.Logger,
    settings,
    store: SQLiteStore,
    operator: str,
    refresh: bool,
) -> None:
    client = TdxMetroClient(settings)
    repo = MetroRepository(settings=settings, store=store, client=client)
    try:
        stations = repo.list_stations(operator=operator, refresh=refresh)
        logger.info("Metro stations=%s operator=%s", len(stations), operator)
    finally:
        client.close()


def main() -> None:
    load_dotenv()
    args = _parse_args()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    city = args.city or settings.tdx.default_city
    operator = args.metro_operator or settings.tdx.default_metro_operator

    plans_path = args.plans_path or settings.commute.plans_path
    if args.save_plans and not plans_path:
        raise SystemExit("commute.plans_path is not set; pass --plans-path or set it in config.")

    store = SQLiteStore(settings.storage.sqlite_path)

    if args.cache_bus:
        _cache_bus(
            logger=logger,
            settings=settings,
            store=store,
            city=city,
            refresh=args.refresh,
            max_routes=args.max_routes,
            sleep_s=args.sleep,
        )
    if args.cache_metro:
        _cache_metro(
            logger=logger,
            settings=settings,
            store=store,
            operator=operator,
            refresh=args.refresh,
        )

    candidates = generate_commute_candidates(
        settings=settings,
        store=store,
        city=city,
        origin_lat=float(args.origin_lat),
        origin_lon=float(args.origin_lon),
        dest_lat=float(args.dest_lat),
        dest_lon=float(args.dest_lon),
        metro_operator=operator,
    )

    plan_dicts: list[dict] = []
    for k in ("bus_direct", "bus_to_bus", "bus_to_metro"):
        plan_dicts.extend(candidates.get(k) or [])

    validated = [CommutePlan.model_validate(p) for p in plan_dicts]
    logger.info(
        "Generated candidates=%s (bus_direct=%s, bus_to_bus=%s, bus_to_metro=%s)",
        len(validated),
        len(candidates.get("bus_direct") or []),
        len(candidates.get("bus_to_bus") or []),
        len(candidates.get("bus_to_metro") or []),
    )

    if args.save_plans:
        assert plans_path is not None
        _write_plans(plans_path, validated)
        logger.info("Wrote %s commute plans to %s", len(validated), plans_path)

    if not args.score:
        return

    tz = ZoneInfo(settings.app.timezone)
    if args.score_start and args.score_end:
        start_utc = parse_iso_datetime(args.score_start, default_tz=tz)
        end_utc = parse_iso_datetime(args.score_end, default_tz=tz)
    else:
        end_utc = datetime.now(timezone.utc)
        start_utc = end_utc - timedelta(minutes=max(1, int(args.score_window_minutes)))

    horizon = int(args.horizon_seconds) if args.horizon_seconds and args.horizon_seconds > 0 else None
    report = recommend_commute_plans(
        settings=settings,
        store=store,
        start_utc=start_utc,
        end_utc=end_utc,
        city=city,
        top_n=int(args.top_n),
        horizon_seconds=horizon,
        plans_override=validated,
    )

    plans = report.get("plans") or []
    logger.info("Scored candidates: returned=%s", len(plans))
    for i, r in enumerate(plans[: int(args.top_n)], start=1):
        plan = r.get("plan") or {}
        logger.info("%02d) score=%.1f plan=%s", i, float(r.get("score") or 0.0), plan.get("name") or plan.get("id"))


if __name__ == "__main__":
    main()
