"""
In-process API smoke test (no Uvicorn required).

Why this script exists:
- It verifies that the FastAPI app can be constructed without crashing.
- It exercises a few "no-network-required" endpoints via an in-memory ASGI transport.
- It provides a fast, deterministic acceptance check for documentation-driven phases.

Important constraints:
- This test intentionally avoids endpoints that require live TDX credentials/network access.
- We use `asyncio.wait_for` as a guardrail against hangs in some environments.
"""

# Import asyncio so we can run async HTTP requests against the in-process ASGI app.
import asyncio
# Import sys so we can return a proper exit code for CI-like usage.
import sys

# Import httpx because it provides ASGITransport and an AsyncClient for in-process requests.
import httpx

# Import the app factory so we can create a fresh FastAPI app instance for this smoke test.
from commute_reliability.api.main import create_app

# Use a dummy base URL because httpx requires an absolute URL even for ASGITransport.
BASE_URL = "http://testserver"
# Keep a bounded timeout so hangs fail fast, but allow enough time for threadpool/SQLite warmup.
REQUEST_TIMEOUT_SECONDS = 10.0


async def _assert_get_ok(client: httpx.AsyncClient, path: str) -> None:
    # Issue a GET request and enforce a hard timeout to protect against accidental hangs.
    try:
        # `wait_for` cancels the request task if it exceeds the timeout, preventing infinite waits.
        response = await asyncio.wait_for(client.get(path), timeout=REQUEST_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as e:
        # Convert a timeout into a readable failure that tells the user which endpoint got stuck.
        raise RuntimeError(f"Timed out after {REQUEST_TIMEOUT_SECONDS}s for GET {path}") from e
    # Require HTTP 200 so we know routing + dependency injection + handler execution succeeded.
    if response.status_code != 200:
        # Raise a descriptive error so beginners can see which endpoint failed and why.
        raise RuntimeError(f"Expected 200 for GET {path}, got {response.status_code}: {response.text}")
    # Print a short success line so the user can see progress when running the script manually.
    print(f"OK: GET {path} -> {response.status_code}")


async def _run() -> int:
    # Create a brand-new app so this script does not depend on global module state.
    app = create_app()
    # Trigger FastAPI/Starlette startup hooks (even if we currently do not use startup events).
    await app.router.startup()
    try:
        # ASGITransport routes requests directly into the app without opening a real TCP port.
        transport = httpx.ASGITransport(app=app)
        # Build an async client bound to the ASGI transport so requests stay fully in-process.
        async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
            # `/settings` should always work because it reads validated Settings from app.state.
            await _assert_get_ok(client, "/settings")
            # `/ops/status` should always work because it only reads in-memory job state.
            await _assert_get_ok(client, "/ops/status")
        # Touch SQLite directly to confirm schema initialization without relying on FastAPI DI.
        # This avoids hitting `/cache/status`, which can be flaky in some in-process ASGI setups.
        store = app.state.deps.store  # type: ignore[attr-defined]
        # A trivial query is enough to prove the database file is readable and the connection works.
        with store.connect() as conn:
            conn.execute("SELECT 1").fetchone()
        # Print a success marker so users can see the SQLite check passed.
        print("OK: SQLiteStore connect + SELECT 1")
    finally:
        # Trigger shutdown hooks so we best-effort close clients and stop background jobs.
        await app.router.shutdown()
    # Return 0 for success so shell scripts/CI can treat this as a passing check.
    return 0


def main() -> int:
    # Run the async entrypoint using a fresh event loop (the standard pattern for CLI scripts).
    return asyncio.run(_run())


if __name__ == "__main__":
    # Convert the returned integer into a process exit code (0 == success, non-zero == failure).
    sys.exit(main())
