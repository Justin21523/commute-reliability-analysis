from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from commute_reliability.config import Settings, get_tdx_credentials

logger = logging.getLogger(__name__)


@dataclass
class _AccessToken:
    token: str
    expires_at: datetime


class TdxBusClient:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._client_id, self._client_secret = get_tdx_credentials(settings)
        self._http = httpx.Client(timeout=settings.tdx.request_timeout_seconds)
        self._token: _AccessToken | None = None

    def close(self) -> None:
        self._http.close()

    def _get_access_token(self) -> str:
        if self._token:
            refresh_at = self._token.expires_at - timedelta(seconds=60)
            if datetime.now(timezone.utc) < refresh_at:
                return self._token.token

        resp = self._http.post(
            self._settings.tdx.auth_url,
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        resp.raise_for_status()
        payload = resp.json()

        token = payload["access_token"]
        expires_in = int(payload.get("expires_in", 3600))
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)
        self._token = _AccessToken(token=token, expires_at=expires_at)
        return token

    def _request(self, method: str, path: str, params: dict[str, Any] | None = None) -> Any:
        url = self._settings.tdx.base_url.rstrip("/") + "/" + path.lstrip("/")
        last_error: Exception | None = None

        for attempt in range(self._settings.tdx.max_retries):
            token = self._get_access_token()
            try:
                resp = self._http.request(
                    method,
                    url,
                    params=params,
                    headers={"authorization": f"Bearer {token}"},
                )
                if resp.status_code == 401:
                    self._token = None
                    resp = self._http.request(
                        method,
                        url,
                        params=params,
                        headers={"authorization": f"Bearer {self._get_access_token()}"},
                    )
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as e:
                last_error = e
                if attempt >= self._settings.tdx.max_retries - 1:
                    break
                backoff = self._settings.tdx.retry_backoff_seconds * (2**attempt)
                logger.warning("TDX request failed; retrying in %.1fs (%s)", backoff, type(e).__name__)
                time.sleep(backoff)

        assert last_error is not None
        raise last_error

    def request_json(self, method: str, path: str, params: dict[str, Any] | None = None) -> Any:
        return self._request(method, path, params)

    def list_routes(self, city: str | None = None) -> list[dict[str, Any]]:
        city = city or self._settings.tdx.default_city
        data = self._request(
            "GET",
            f"/api/basic/v2/Bus/Route/City/{city}",
            params={"$format": "JSON", "$top": str(self._settings.tdx.odata_top)},
        )
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected routes response type: {type(data).__name__}")
        return data

    def stop_of_route(self, route_uid: str, city: str | None = None) -> list[dict[str, Any]]:
        city = city or self._settings.tdx.default_city
        data = self._request(
            "GET",
            f"/api/basic/v2/Bus/StopOfRoute/City/{city}",
            params={
                "$format": "JSON",
                "$filter": f"RouteUID eq '{route_uid}'",
                "$top": str(self._settings.tdx.odata_top),
            },
        )
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected stop-of-route response type: {type(data).__name__}")
        return data

    def estimated_time_of_arrival(self, route_uid: str, city: str | None = None) -> list[dict[str, Any]]:
        city = city or self._settings.tdx.default_city
        data = self._request(
            "GET",
            f"/api/basic/v2/Bus/EstimatedTimeOfArrival/City/{city}",
            params={
                "$format": "JSON",
                "$filter": f"RouteUID eq '{route_uid}'",
                "$top": str(self._settings.tdx.odata_top),
            },
        )
        if not isinstance(data, list):
            raise RuntimeError(f"Unexpected ETA response type: {type(data).__name__}")
        return data
