import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

import httpx
import pytest
import websockets


@pytest.mark.integration
async def test_camera_monitoring_survives_reconfiguration_disconnect_and_restart():
    if os.getenv("RUN_LIVE_INTEGRATION") != "1":
        pytest.skip("set RUN_LIVE_INTEGRATION=1 after docker compose up --build")
    root = Path(__file__).resolve().parents[2]

    def compose(action: str, service: str = "simulator") -> None:
        subprocess.run(["docker", "compose", action, service], cwd=root, check=True, capture_output=True)

    def backend_fd_count() -> int:
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "backend", "sh", "-lc", "find /proc/1/fd -maxdepth 1 -type l | wc -l"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )
        return int(result.stdout.strip())

    async def wait_status(client: httpx.AsyncClient, camera_id: int, expected: str, timeout: float):
        deadline = asyncio.get_running_loop().time() + timeout
        latest = None
        while asyncio.get_running_loop().time() < deadline:
            try:
                response = await client.get(f"/api/v1/cameras/{camera_id}/status")
                if response.status_code == 200:
                    latest = response.json()
                    if latest["status"] == expected:
                        return latest
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
        raise AssertionError(f"timed out waiting for {expected}; latest runtime={latest}")

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=10, trust_env=False) as client:
        deadline = asyncio.get_running_loop().time() + 40
        while True:
            try:
                if (await client.get("/healthz")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if asyncio.get_running_loop().time() >= deadline:
                raise AssertionError("backend did not become ready within 40 seconds")
            await asyncio.sleep(1)
        camera_id = None
        second_camera_id = None
        disabled_camera_id = None
        try:
            response = await client.post(
                "/api/v1/cameras",
                json={"name": "simulator-recovery-camera", "rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main", "no_frame_timeout_sec": 2},
            )
            assert response.status_code == 201, response.text
            camera_id = response.json()["id"]
            connected = await wait_status(client, camera_id, "CONNECTED", 30)
            second_response = await client.post(
                "/api/v1/cameras",
                json={"name": "monitor-isolation-camera", "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main", "no_frame_timeout_sec": 2},
            )
            assert second_response.status_code == 201
            second_camera_id = second_response.json()["id"]
            await wait_status(client, second_camera_id, "CONNECTED", 30)
            disabled_response = await client.post(
                "/api/v1/cameras",
                json={"name": "disabled-monitor-camera", "rtsp_url": "rtsp://127.0.0.1:8654/sim-3-main", "enabled": False},
            )
            assert disabled_response.status_code == 201
            disabled_camera_id = disabled_response.json()["id"]
            disabled_runtime = (await client.get(f"/api/v1/cameras/{disabled_camera_id}/status")).json()
            assert disabled_runtime["status"] == "DISCONNECTED"
            assert disabled_runtime["last_error"] == "Camera is disabled"

            # A failing source must not stop the healthy camera's monitor.
            bad_update = await client.patch(
                f"/api/v1/cameras/{camera_id}",
                json={"rtsp_url": "rtsp://127.0.0.1:8654/no-such-stream"},
            )
            assert bad_update.status_code == 200
            await wait_status(client, camera_id, "RECONNECTING", 25)
            assert (await wait_status(client, second_camera_id, "CONNECTED", 5))["last_frame_at"]

            # Delete while its worker retries, then re-register and hot-update its source.
            assert (await client.delete(f"/api/v1/cameras/{camera_id}")).status_code == 204
            assert (await client.get(f"/api/v1/cameras/{camera_id}/status")).status_code == 404
            response = await client.post(
                "/api/v1/cameras",
                json={"name": "simulator-recovery-camera", "rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main", "no_frame_timeout_sec": 2},
            )
            assert response.status_code == 201
            camera_id = response.json()["id"]
            await wait_status(client, camera_id, "CONNECTED", 30)
            updated = await client.patch(
                f"/api/v1/cameras/{camera_id}",
                json={"rtsp_url": "rtsp://127.0.0.1:8654/sim-4-main"},
            )
            assert updated.status_code == 200
            await wait_status(client, camera_id, "CONNECTED", 30)
            async with httpx.AsyncClient(base_url="http://127.0.0.1:9997", timeout=5, trust_env=False) as media_api:
                path = await media_api.get(f"/v3/config/paths/get/cam-{camera_id}-main")
                assert path.status_code == 200
                assert path.json()["source"] == "rtsp://mediamtx-src:8554/sim-4-main"

            reconnect_response = await client.post(f"/api/v1/cameras/{camera_id}/reconnect")
            assert reconnect_response.status_code == 202
            await wait_status(client, camera_id, "CONNECTED", 30)

            # Repeated reconnects must not accumulate process file descriptors.
            fd_before = await asyncio.to_thread(backend_fd_count)
            for _ in range(4):
                old_connected_at = (await client.get(f"/api/v1/cameras/{camera_id}/status")).json()["last_connected_at"]
                reconnect_response = await client.post(f"/api/v1/cameras/{camera_id}/reconnect")
                assert reconnect_response.status_code == 202
                deadline_reconnected = asyncio.get_running_loop().time() + 20
                while asyncio.get_running_loop().time() < deadline_reconnected:
                    runtime = (await client.get(f"/api/v1/cameras/{camera_id}/status")).json()
                    if runtime["status"] == "CONNECTED" and runtime["last_connected_at"] != old_connected_at:
                        break
                    await asyncio.sleep(0.25)
                assert runtime["status"] == "CONNECTED" and runtime["last_connected_at"] != old_connected_at
            await asyncio.sleep(2)
            fd_after = await asyncio.to_thread(backend_fd_count)
            assert fd_after <= fd_before + 5, {"before": fd_before, "after": fd_after}

            async with websockets.connect("ws://127.0.0.1:8000/ws/telemetry", open_timeout=10) as socket:
                snapshot = json.loads(await asyncio.wait_for(socket.recv(), 10))
                assert snapshot["type"] == "telemetry_snapshot"
                assert {"cpu_percent", "memory_percent", "gpus"} <= set(snapshot["system"])
                camera_snapshot = next(item for item in snapshot["cameras"] if item["camera_id"] == camera_id)
                assert {"status", "received_fps", "frame_age_ms", "reconnect_count", "consecutive_retries"} <= set(camera_snapshot)
                assert camera_snapshot["latency_ms"] is None
                compose("stop")
                disconnected = await wait_status(client, camera_id, "RECONNECTING", 25)
                event_deadline = asyncio.get_running_loop().time() + 10
                events = {"items": [], "total": 0}
                while asyncio.get_running_loop().time() < event_deadline:
                    events = (await client.get("/api/v1/events", params={"camera_id": camera_id})).json()
                    if any(item["event_type"] in {"RECONNECTING", "NO_FRAME_TIMEOUT"} for item in events["items"]):
                        break
                    await asyncio.sleep(0.25)
                assert any(item["event_type"] in {"RECONNECTING", "NO_FRAME_TIMEOUT"} for item in events["items"])
                ordered_times = [item["created_at"] for item in events["items"]]
                assert ordered_times == sorted(ordered_times, reverse=True)
                page = await client.get("/api/v1/events", params={"camera_id": camera_id, "limit": 1, "offset": 0})
                assert page.json()["items"][0]["id"] == events["items"][0]["id"]
                critical = await client.get("/api/v1/events", params={"camera_id": camera_id, "severity": "critical"})
                assert all(item["severity"] == "critical" for item in critical.json()["items"])
                alert = None
                for _ in range(8):
                    message = json.loads(await asyncio.wait_for(socket.recv(), 10))
                    if message.get("type") == "camera_alert" and message.get("camera_id") == camera_id:
                        alert = message
                        break
                assert alert is not None
                compose("start")
                recovered = await wait_status(client, camera_id, "CONNECTED", 35)
                assert recovered["consecutive_retries"] == 0
                await wait_status(client, second_camera_id, "CONNECTED", 35)
                await socket.close()
                metrics = (await client.get("/api/v1/metrics/system")).json()
                assert metrics["cpu_count"] > 0 and metrics["memory_total_mb"] > 0
                expect_gpu = os.getenv("EXPECT_NVIDIA_GPU") == "1"
                if expect_gpu:
                    assert metrics["gpus"] and metrics["gpus"][0]["name"] == "NVIDIA GeForce GTX 1650"
                assert "latency_ms" in disconnected and "frame_age_ms" in recovered

            # Restart the backend with camera records still in PostgreSQL.
            await asyncio.to_thread(compose, "restart", "backend")
            await wait_status(client, camera_id, "CONNECTED", 40)
            await wait_status(client, second_camera_id, "CONNECTED", 40)
            disabled_after_restart = (await client.get(f"/api/v1/cameras/{disabled_camera_id}/status")).json()
            assert disabled_after_restart["status"] == "DISCONNECTED"
            shutdown_logs = subprocess.run(
                ["docker", "compose", "logs", "--no-color", "--since", "2m", "backend"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            assert "Application shutdown complete" in shutdown_logs

            running_services = subprocess.run(
                ["docker", "compose", "ps", "--services", "--status", "running"],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            evidence = {
                "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "compose_running_services": running_services,
                "integration_test": "passed",
                "camera_id": camera_id,
                "camera_status": {
                    "initial": connected["status"],
                    "after_simulator_stop": disconnected["status"],
                    "after_simulator_start": recovered["status"],
                    "received_fps_after_recovery": recovered["received_fps"],
                    "frame_age_ms": recovered["frame_age_ms"],
                    "latency_ms": recovered["latency_ms"],
                    "reconnect_count": recovered["reconnect_count"],
                    "consecutive_retries": recovered["consecutive_retries"],
                    "active_patch_source": path.json()["source"],
                    "startup_recovery_after_backend_restart": "CONNECTED",
                    "disabled_camera_after_restart": disabled_after_restart["status"],
                    "reconnect_fd_count_before": fd_before,
                    "reconnect_fd_count_after": fd_after,
                },
                "event_api": {
                    "total_for_camera": events["total"],
                    "reconnecting_events": sum(item["event_type"] == "RECONNECTING" for item in events["items"]),
                    "no_frame_timeout_events": sum(item["event_type"] == "NO_FRAME_TIMEOUT" for item in events["items"]),
                    "event_types": [item["event_type"] for item in events["items"]],
                },
                "websocket": {"initial_message": snapshot["type"], "camera_alert": alert},
                "system_metrics": metrics,
                "nvidia_gpu_expected": os.getenv("EXPECT_NVIDIA_GPU") == "1",
                "shutdown_log_confirmed": True,
            }
            evidence_path = root / "docs" / "evidence" / "camera-monitoring-live-results.json"
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        finally:
            await asyncio.to_thread(compose, "start")
            for cleanup_camera_id in (camera_id, second_camera_id, disabled_camera_id):
                if cleanup_camera_id is not None:
                    await client.delete(f"/api/v1/cameras/{cleanup_camera_id}")
            leftovers = await client.get("/api/v1/cameras")
            for camera in leftovers.json():
                if camera["name"] == "simulator-recovery-camera":
                    await client.delete(f"/api/v1/cameras/{camera['id']}")
