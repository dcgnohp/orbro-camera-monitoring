import asyncio
import hashlib
import json
import os
import subprocess
from pathlib import Path

import av
import httpx
import pytest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_compose_simulator_to_api_and_playback():
    if os.getenv("RUN_LIVE_INTEGRATION") != "1":
        pytest.skip("set RUN_LIVE_INTEGRATION=1 after docker compose up --build")

    repo_root = Path(__file__).resolve().parents[2]
    services = subprocess.run(
        ["docker", "compose", "ps", "--services", "--status", "running"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert {"backend", "mediamtx", "mediamtx-src", "postgres", "redis", "simulator"} <= set(services)
    simulator_logs = subprocess.run(
        ["docker", "compose", "logs", "--no-color", "simulator"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    backend_logs = subprocess.run(
        ["docker", "compose", "logs", "--no-color", "backend"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for number, video in enumerate(("sofa.mp4", "slip.mp4", "office.mp4", "lpr.mp4"), start=1):
        assert f"Publishing {video} to rtsp://mediamtx-src:8554/sim-{number}-main" in simulator_logs

    def read_frame(url: str):
        with av.open(url, options={"rtsp_transport": "tcp"}, timeout=20) as stream:
            return next(stream.decode(video=0), None)

    with av.open(str(repo_root / "Video_BE" / "b1_streaming" / "sofa.mp4")) as clip:
        loop_frame_count = clip.streams.video[0].frames

    def verify_one_loop(url: str) -> bool:
        with av.open(url, options={"rtsp_transport": "tcp"}, timeout=25) as stream:
            frames = stream.decode(video=0)
            first = hashlib.sha256(bytes(next(frames).planes[0])).digest()
            for _ in range(loop_frame_count - 1):
                next(frames)
            after_one_clip = hashlib.sha256(bytes(next(frames).planes[0])).digest()
        return first == after_one_clip

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=20, trust_env=False) as client:
        health_response = await client.get("/healthz")
        docs_response = await client.get("/docs")
        assert health_response.json() == {"status": "ok"}
        assert docs_response.status_code == 200

    source_frames = await asyncio.gather(
        *(asyncio.to_thread(read_frame, f"rtsp://127.0.0.1:8654/sim-{number}-main") for number in range(1, 5))
    )
    assert all(frame is not None for frame in source_frames), "one or more of the four simulator streams has no video frame"
    loop_verified = await asyncio.to_thread(verify_one_loop, "rtsp://127.0.0.1:8654/sim-1-main")
    assert loop_verified, (
        "sim-1-main did not return to the same decoded frame after one full sofa.mp4 duration"
    )

    evidence = {
        "captured_at": None,
        "compose_running_services": services,
        "simulator_publish_logs": [
            *dict.fromkeys(
                line.strip()
                for line in simulator_logs.splitlines()
                if "Publishing " in line and "sim-" in line
            )
        ],
        "backend_migration_and_startup_logs": [
            line.strip()
            for line in backend_logs.splitlines()
            if "Running upgrade" in line or "Application startup complete" in line
        ],
        "health": {"request": "GET /healthz", "status_code": health_response.status_code, "response": health_response.json()},
        "openapi_docs": {"request": "GET /docs", "status_code": docs_response.status_code},
        "simulator_rtsp_sources": {
            "urls": [f"rtsp://127.0.0.1:8654/sim-{number}-main" for number in range(1, 5)],
            "each_produced_video_frame": all(frame is not None for frame in source_frames),
            "looped_clip": "sofa.mp4",
            "loop_frame_count": loop_frame_count,
            "same_decoded_frame_after_one_loop": loop_verified,
        },
    }

    async with (
        httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=20, trust_env=False) as client,
        httpx.AsyncClient(base_url="http://127.0.0.1:9997", timeout=10, trust_env=False) as media_api,
    ):
        create_request = {"name": "Live simulator test", "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main"}
        response = await client.post(
            "/api/v1/cameras",
            json=create_request,
        )
        assert response.status_code == 201, response.text
        camera = response.json()
        camera_id = camera["id"]
        path_name = f"cam-{camera_id}-main"
        config_url = f"/v3/config/paths/get/{path_name}"
        try:
            listed = await client.get("/api/v1/cameras")
            assert any(item["id"] == camera_id for item in listed.json())
            get_response = await client.get(f"/api/v1/cameras/{camera_id}")
            assert get_response.json()["id"] == camera_id
            playback_has_frame = await asyncio.to_thread(read_frame, camera["main"]["rtsp"]) is not None
            assert playback_has_frame

            initial_path = await media_api.get(config_url)
            assert initial_path.status_code == 200, initial_path.text
            assert initial_path.json()["source"] == "rtsp://mediamtx-src:8554/sim-1-main"

            update_request = {"name": "Live simulator updated", "rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main"}
            updated = await client.patch(
                f"/api/v1/cameras/{camera_id}",
                json=update_request,
            )
            assert updated.status_code == 200
            assert updated.json()["name"] == "Live simulator updated"
            updated_path = await media_api.get(config_url)
            assert updated_path.status_code == 200, updated_path.text
            assert updated_path.json()["source"] == "rtsp://mediamtx-src:8554/sim-2-main"
            updated_playback_has_frame = await asyncio.to_thread(read_frame, updated.json()["main"]["rtsp"]) is not None
            assert updated_playback_has_frame
        finally:
            deleted = await client.delete(f"/api/v1/cameras/{camera_id}")

        assert deleted.status_code == 204
        path_after_delete = await media_api.get(config_url)
        assert path_after_delete.status_code == 404
        evidence["camera_api"] = {
            "create": {"request": {"method": "POST", "path": "/api/v1/cameras", "json": create_request}, "status_code": response.status_code, "response": camera},
            "list": {"request": "GET /api/v1/cameras", "status_code": listed.status_code, "response": listed.json()},
            "get": {"request": f"GET /api/v1/cameras/{camera_id}", "status_code": get_response.status_code, "response": get_response.json()},
            "playback_frame_received": playback_has_frame,
            "update": {"request": {"method": "PATCH", "path": f"/api/v1/cameras/{camera_id}", "json": update_request}, "status_code": updated.status_code, "response": updated.json()},
            "delete": {"request": f"DELETE /api/v1/cameras/{camera_id}", "status_code": deleted.status_code},
        }
        evidence["mediamtx_path_sync"] = {
            "path": path_name,
            "initial_source": initial_path.json()["source"],
            "source_after_patch": updated_path.json()["source"],
            "updated_playback_frame_received": updated_playback_has_frame,
            "path_status_after_camera_delete": path_after_delete.status_code,
        }

    from datetime import datetime

    evidence["captured_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    evidence_path = repo_root / "backend" / "tests" / "logs" / "camera-api-playback-results.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
