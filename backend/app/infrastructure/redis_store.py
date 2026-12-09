import asyncio
from collections import defaultdict
import json
import logging
from typing import AsyncIterator

from redis.asyncio import Redis

from app.config import get_settings

logger = logging.getLogger(__name__)

RUNTIME_HASH_KEY = "camera:runtimes"
SYSTEM_KEY = "system:metrics"
TELEMETRY_CHANNEL = "telemetry"


class RuntimeStore:
    def __init__(self, reconnect_interval_sec: float = 15.0) -> None:
        self.backend_name = "disconnected"
        self._redis_url: str = ""
        self._reconnect_interval_sec = reconnect_interval_sec
        self._memory_runtimes: dict[str, str] = {}
        self._memory_system: str | None = None
        self._redis: Redis | None = None
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._relay_tasks: dict[str, asyncio.Task[None]] = {}
        self._reconnect_task: asyncio.Task[None] | None = None
        self._fallback_lock = asyncio.Lock()
        self._closed = False

    async def connect(self) -> None:
        self._closed = False
        settings = get_settings()
        self._redis_url = settings.redis_url
        if not self._redis_url:
            self.backend_name = "memory"
            logger.info("runtime store: in-memory (REDIS_URL is empty)")
            return
        if not await self._try_connect_redis():
            self.backend_name = "memory"
            logger.warning("runtime store: Redis unavailable, using in-memory fallback")
            self._ensure_reconnect_loop()

    async def close(self) -> None:
        self._closed = True
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()
            await asyncio.gather(self._reconnect_task, return_exceptions=True)
            self._reconnect_task = None
        relays = list(self._relay_tasks.values())
        self._relay_tasks.clear()
        for task in relays:
            task.cancel()
        if relays:
            await asyncio.gather(*relays, return_exceptions=True)
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        self.backend_name = "disconnected"

    async def get_runtime(self, camera_id: int) -> dict | None:
        field = str(camera_id)
        if self._redis is not None:
            try:
                value = await self._redis.hget(RUNTIME_HASH_KEY, field)
                if value is None:
                    return None
                raw = value.decode() if isinstance(value, bytes) else value
                return json.loads(raw)
            except Exception:
                await self._fallback_to_memory()
        raw = self._memory_runtimes.get(field)
        return json.loads(raw) if raw else None

    async def put_runtime(self, camera_id: int, payload: dict) -> None:
        field = str(camera_id)
        encoded = json.dumps(payload)
        self._memory_runtimes[field] = encoded
        if self._redis is not None:
            try:
                await self._redis.hset(RUNTIME_HASH_KEY, field, encoded)
                return
            except Exception:
                await self._fallback_to_memory()

    async def delete_runtime(self, camera_id: int) -> None:
        field = str(camera_id)
        self._memory_runtimes.pop(field, None)
        if self._redis is not None:
            try:
                await self._redis.hdel(RUNTIME_HASH_KEY, field)
                return
            except Exception:
                await self._fallback_to_memory()

    async def list_runtimes(self) -> list[dict]:
        return list((await self.get_runtimes_map()).values())

    async def get_runtimes_map(self) -> dict[int, dict]:
        if self._redis is not None:
            try:
                raw_map = await self._redis.hgetall(RUNTIME_HASH_KEY)
                result: dict[int, dict] = {}
                for raw_key, raw_val in raw_map.items():
                    key_str = raw_key.decode() if isinstance(raw_key, bytes) else str(raw_key)
                    val_str = raw_val.decode() if isinstance(raw_val, bytes) else raw_val
                    try:
                        result[int(key_str)] = json.loads(val_str)
                    except (ValueError, json.JSONDecodeError):
                        continue
                return result
            except Exception:
                await self._fallback_to_memory()
        result = {}
        for key_str, val_str in self._memory_runtimes.items():
            try:
                result[int(key_str)] = json.loads(val_str)
            except (ValueError, json.JSONDecodeError):
                continue
        return result

    async def put_system(self, payload: dict) -> None:
        encoded = json.dumps(payload)
        self._memory_system = encoded
        if self._redis is not None:
            try:
                await self._redis.set(SYSTEM_KEY, encoded)
                return
            except Exception:
                await self._fallback_to_memory()

    async def get_system(self) -> dict | None:
        if self._redis is not None:
            try:
                value = await self._redis.get(SYSTEM_KEY)
                if value is None:
                    return None
                raw = value.decode() if isinstance(value, bytes) else value
                return json.loads(raw)
            except Exception:
                await self._fallback_to_memory()
        return json.loads(self._memory_system) if self._memory_system else None

    async def publish(self, channel: str, payload: dict) -> None:
        message = json.dumps(payload)
        if self._redis is not None:
            try:
                await self._redis.publish(channel, message)
                return
            except Exception:
                await self._fallback_to_memory()
        self._fanout_local(channel, message)

    async def subscribe(self, channel: str) -> AsyncIterator[dict]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers[channel].add(queue)
        self._ensure_relay(channel)
        try:
            while True:
                yield json.loads(await queue.get())
        finally:
            self._subscribers[channel].discard(queue)
            if not self._subscribers[channel]:
                task = self._relay_tasks.pop(channel, None)
                if task is not None:
                    task.cancel()

    def _fanout_local(self, channel: str, message: str) -> None:
        for queue in tuple(self._subscribers[channel]):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(message)

    def _ensure_relay(self, channel: str) -> None:
        if self._redis is None or not self._subscribers[channel]:
            return
        existing = self._relay_tasks.get(channel)
        if existing is not None and not existing.done():
            return
        self._relay_tasks[channel] = asyncio.create_task(
            self._redis_relay(channel),
            name=f"redis-relay-{channel}",
        )

    async def _redis_relay(self, channel: str) -> None:
        client = self._redis
        if client is None:
            return
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(channel)
            async for item in pubsub.listen():
                if item.get("type") == "message":
                    data = item["data"]
                    message = data.decode() if isinstance(data, bytes) else str(data)
                    self._fanout_local(channel, message)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("runtime store: Redis Pub/Sub relay failed for %s, falling back to memory", channel)
            await self._fallback_to_memory()
        finally:
            try:
                await pubsub.aclose()
            except Exception:
                logger.debug("Redis Pub/Sub close failed after disconnect", exc_info=True)

    async def _try_connect_redis(self) -> bool:
        if not self._redis_url:
            return False
        client = Redis.from_url(
            self._redis_url,
            socket_connect_timeout=1,
            socket_timeout=1,
        )
        try:
            await client.ping()
        except Exception:
            await client.aclose()
            return False
        self._redis = client
        self.backend_name = "redis"
        logger.info("runtime store: Redis connected")
        # Sync cached in-memory runtimes back to Redis after recovery.
        if self._memory_runtimes:
            try:
                await client.hset(RUNTIME_HASH_KEY, mapping=self._memory_runtimes)
            except Exception:
                logger.debug("Could not backfill runtimes to Redis on reconnect", exc_info=True)
        for channel in list(self._subscribers.keys()):
            if self._subscribers[channel]:
                self._ensure_relay(channel)
        return True

    def _ensure_reconnect_loop(self) -> None:
        if self._closed or not self._redis_url:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = asyncio.create_task(
            self._reconnect_loop(),
            name="redis-reconnect",
        )

    async def _reconnect_loop(self) -> None:
        while not self._closed and self._redis is None and self._redis_url:
            await asyncio.sleep(self._reconnect_interval_sec)
            if self._closed or self._redis is not None:
                return
            if await self._try_connect_redis():
                logger.info("runtime store: Redis recovered from in-memory fallback")
                return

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
            self._ensure_reconnect_loop()


store = RuntimeStore()
