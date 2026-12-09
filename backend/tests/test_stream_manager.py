import asyncio
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.services.stream_manager import ManagedCamera, StreamManager
async def test_stream_manager_replaces_worker_and_cleans_up(monkeypatch):
    active: set[int] = set()
    fail_ids: set[int] = set()

    class FakeMonitor:
        async def run(self, _previous=None):
            camera_id = self.camera_id
            if camera_id in fail_ids:
                raise RuntimeError("simulated monitor failure")
            active.add(camera_id)
            try:
                await asyncio.Event().wait()
            finally:
                active.discard(camera_id)

        def __init__(self, config, *_args, **_kwargs):
            self.camera_id = config.camera_id

    from app.services import stream_manager as module

    monkeypatch.setattr(module, "HealthMonitor", FakeMonitor)
    monkeypatch.setattr(module.store, "get_runtime", AsyncMock(return_value=None))
    monkeypatch.setattr(module.store, "put_runtime", AsyncMock())
    monkeypatch.setattr(module.store, "delete_runtime", AsyncMock())
    manager = StreamManager(Settings(mediamtx_sync_enabled=False))
    camera = ManagedCamera(1, "test", "rtsp://local/test", None, True, 2)
    second = ManagedCamera(2, "test-2", "rtsp://local/test-2", None, True, 2)
    disabled = ManagedCamera(3, "disabled", "rtsp://local/test-3", None, False, 2)
    manager._running = True
    await manager.upsert(camera)
    await manager.upsert(second)
    await manager.upsert(disabled)
    await asyncio.sleep(0)
    assert manager.task_count == 2
    await manager.upsert(camera)
    await asyncio.sleep(0)
    assert manager.task_count == 2
    assert await manager.reconnect(camera)
    await asyncio.sleep(0)
    assert manager.task_count == 2
    fail_ids.add(1)
    assert await manager.reconnect(camera)
    await asyncio.sleep(0.01)
    assert manager.task_count == 1
    assert active == {2}
    await manager.remove(1)
    assert 1 not in manager._camera_locks
    assert manager.task_count == 1
    assert active == {2}
    await manager.stop()
    assert not active
    assert not manager._camera_locks
