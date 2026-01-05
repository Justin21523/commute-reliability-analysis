from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from commute_reliability.api.deps import AppDeps, get_deps
from commute_reliability.config import Settings
from commute_reliability.logging_setup import configure_logging

router = APIRouter(prefix="/settings", tags=["settings"])

logger = logging.getLogger(__name__)


def _deep_merge(base: Any, patch: Any) -> Any:
    if isinstance(base, dict) and isinstance(patch, dict):
        out = dict(base)
        for k, v in patch.items():
            if k in out:
                out[k] = _deep_merge(out[k], v)
            else:
                out[k] = v
        return out
    return patch


class ApplySettingsRequest(BaseModel):
    patch: dict[str, Any] = Field(default_factory=dict, description="Partial Settings patch to apply.")
    persist_path: str | None = Field(
        default=None,
        description="Optional: write the full merged config to this YAML path for reuse on restart.",
    )


@router.get("")
def get_settings(request: Request):
    deps = get_deps(request)
    return deps.settings.model_dump()


@router.post("/apply")
def apply_settings(request: Request, body: ApplySettingsRequest):
    deps = get_deps(request)
    current = deps.settings.model_dump()
    merged = _deep_merge(current, body.patch or {})

    try:
        new_settings = Settings.model_validate(merged)
    except Exception as e:  # noqa: BLE001 - return validation errors as 400
        raise HTTPException(status_code=400, detail=f"Invalid settings patch: {e}") from e

    if body.persist_path:
        path = Path(body.persist_path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as f:
                yaml.safe_dump(merged, f, allow_unicode=True, sort_keys=False)
        except OSError as e:
            raise HTTPException(status_code=500, detail=str(e)) from e

    # Swap deps atomically so future requests see the updated settings.
    request.app.state.deps = AppDeps(settings=new_settings, store=deps.store)  # type: ignore[attr-defined]

    # Reset HTTP clients to ensure they pick up updated settings.
    bus_client = getattr(request.app.state, "tdx_client", None)
    if bus_client is not None:
        try:
            bus_client.close()
        except Exception:  # pragma: no cover
            logger.exception("Failed to close TDX client")
        request.app.state.tdx_client = None

    metro_client = getattr(request.app.state, "tdx_metro_client", None)
    if metro_client is not None:
        try:
            metro_client.close()
        except Exception:  # pragma: no cover
            logger.exception("Failed to close TDX metro client")
        request.app.state.tdx_metro_client = None

    configure_logging(new_settings)

    return {
        "applied": True,
        "persist_path": str(Path(body.persist_path)) if body.persist_path else None,
        "note": (
            f"To reuse on restart, set COMMUTE_REL_CONFIG={body.persist_path}"
            if body.persist_path
            else None
        ),
    }

