from __future__ import annotations

"""
Settings router (Control Center).

Why this exists:
- A beginner-friendly dashboard often needs to tune config values quickly.
- Restarting a backend on every tweak is slow and error-prone during exploration.
- This router provides a *validated* way to patch Settings at runtime, while still
  keeping "source of truth" in YAML when the user chooses to persist.

Important pitfalls to understand (even for beginners):
- Runtime settings do not survive process restart unless you persist them to a file.
- Changing settings may require rebuilding HTTP clients (e.g., timeouts, base URLs),
  otherwise the app might keep using stale configuration.
"""

# Import the logging module so we can emit operational logs for debugging in production-like runs.
import logging
# Import Path to safely create directories and write YAML when the user chooses to persist settings.
from pathlib import Path
# Import Any because settings patches are JSON/YAML-like dictionaries with mixed value types.
from typing import Any

# Import YAML support to persist merged settings to disk in a human-editable format.
import yaml
# Import FastAPI primitives for defining endpoints and returning structured HTTP errors.
from fastapi import APIRouter, HTTPException, Request
# Import Pydantic models to validate request bodies and to validate the merged Settings.
from pydantic import BaseModel, Field

# Import dependency container to replace runtime settings without restarting the process.
from commute_reliability.api.deps import AppDeps, get_deps
# Import the strongly-typed Settings model so patches are validated (not "best-effort").
from commute_reliability.config import Settings
# Import logging configuration helper so log level/format can update when settings change.
from commute_reliability.logging_setup import configure_logging

# Create a router with a stable prefix so the dashboard can call it without guessing URLs.
router = APIRouter(prefix="/settings", tags=["settings"])

# Create a module-level logger (standard practice) so we can log exceptions with context.
logger = logging.getLogger(__name__)


def _deep_merge(base: Any, patch: Any) -> Any:
    # If both values are dict-like, we recursively merge keys so the user can patch just a subset.
    if isinstance(base, dict) and isinstance(patch, dict):
        # Copy the base dict so we never mutate the existing Settings dump (avoid spooky side effects).
        out = dict(base)
        # Apply every key in the patch onto the copied base dict.
        for k, v in patch.items():
            # If the key already exists, we merge nested dictionaries recursively.
            if k in out:
                out[k] = _deep_merge(out[k], v)
            # If the key does not exist, we simply add it (Pydantic will validate later).
            else:
                out[k] = v
        # Return the fully merged dictionary that we will validate into a Settings object.
        return out
    # If patch is not a dict (or base is not a dict), patch replaces base (standard patch semantics).
    return patch


class ApplySettingsRequest(BaseModel):
    # The patch is a partial JSON object; we deep-merge it into the current Settings dump.
    patch: dict[str, Any] = Field(
        default_factory=dict,
        description="Partial Settings patch to apply (deep-merged into current settings).",
    )
    # Persist path is optional because runtime tuning is useful even if you do not want to save yet.
    persist_path: str | None = Field(
        default=None,
        description="Optional: write the full merged config to this YAML path for reuse on restart.",
    )


@router.get("")
def get_settings(request: Request):
    # Read the current dependency container from the app state (our single source of truth at runtime).
    deps = get_deps(request)
    # Return a JSON-serializable dict so the dashboard can populate its settings panel.
    return deps.settings.model_dump()


@router.post("/apply")
def apply_settings(request: Request, body: ApplySettingsRequest):
    # Load current settings (typed) from the app dependency container.
    deps = get_deps(request)
    # Convert Settings -> dict so we can apply a deep patch in plain Python.
    current = deps.settings.model_dump()
    # Apply the patch; this creates a merged dict with the user's changes applied.
    merged = _deep_merge(current, body.patch or {})

    try:
        # Validate the merged dict into a Settings model (this catches typos and invalid types early).
        new_settings = Settings.model_validate(merged)
    except Exception as e:  # noqa: BLE001 - return validation errors as HTTP 400 for the dashboard
        # Surface a friendly validation message so users can fix the patch quickly.
        raise HTTPException(status_code=400, detail=f"Invalid settings patch: {e}") from e

    # If the user provided a persist path, write the merged config to YAML for reuse after restart.
    if body.persist_path:
        # Turn the string into a Path object so we can create directories safely.
        path = Path(body.persist_path)
        try:
            # Ensure parent folders exist; otherwise the write will fail.
            path.parent.mkdir(parents=True, exist_ok=True)
            # Write YAML using UTF-8 so Chinese route/stop names remain readable.
            with path.open("w", encoding="utf-8") as f:
                # Keep keys in a stable order and allow Unicode for a nicer diff/reading experience.
                yaml.safe_dump(merged, f, allow_unicode=True, sort_keys=False)
        except OSError as e:
            # Return server error because this is an I/O failure, not a user validation problem.
            raise HTTPException(status_code=500, detail=str(e)) from e

    # Swap deps atomically so future requests see the updated settings without restarting the app.
    request.app.state.deps = AppDeps(settings=new_settings, store=deps.store)  # type: ignore[attr-defined]

    # Reset HTTP clients so they pick up updated settings (timeouts, base URL, credentials behavior, etc.).
    bus_client = getattr(request.app.state, "tdx_client", None)
    # We only close/reset if the app had already created the client.
    if bus_client is not None:
        try:
            # Closing releases underlying HTTP connections (avoids leaks and stale config usage).
            bus_client.close()
        except Exception:  # pragma: no cover
            # If close fails, we still proceed; the next request will recreate a fresh client.
            logger.exception("Failed to close TDX client")
        # Force recreation on next use by clearing the cached client reference.
        request.app.state.tdx_client = None

    # Do the same client reset for the metro client (separate base URL + auth scope).
    metro_client = getattr(request.app.state, "tdx_metro_client", None)
    if metro_client is not None:
        try:
            # Closing is important to avoid holding open sockets when settings change frequently.
            metro_client.close()
        except Exception:  # pragma: no cover
            # Log and continue; this is best-effort cleanup.
            logger.exception("Failed to close TDX metro client")
        # Clearing the reference ensures a clean client is built on next request.
        request.app.state.tdx_metro_client = None

    # Reconfigure logging so log level/format/file path changes take effect immediately.
    configure_logging(new_settings)

    # Return a small response for UI confirmation and a "how to persist across restarts" hint.
    return {
        "applied": True,
        "persist_path": str(Path(body.persist_path)) if body.persist_path else None,
        "note": (
            f"To reuse on restart, set COMMUTE_REL_CONFIG={body.persist_path}"
            if body.persist_path
            else None
        ),
    }
