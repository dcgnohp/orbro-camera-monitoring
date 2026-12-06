import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


class MediaMTXError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class MediaMTXClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = settings.mediamtx_api_url.rstrip("/")
        self.timeout = settings.mediamtx_api_timeout_sec

    async def add_path(self, name: str, source_url: str) -> None:
        payload = {
            "source": source_url,
            "sourceOnDemand": False,
            "rtspTransport": "tcp",
        }
        try:
            response = await self._request("POST", f"/v3/config/paths/add/{name}", payload)
        except MediaMTXError as exc:
            if exc.status_code == 400:
                await self._request("PATCH", f"/v3/config/paths/patch/{name}", payload)
                return
            raise
        if response is None:
            return

    async def delete_path(self, name: str) -> None:
        try:
            await self._request("DELETE", f"/v3/config/paths/delete/{name}", None)
        except MediaMTXError as exc:
            if exc.status_code == 404 or "not found" in str(exc).lower():
                return
            raise

    async def get_path(self, name: str) -> dict | None:
        try:
            response = await self._request("GET", f"/v3/paths/get/{name}", None)
        except MediaMTXError as exc:
            if exc.status_code == 404:
                return None
            raise
        if response is None:
            return None
        return response.json()

    async def _request(self, method: str, path: str, payload: dict | None) -> httpx.Response | None:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.request(method, f"{self.base_url}{path}", json=payload)
        except httpx.HTTPError as exc:
            raise MediaMTXError(f"MediaMTX API unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise MediaMTXError(
                f"MediaMTX {method} {path} failed ({response.status_code}): {response.text}",
                status_code=response.status_code,
            )
        logger.info("MediaMTX %s %s -> %s", method, path, response.status_code)
        return response


mtx = MediaMTXClient()
