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
