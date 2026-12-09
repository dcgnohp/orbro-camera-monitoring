"""Day 5 Round 1 automated verification: 7-service stack, Vite proxy, WS telemetry, WHEP/HLS, CRUD hot-reload."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import time

import httpx
import websockets


async def verify(keep_demo: bool, out_path: Path) -> dict:
    ps_out = subprocess.check_output(
        ["docker", "compose", "ps", "--format", "json"],
        text=True,
    )
    services = [json.loads(line) for line in ps_out.strip().splitlines() if line.strip()]
    running = sorted(s["Service"] for s in services if s.get("State") == "running")
    expected_services = {"postgres", "redis", "mediamtx-src", "mediamtx", "simulator", "backend", "frontend"}

    created_ids: list[int] = []
    report: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "round": "day5-round1",
        "running_services": running,
        "checks": {},
    }

    missing_services = sorted(expected_services - set(running))
    if missing_services:
        raise RuntimeError(f"Compose services are not running: {missing_services}")

    async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as client:
        # 1. Frontend HTML + API proxy
        home = await client.get("/")
        assert home.status_code == 200 and "ORBRO Camera Monitoring" in home.text, "Frontend index failed"
        metrics_res = await client.get("/api/v1/metrics/system")
        assert metrics_res.status_code == 200
        report["checks"]["frontend_index"] = "ok"
        report["checks"]["system_metrics_proxy"] = metrics_res.json()

        # 2. Seed 4 cameras via Vite /api proxy
        for i in range(1, 5):
            r = await client.post("/api/v1/cameras", json={
                "name": f"Day5 Demo {i:02d}",
                "rtsp_url": f"rtsp://127.0.0.1:8654/sim-{i}-main",
                "target_width": 1280,
                "target_height": 720,
                "target_fps": 25,
                "enabled": True,
                "no_frame_timeout_sec": 5.0,
            })
            assert r.status_code == 201, r.text
            created_ids.append(r.json()["id"])

        # 3. Wait for all 4 cameras to reach CONNECTED with received_fps > 0
        deadline = time.monotonic() + 30.0
        connected_cams = []
        while time.monotonic() < deadline:
            cams = (await client.get("/api/v1/cameras")).json()
            demo_cams = [c for c in cams if c["id"] in created_ids]
            if len(demo_cams) == 4 and all(
                c["runtime"]["status"] == "CONNECTED" and (c["runtime"].get("received_fps") or 0) > 0
                for c in demo_cams
            ):
                connected_cams = demo_cams
                break
            await asyncio.sleep(1.0)
        assert len(connected_cams) == 4, "Not all 4 cameras reached CONNECTED"
        report["checks"]["four_cameras_connected"] = [
            {
                "id": c["id"],
                "name": c["name"],
                "status": c["runtime"]["status"],
                "received_fps": c["runtime"]["received_fps"],
                "uptime_seconds": c["runtime"]["uptime_seconds"],
                "webrtc": c["main"]["webrtc"],
                "hls": c["main"]["hls"],
            }
            for c in connected_cams
        ]

        # 4. Verify WebSocket /ws/telemetry through Vite proxy
        async with websockets.connect("ws://127.0.0.1:5173/ws/telemetry") as ws:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
            assert msg["type"] == "telemetry_snapshot"
            assert "cpu_percent" in msg["system"]
            assert len(msg["cameras"]) >= 4
            report["checks"]["ws_telemetry_proxy"] = {
                "type": msg["type"],
                "cameras_in_snapshot": len(msg["cameras"]),
                "cpu_percent": msg["system"]["cpu_percent"],
                "gpus_count": len(msg["system"].get("gpus", [])),
            }

        # 5. Verify LL-HLS & WebRTC WHEP endpoints on MediaMTX
        async with httpx.AsyncClient(timeout=10.0) as media_client:
            hls_res = await media_client.get(connected_cams[0]["main"]["hls"], follow_redirects=True)
            assert hls_res.status_code == 200 and "#EXTM3U" in hls_res.text
            decode = subprocess.run(
                [
                    "docker", "compose", "exec", "-T", "simulator", "ffmpeg",
                    "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-i", f"http://mediamtx:8888/cam-{created_ids[0]}-main/index.m3u8",
                    "-t", "2", "-f", "null", "-", "-progress", "pipe:1", "-nostats",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            decoded_frames = [int(n) for n in re.findall(r"(?m)^frame=(\d+)$", decode.stdout)]
            assert decoded_frames and decoded_frames[-1] > 0, "HLS URL returned no decodable video frames"
            whep_opt = await media_client.options(connected_cams[0]["main"]["webrtc"])
            assert whep_opt.status_code in (200, 204)
            report["checks"]["mediamtx_playback_endpoints"] = {
                "hls_status": hls_res.status_code,
                "hls_decoded_frames_2s": decoded_frames[-1],
                "whep_options_status": whep_opt.status_code,
            }

        # 6. Verify PATCH hot-reload + POST reconnect
        patch_res = await client.patch(
            f"/api/v1/cameras/{created_ids[0]}",
            json={"target_fps": 15, "rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["target_fps"] == 15
        rec_res = await client.post(f"/api/v1/cameras/{created_ids[0]}/reconnect")
        assert rec_res.status_code == 202
        report["checks"]["dynamic_patch_and_reconnect"] = "ok"

        if not keep_demo:
            for cid in created_ids:
                await client.delete(f"/api/v1/cameras/{cid}")
            report["checks"]["cleanup"] = f"deleted {len(created_ids)} cameras"
        else:
            report["checks"]["cleanup"] = f"kept {len(created_ids)} demo cameras for Round 2 UI check"

    report["status"] = "passed"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-demo", action="store_true")
    parser.add_argument("--out", default="tests/logs/day5-round1-results.json")
    args = parser.parse_args()
    result = asyncio.run(verify(args.keep_demo, Path(args.out)))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
