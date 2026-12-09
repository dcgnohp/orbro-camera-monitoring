import asyncio
from unittest.mock import AsyncMock

import pytest

from app.services import metrics_collector
from app.services.metrics_collector import MetricsCollector
async def test_metrics_cpu_ram_and_gpu_fallback(monkeypatch):
    monkeypatch.setattr(metrics_collector.psutil, "cpu_percent", lambda interval=None: 12.5)
    monkeypatch.setattr(metrics_collector.psutil, "cpu_count", lambda: 8)
    monkeypatch.setattr(metrics_collector.psutil, "virtual_memory", lambda: type(
        "Memory", (), {"percent": 25.0, "used": 1024 * 1024, "total": 4 * 1024 * 1024}
    )())
    collector = MetricsCollector()
    monkeypatch.setattr(collector, "_gpu_metrics", AsyncMock(return_value=[]))
    result = await collector.collect()
    assert result.cpu_percent == 12.5
    assert result.cpu_count == 8
    assert result.memory_used_mb == 1
    assert result.gpus == []


async def test_metrics_collection_does_not_block_event_loop(monkeypatch):
    import time

    monkeypatch.setattr(metrics_collector.psutil, "cpu_percent", lambda interval=None: (time.sleep(0.1), 5.0)[1])
    monkeypatch.setattr(metrics_collector.psutil, "virtual_memory", lambda: type(
        "Memory", (), {"percent": 20.0, "used": 1, "total": 5}
    )())
    collector = MetricsCollector()
    monkeypatch.setattr(collector, "_gpu_metrics", AsyncMock(return_value=[]))
    loop_callback_ran = asyncio.Event()
    asyncio.get_running_loop().call_later(0.02, loop_callback_ran.set)
    await collector.collect()
    assert loop_callback_ran.is_set()


async def test_nvidia_smi_missing_returns_no_gpu(monkeypatch):
    calls = 0

    async def missing(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise FileNotFoundError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing)
    collector = MetricsCollector()
    assert await collector._gpu_metrics() == []
    assert await collector._gpu_metrics() == []
    assert calls == 1


async def test_nvidia_smi_parses_gpu_metrics(monkeypatch):
    class Process:
        returncode = 0

        async def communicate(self):
            return b"NVIDIA Test, 35, 512, 4096\n", b""

    async def spawn(*_args, **_kwargs):
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    metrics = await MetricsCollector()._gpu_metrics()
    assert metrics == [{
        "name": "NVIDIA Test",
        "utilization_percent": 35.0,
        "memory_used_mb": 512.0,
        "memory_total_mb": 4096.0,
    }]


async def test_nvidia_smi_timeout_kills_process(monkeypatch):
    class Process:
        returncode = None
        killed = False

        async def communicate(self):
            raise TimeoutError

        def kill(self):
            self.killed = True

        async def wait(self):
            return None

    process = Process()

    async def spawn(*_args, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    assert await MetricsCollector()._gpu_metrics() == []
    assert process.killed
