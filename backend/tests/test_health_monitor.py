import asyncio

import pytest

from app.config import Settings
from app.services.health_monitor import CameraProbeConfig, HealthMonitor


@pytest.mark.asyncio
async def test_health_monitor_resets_consecutive_failures_and_self_heals():
    events: list[tuple[str, str | None]] = []

    def on_runtime(runtime: dict, event_type: str | None, _message: str | None) -> None:
        if event_type:
            events.append((runtime["status"], event_type))

    settings = Settings(
        mediamtx_sync_enabled=False,
        reconnect_base_sec=0.01,
        reconnect_max_backoff_sec=0.02,
        reconnect_max_consecutive=2,
    )
    monitor = HealthMonitor(
        CameraProbeConfig(camera_id=1, rtsp_url="rtsp://local/test", no_frame_timeout_sec=1.0),
        settings,
        on_runtime,
    )

    attempts = 0

    async def fake_probe() -> None:
        nonlocal attempts
        attempts += 1
        # Fail twice to hit DISCONNECTED, then succeed (self-heal), then stop.
        if attempts <= 2:
            raise ConnectionError(f"drop-{attempts}")
        monitor._consecutive_failures = 0
        monitor._runtime["consecutive_retries"] = 0
        await monitor._set_status("CONNECTED", "CONNECTED", "Recovered")
        monitor.stop()

    monitor._probe = fake_probe  # type: ignore[method-assign]
    await asyncio.wait_for(monitor.run(), timeout=2.0)

    assert attempts == 3
    assert ("RECONNECTING", "RECONNECTING") in events
    assert ("DISCONNECTED", "DISCONNECTED") in events
    assert events[-1] == ("CONNECTED", "CONNECTED")
    assert monitor._runtime["consecutive_retries"] == 0
