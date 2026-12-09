from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.infrastructure.mediamtx_client import MediaMTXError
from app.services import camera_service


@pytest.mark.asyncio
async def test_health_and_camera_crud(client, monkeypatch):
    settings = Settings(mediamtx_sync_enabled=False)
    monkeypatch.setattr(camera_service, "get_settings", lambda: settings)

    assert (await client.get("/healthz")).json() == {"status": "ok"}
    created = await client.post(
        "/api/v1/cameras",
        json={"name": "Office", "rtsp_url": "rtsp://camera.local/live"},
    )
    assert created.status_code == 201
    camera = created.json()
    camera_id = camera["id"]
    assert camera["main"]["rtsp"].endswith(f"/cam-{camera_id}-main")
    assert camera["runtime"]["status"] == "DISCONNECTED"

    assert (await client.get("/api/v1/cameras")).json()[0]["id"] == camera_id
    assert (await client.get(f"/api/v1/cameras/{camera_id}")).json()["name"] == "Office"
    updated = await client.patch(f"/api/v1/cameras/{camera_id}", json={"name": "Office 2", "target_fps": 15})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Office 2"
    assert updated.json()["target_fps"] == 15
    assert (await client.delete(f"/api/v1/cameras/{camera_id}")).status_code == 204
    assert (await client.get(f"/api/v1/cameras/{camera_id}")).status_code == 404


@pytest.mark.asyncio
async def test_camera_rename_does_not_restart_monitor_or_resync(client, monkeypatch):
    import app.services.stream_manager as stream_manager_module

    settings = Settings(mediamtx_sync_enabled=True)
    monkeypatch.setattr(camera_service, "get_settings", lambda: settings)
    add_path = AsyncMock()
    monkeypatch.setattr(camera_service.mtx, "add_path", add_path)
    upsert = AsyncMock()
    monkeypatch.setattr(stream_manager_module.stream_manager, "upsert", upsert)

    created = await client.post(
        "/api/v1/cameras",
        json={"name": "Gate A", "rtsp_url": "rtsp://camera.local/live"},
    )
    camera_id = created.json()["id"]
    assert add_path.await_count == 1
    assert upsert.await_count == 1

    # Metadata-only update should not touch MediaMTX or restart HealthMonitor.
    renamed = await client.patch(f"/api/v1/cameras/{camera_id}", json={"name": "Gate B", "target_fps": 15})
    assert renamed.status_code == 200
    assert add_path.await_count == 1
    assert upsert.await_count == 1


@pytest.mark.asyncio
async def test_camera_crud_syncs_main_and_sub_paths(client, monkeypatch):
    settings = Settings(
        mediamtx_sync_enabled=True,
        rtsp_rewrite_from="127.0.0.1:8654",
        rtsp_rewrite_to="mediamtx-src:8554",
    )
    monkeypatch.setattr(camera_service, "get_settings", lambda: settings)
    add_path = AsyncMock()
    delete_path = AsyncMock()
    monkeypatch.setattr(camera_service.mtx, "add_path", add_path)
    monkeypatch.setattr(camera_service.mtx, "delete_path", delete_path)

    created = await client.post(
        "/api/v1/cameras",
        json={
            "name": "Simulator",
            "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main",
            "sub_rtsp_url": "rtsp://127.0.0.1:8654/sim-1-sub",
        },
    )
    assert created.status_code == 201
    camera_id = created.json()["id"]
    assert add_path.await_args_list[0].args == (f"cam-{camera_id}-main", "rtsp://mediamtx-src:8554/sim-1-main")
    assert add_path.await_args_list[1].args == (f"cam-{camera_id}-sub", "rtsp://mediamtx-src:8554/sim-1-sub")

    await client.patch(
        f"/api/v1/cameras/{camera_id}",
        json={"rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main"},
    )
    assert add_path.await_args_list[-2].args == (f"cam-{camera_id}-main", "rtsp://mediamtx-src:8554/sim-2-main")
    await client.patch(f"/api/v1/cameras/{camera_id}", json={"sub_rtsp_url": None})
    delete_path.assert_awaited_with(f"cam-{camera_id}-sub")
    await client.patch(f"/api/v1/cameras/{camera_id}", json={"enabled": False})
    assert delete_path.await_args_list[-1].args == (f"cam-{camera_id}-main",)
    assert (await client.delete(f"/api/v1/cameras/{camera_id}")).status_code == 204
    assert delete_path.await_args_list[-1].args == (f"cam-{camera_id}-main",)


@pytest.mark.asyncio
async def test_invalid_payload_is_rejected_and_mediamtx_failure_rolls_back(client, monkeypatch):
    settings = Settings(mediamtx_sync_enabled=True)
    monkeypatch.setattr(camera_service, "get_settings", lambda: settings)
    monkeypatch.setattr(camera_service.mtx, "add_path", AsyncMock(side_effect=MediaMTXError("offline")))

    invalid = await client.post("/api/v1/cameras", json={"name": "Bad", "rtsp_url": "http://camera/live"})
    assert invalid.status_code == 422
    failed = await client.post("/api/v1/cameras", json={"name": "Offline", "rtsp_url": "rtsp://camera/live"})
    assert failed.status_code == 502
    assert (await client.get("/api/v1/cameras")).json() == []


@pytest.mark.asyncio
async def test_unknown_camera_returns_404(client, monkeypatch):
    monkeypatch.setattr(camera_service, "get_settings", lambda: Settings(mediamtx_sync_enabled=False))
    assert (await client.patch("/api/v1/cameras/999", json={"name": "missing"})).status_code == 404
    assert (await client.delete("/api/v1/cameras/999")).status_code == 404
