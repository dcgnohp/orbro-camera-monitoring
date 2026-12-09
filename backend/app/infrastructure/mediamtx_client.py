import asyncio
import logging
import time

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
        self.paths_cache_ttl_sec = settings.mediamtx_paths_cache_ttl_sec
        self._client: httpx.AsyncClient | None = None
        self._paths_cache: dict[str, dict] = {}
        self._paths_cache_at: float = 0.0
        self._paths_lock = asyncio.Lock()

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=self.timeout,
                limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
        self._client = None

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
                self._paths_cache_at = 0.0
                return
            raise
        self._paths_cache_at = 0.0
        if response is None:
            return

    async def delete_path(self, name: str) -> None:
        try:
            await self._request("DELETE", f"/v3/config/paths/delete/{name}", None)
        except MediaMTXError as exc:
            if exc.status_code == 404 or "not found" in str(exc).lower():
                return
            raise
        self._paths_cache_at = 0.0

    async def list_paths_cached(self) -> dict[str, dict]:
        now = time.monotonic()
        if (now - self._paths_cache_at) < self.paths_cache_ttl_sec and self._paths_cache:
            return self._paths_cache
        async with self._paths_lock:
            now = time.monotonic()
            if (now - self._paths_cache_at) < self.paths_cache_ttl_sec and self._paths_cache:
                return self._paths_cache
            response = await self._request("GET", "/v3/paths/list?itemsPerPage=500", None)
            if response is None:
                return {}
            data = response.json()
            items = data.get("items") or []
            self._paths_cache = {item["name"]: item for item in items if isinstance(item, dict) and "name" in item}
            self._paths_cache_at = time.monotonic()
            return self._paths_cache

    async def get_path(self, name: str) -> dict | None:
        try:
            paths = await self.list_paths_cached()
            return paths.get(name)
        except MediaMTXError:
            try:
                response = await self._request("GET", f"/v3/paths/get/{name}", None)
            except MediaMTXError as exc:
                if exc.status_code == 404:
                    return None
                raise
            return response.json() if response is not None else None

    async def _request(self, method: str, path: str, payload: dict | None) -> httpx.Response | None:
        try:
            client = self._get_client()
            response = await client.request(method, path, json=payload)
        except httpx.HTTPError as exc:
            raise MediaMTXError(f"MediaMTX API unreachable: {exc}") from exc
        if response.status_code >= 400:
            raise MediaMTXError(
                f"MediaMTX {method} {path} failed ({response.status_code}): {response.text}",
                status_code=response.status_code,
            )
        logger.debug("MediaMTX %s %s -> %s", method, path, response.status_code)
        return response


mtx = MediaMTXClient()
