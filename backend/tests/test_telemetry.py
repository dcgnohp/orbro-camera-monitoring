import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.schemas.camera import CameraRuntime
from app.services.metrics_collector import MetricsCollector
from app.services.telemetry_service import TelemetryService
async def test_telemetry_service_start_stop(monkeypatch):
    from app.services import telemetry_service as module

    monkeypatch.setattr(module, "get_settings", lambda: Settings(telemetry_enabled=True, telemetry_interval_sec=0.1))
    service = TelemetryService()
    monkeypatch.setattr(service.collector, "collect", AsyncMock(return_value=await MetricsCollector().collect()))
    await service.start()
    assert service._task is not None
    await asyncio.sleep(0.05)
    await service.stop()
    assert service._task is None


def test_runtime_frame_age_field_defaults_to_unknown():
    runtime = CameraRuntime(camera_id=1, status="CONNECTED", last_frame_at=datetime.now(timezone.utc))
    assert runtime.frame_age_ms is None


async def test_runtime_status_events_and_metrics_api(client, monkeypatch):
    from app.services import camera_service
    import app.services.stream_manager as stream_manager_module

    monkeypatch.setattr(camera_service, "get_settings", lambda: Settings(mediamtx_sync_enabled=False))
    reconnect = AsyncMock(return_value=True)
    monkeypatch.setattr(stream_manager_module.stream_manager, "reconnect", reconnect)
    response = await client.post(
        "/api/v1/cameras",
        json={"name": "Telemetry API", "rtsp_url": "rtsp://camera.local/live"},
    )
    camera_id = response.json()["id"]
    status_response = await client.get(f"/api/v1/cameras/{camera_id}/status")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "DISCONNECTED"
    assert status_response.json()["frame_age_ms"] is None
    assert (await client.get("/api/v1/cameras/999/status")).status_code == 404
    assert (await client.post(f"/api/v1/cameras/{camera_id}/reconnect")).status_code == 202
    assert (await client.post("/api/v1/cameras/999/reconnect")).status_code == 404
    reconnect.assert_awaited_once()
    events = await client.get("/api/v1/events", params={"camera_id": camera_id, "limit": 1, "offset": 0})
    assert events.status_code == 200 and events.json() == {"total": 0, "items": []}
    metrics = await client.get("/api/v1/metrics/system")
    assert metrics.status_code == 200
    assert metrics.json()["cpu_count"] > 0
