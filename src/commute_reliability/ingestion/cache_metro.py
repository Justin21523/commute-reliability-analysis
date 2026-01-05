from __future__ import annotations

import argparse
import logging

from dotenv import load_dotenv

from commute_reliability.config import load_settings
from commute_reliability.ingestion.metro_repository import MetroRepository
from commute_reliability.ingestion.tdx_metro_client import TdxMetroClient
from commute_reliability.logging_setup import configure_logging
from commute_reliability.storage.sqlite import SQLiteStore


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cache metro station metadata into SQLite.")
    p.add_argument("--operator", default=None, help="Metro operator (default from config, e.g., TRTC).")
    p.add_argument("--refresh", action="store_true", help="Force refresh from TDX.")
    return p.parse_args()


def main() -> None:
    load_dotenv()
    args = _parse_args()
    settings = load_settings()
    configure_logging(settings)
    logger = logging.getLogger(__name__)

    store = SQLiteStore(settings.storage.sqlite_path)
    client = TdxMetroClient(settings)
    repo = MetroRepository(settings=settings, store=store, client=client)
    try:
        stations = repo.list_stations(operator=args.operator, refresh=args.refresh)
        logger.info("Cached %s metro stations", len(stations))
    finally:
        client.close()


if __name__ == "__main__":
    main()

