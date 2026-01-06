"""
Offline smoke test for BusRepository cache behavior.

Why this script exists:
- It verifies the ingestion-layer "cache-first" contract without requiring network access.
- It documents (by example) how BusRepository behaves when the TDX client is unavailable.
- It provides a quick acceptance check for beginners after refactors or config changes.

Important constraints:
- This script writes a temporary SQLite file under `data/`, which is gitignored by default.
- It does NOT call TDX; it uses `client=None` to simulate offline mode.
"""

# Import os so we can remove the temporary SQLite file after the smoke test finishes.
import os
# Import sys so we can return a non-zero exit code when the smoke test fails.
import sys
# Import Path to build file paths in a cross-platform way.
from pathlib import Path

# Import Settings loader so TTL/default city come from config (no hard-coded constants).
from commute_reliability.config import load_settings
# Import the repository we want to validate (cache + refresh + offline fallback rules).
from commute_reliability.ingestion.bus_repository import BusRepository
# Import SQLiteStore to create an isolated cache database for the test.
from commute_reliability.storage.sqlite import SQLiteStore

# Store the smoke DB under `data/` so we stay inside the workspace write sandbox.
SMOKE_DB_PATH = Path("data/tmp/smoke_bus_repository.sqlite3")


def _ensure_clean_db_path(path: Path) -> None:
    # Ensure parent folders exist so SQLiteStore can create the file without errors.
    path.parent.mkdir(parents=True, exist_ok=True)
    # Remove any previous file so this test is deterministic and does not depend on old state.
    if path.exists():
        path.unlink()


def _seed_reference_data(store: SQLiteStore, *, city: str, route_uid: str) -> None:
    # Insert one dummy route using the same shape as TDX "Route" objects.
    store.upsert_routes(
        city,
        [
            {
                "RouteUID": route_uid,
                "RouteID": "SMOKE",
                "RouteName": {"Zh_tw": "Smoke Route", "En": "Smoke Route"},
            }
        ],
    )
    # Insert one direction worth of stops using the shape accepted by `replace_route_stops`.
    store.replace_route_stops(
        city,
        route_uid,
        0,
        [
            {
                "StopSequence": 1,
                "Stop": {
                    "StopUID": "SMOKE_STOP_1",
                    "StopID": "SMOKE_STOP_1",
                    "StopName": {"Zh_tw": "Smoke Stop 1", "En": "Smoke Stop 1"},
                    "StopPosition": {"PositionLat": 25.0, "PositionLon": 121.0},
                },
            }
        ],
    )


def main() -> int:
    # Load Settings so the repository uses configured defaults (TTL/default city).
    settings = load_settings()
    # Use the configured default city so the test matches typical runtime behavior.
    city = settings.tdx.default_city
    # Pick a stable RouteUID value so logs/debugging are easy to follow.
    route_uid = "SMOKE_ROUTE_UID"

    # Create a fresh temporary SQLite file for this smoke run.
    _ensure_clean_db_path(SMOKE_DB_PATH)
    # Initialize SQLiteStore, which also creates schema tables on first use.
    store = SQLiteStore(SMOKE_DB_PATH)
    try:
        # Seed minimal reference data so cache-only mode has something to return.
        _seed_reference_data(store, city=city, route_uid=route_uid)

        # Construct the repository in offline mode (no TDX client).
        repo = BusRepository(settings=settings, store=store, client=None)

        # Verify list_routes returns cached data when refresh is False.
        routes = repo.list_routes(city=city, refresh=False)
        if not routes:
            raise RuntimeError("Expected cached routes, got empty list.")
        print("OK: BusRepository.list_routes returned cached routes")

        # Verify list_route_stops returns cached data when refresh is False.
        stops = repo.list_route_stops(route_uid=route_uid, city=city, refresh=False)
        if not stops:
            raise RuntimeError("Expected cached route stops, got empty list.")
        print("OK: BusRepository.list_route_stops returned cached stops")

        # Verify refresh=True fails in offline mode (cannot fetch from TDX).
        try:
            repo.list_routes(city=city, refresh=True)
        except RuntimeError:
            print("OK: BusRepository.list_routes(refresh=True) fails in offline mode")
        else:
            raise RuntimeError("Expected RuntimeError for list_routes(refresh=True) in offline mode.")

        # Verify refresh=True fails for stops as well.
        try:
            repo.list_route_stops(route_uid=route_uid, city=city, refresh=True)
        except RuntimeError:
            print("OK: BusRepository.list_route_stops(refresh=True) fails in offline mode")
        else:
            raise RuntimeError("Expected RuntimeError for list_route_stops(refresh=True) in offline mode.")

        # Return success so this script can be used as a lightweight acceptance check.
        return 0
    finally:
        # Best-effort cleanup: remove the temporary DB to avoid cluttering `data/`.
        try:
            os.remove(SMOKE_DB_PATH)
        except OSError:
            # If deletion fails, we do not fail the smoke test because `data/` is gitignored anyway.
            pass


if __name__ == "__main__":
    # Convert the integer return code into a process exit code (0 == success).
    sys.exit(main())
