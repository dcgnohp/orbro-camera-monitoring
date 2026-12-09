import asyncio

import pytest

from app.infrastructure.redis_store import RuntimeStore
async def test_runtime_store_memory_runtime_system_and_pubsub():
    runtime = RuntimeStore()
    await runtime.connect()
    await runtime.put_runtime(7, {"camera_id": 7, "status": "CONNECTED"})
    assert await runtime.get_runtime(7) == {"camera_id": 7, "status": "CONNECTED"}
    assert (await runtime.list_runtimes())[0]["camera_id"] == 7
    await runtime.put_system({"cpu_percent": 3})
    assert await runtime.get_system() == {"cpu_percent": 3}

    iterator = runtime.subscribe("test")
    pending = asyncio.create_task(anext(iterator))
    await asyncio.sleep(0)
    await runtime.publish("test", {"type": "event"})
    assert await asyncio.wait_for(pending, 1) == {"type": "event"}
    await iterator.aclose()
    await runtime.delete_runtime(7)
    assert await runtime.get_runtime(7) is None
    await runtime.close()


async def test_runtime_store_switches_to_memory_after_redis_command_error():
    class BrokenRedis:
        closed = False

        async def hset(self, *_args, **_kwargs):
            raise ConnectionError("redis stopped")

        async def set(self, *_args, **_kwargs):
            raise ConnectionError("redis stopped")

        async def aclose(self):
            self.closed = True

    runtime = RuntimeStore()
    broken = BrokenRedis()
    runtime._redis = broken
    runtime.backend_name = "redis"
    await runtime.put_runtime(3, {"camera_id": 3, "status": "CONNECTED"})
    assert broken.closed
    assert runtime.backend_name == "memory"
    assert await runtime.get_runtime(3) == {"camera_id": 3, "status": "CONNECTED"}
    assert (await runtime.get_runtimes_map())[3]["status"] == "CONNECTED"
    await runtime.close()


async def test_runtime_store_recovers_from_memory_fallback(monkeypatch):
    class HealthyRedis:
        def __init__(self):
            self.data = {}
            self.closed = False

        async def ping(self):
            return True

        async def hset(self, _key, field=None, value=None, mapping=None):
            if mapping:
                self.data.update(mapping)
            elif field is not None:
                self.data[field] = value

        async def hget(self, _key, field):
            return self.data.get(field)

        async def aclose(self):
            self.closed = True

    healthy = HealthyRedis()
    from app.infrastructure import redis_store as module

    monkeypatch.setattr(module.Redis, "from_url", classmethod(lambda cls, *_a, **_kw: healthy))
    runtime = RuntimeStore(reconnect_interval_sec=0.02)
    runtime._redis_url = "redis://localhost:6379/0"
    runtime.backend_name = "memory"
    await runtime.put_runtime(9, {"camera_id": 9, "status": "CONNECTED"})
    runtime._ensure_reconnect_loop()
    await asyncio.sleep(0.08)
    assert runtime.backend_name == "redis"
    assert await runtime.get_runtime(9) == {"camera_id": 9, "status": "CONNECTED"}
    await runtime.close()
