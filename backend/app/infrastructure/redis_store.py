import json
import logging
import asyncio
from collections import defaultdict
from typing import AsyncIterator

from redis.asyncio import Redis

from app.config import get_settings

logger = logging.getLogger(__name__)

RUNTIME_PREFIX = "camera:runtime:"
SYSTEM_KEY = "system:metrics"
TELEMETRY_CHANNEL = "telemetry"


class RuntimeStore:
    def __init__(self) -> None:
        self.backend_name = "disconnected"
        self._memory: dict[str, str] = {}
        self._redis: Redis | None = None
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._fallback_lock = asyncio.Lock()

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
        self.backend_name = "disconnected"

    async def get_runtime(self, camera_id: int) -> dict | None:
        raw = await self._get(f"{RUNTIME_PREFIX}{camera_id}")
        return json.loads(raw) if raw else None

    async def put_runtime(self, camera_id: int, payload: dict) -> None:
        await self._set(f"{RUNTIME_PREFIX}{camera_id}", json.dumps(payload))

    async def delete_runtime(self, camera_id: int) -> None:
        await self._delete(f"{RUNTIME_PREFIX}{camera_id}")

    async def list_runtimes(self) -> list[dict]:
        if self._redis is not None:
            try:
                items: list[dict] = []
                async for key in self._redis.scan_iter(match=f"{RUNTIME_PREFIX}*"):
                    raw = await self._redis.get(key)
                    if raw:
                        items.append(json.loads(raw))
                return items
            except Exception:
                await self._fallback_to_memory()
        return [json.loads(value) for key, value in self._memory.items() if key.startswith(RUNTIME_PREFIX)]

    async def put_system(self, payload: dict) -> None:
        await self._set(SYSTEM_KEY, json.dumps(payload))

    async def get_system(self) -> dict | None:
        raw = await self._get(SYSTEM_KEY)
        return json.loads(raw) if raw else None

    async def publish(self, channel: str, payload: dict) -> None:
        message = json.dumps(payload)
        if self._redis is not None:
            try:
                await self._redis.publish(channel, message)
                return
            except Exception:
                await self._fallback_to_memory()
        for queue in tuple(self._subscribers[channel]):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(message)

    async def subscribe(self, channel: str) -> AsyncIterator[dict]:
        if self._redis is not None:
            pubsub = self._redis.pubsub()
            try:
                await pubsub.subscribe(channel)
                async for item in pubsub.listen():
                    if item.get("type") == "message":
                        yield json.loads(item["data"])
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("runtime store: Redis Pub/Sub failed, switching subscriber to memory", exc_info=True)
                await self._fallback_to_memory()
            finally:
                try:
                    await pubsub.aclose()
                except Exception:
                    logger.debug("Redis Pub/Sub close failed after disconnect", exc_info=True)
            if self._redis is not None:
                return
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers[channel].add(queue)
        try:
            while True:
                yield json.loads(await queue.get())
        finally:
            self._subscribers[channel].discard(queue)

    async def _get(self, key: str) -> str | None:
        if self._redis is not None:
            try:
                value = await self._redis.get(key)
                return value.decode() if isinstance(value, bytes) else value
            except Exception:
                await self._fallback_to_memory()
        return self._memory.get(key)

    async def _set(self, key: str, value: str) -> None:
        if self._redis is not None:
            try:
                await self._redis.set(key, value)
                return
            except Exception:
                await self._fallback_to_memory()
        self._memory[key] = value

    async def _delete(self, key: str) -> None:
        if self._redis is not None:
            try:
                await self._redis.delete(key)
                return
            except Exception:
                await self._fallback_to_memory()
        self._memory.pop(key, None)

    async def _fallback_to_memory(self) -> None:
        async with self._fallback_lock:
            if self._redis is None:
                return
            client, self._redis = self._redis, None
            self.backend_name = "memory"
            try:
                await client.aclose()
            except Exception:
                pass
            logger.warning("runtime store: Redis failed, switched to in-memory fallback")


store = RuntimeStore()
