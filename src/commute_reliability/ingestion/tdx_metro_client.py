from __future__ import annotations

from typing import Any

from commute_reliability.config import Settings
from commute_reliability.ingestion.tdx_bus_client import TdxBusClient


class TdxMetroClient:
    """
    Thin wrapper around the same TDX auth + HTTP stack used for bus.

    PTX/TDX metro resources are operator-based (e.g., TRTC for Taipei Metro).
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._core = TdxBusClient(settings)

    def close(self) -> None:
        self._core.close()

    def list_stations(self, *, operator: str | None = None) -> list[dict[str, Any]]:
        operator = operator or self._settings.tdx.default_metro_operator
        data = self._core.request_json(
            "GET",
            f"/api/basic/v2/Rail/Metro/Station/Operator/{operator}",
            params={"$format": "JSON", "$top": str(self._settings.tdx.odata_top)},
        )
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected metro stations response type: {type(data).__name__}")
        return data
