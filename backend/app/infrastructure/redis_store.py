import json
import logging

from redis.asyncio import Redis

from app.config import get_settings

logger = logging.getLogger(__name__)

RUNTIME_PREFIX = "camera:runtime:"
SYSTEM_KEY = "system:metrics"


class RuntimeStore:
    def __init__(self) -> None:
        self.backend_name = "disconnected"
        self._memory: dict[str, str] = {}
        self._redis: Redis | None = None

    async def connect(self) -> None:
        settings = get_settings()
        if not settings.redis_url:
            self.backend_name = "memory"
            logger.info("runtime store: in-memory (REDIS_URL is empty)")
            return
        client = Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        try:
            await client.ping()
        except Exception:
            await client.aclose()
            self.backend_name = "memory"
            logger.warning("runtime store: Redis unavailable, using in-memory fallback")
            return
        self._redis = client
        self.backend_name = "redis"
        logger.info("runtime store: Redis")

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    async def get_runtime(self, camera_id: int) -> dict | None:
        raw = await self._get(f"{RUNTIME_PREFIX}{camera_id}")
        return json.loads(raw) if raw else None

    async def put_runtime(self, camera_id: int, payload: dict) -> None:
        await self._set(f"{RUNTIME_PREFIX}{camera_id}", json.dumps(payload))

    async def delete_runtime(self, camera_id: int) -> None:
        await self._delete(f"{RUNTIME_PREFIX}{camera_id}")

    async def list_runtimes(self) -> list[dict]:
        if self._redis is not None:
            items: list[dict] = []
            async for key in self._redis.scan_iter(match=f"{RUNTIME_PREFIX}*"):
                raw = await self._redis.get(key)
                if raw:
                    items.append(json.loads(raw))
            return items
        return [json.loads(value) for key, value in self._memory.items() if key.startswith(RUNTIME_PREFIX)]

    async def put_system(self, payload: dict) -> None:
        await self._set(SYSTEM_KEY, json.dumps(payload))

    async def _get(self, key: str) -> str | None:
        if self._redis is not None:
            value = await self._redis.get(key)
            return value.decode() if isinstance(value, bytes) else value
        return self._memory.get(key)

    async def _set(self, key: str, value: str) -> None:
        if self._redis is not None:
            await self._redis.set(key, value)
            return
        self._memory[key] = value

    async def _delete(self, key: str) -> None:
        if self._redis is not None:
            await self._redis.delete(key)
            return
        self._memory.pop(key, None)


store = RuntimeStore()
