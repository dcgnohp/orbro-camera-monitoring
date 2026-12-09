"""Verify remaining Day 5 acceptance items: real substream (main + sub) and active stream hot reload."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import httpx


async def verify(out_path: Path) -> dict:
    report: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "scenario": "day5-remaining-acceptance",
        "checks": {},
    }
    cam_id: int | None = None

    async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as client:
        try:
            # 1. Register camera with BOTH real main and real pre-encoded sub RTSP streams
            r = await client.post("/api/v1/cameras", json={
                "name": "Day5 Substream HotReload",
                "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main",
                "sub_rtsp_url": "rtsp://127.0.0.1:8654/sim-1-sub",
                "target_width": 1280,
                "target_height": 720,
                "target_fps": 25,
                "enabled": True,
                "no_frame_timeout_sec": 5.0,
            })
            assert r.status_code == 201, r.text
            cam = r.json()
            cam_id = cam["id"]
            assert cam["sub"] is not None, "Expected sub playback URLs"

            # Wait for CONNECTED
            deadline = time.monotonic() + 25.0
            rt = {}
            while time.monotonic() < deadline:
                rt = (await client.get(f"/api/v1/cameras/{cam_id}/status")).json()
                if rt["status"] == "CONNECTED" and (rt.get("received_fps") or 0) > 0:
                    break
                await asyncio.sleep(0.5)
            assert rt.get("status") == "CONNECTED", f"Camera did not connect: {rt}"

            # Verify MediaMTX has BOTH cam-{id}-main AND cam-{id}-sub ready and serving HLS + WHEP
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as mtx:
                main_path = (await mtx.get(f"http://127.0.0.1:9997/v3/paths/get/cam-{cam_id}-main")).json()
                sub_path = (await mtx.get(f"http://127.0.0.1:9997/v3/paths/get/cam-{cam_id}-sub")).json()
                main_hls = await mtx.get(cam["main"]["hls"])
                sub_hls = await mtx.get(cam["sub"]["hls"])
                sub_whep = await mtx.options(cam["sub"]["webrtc"])

                assert main_path.get("ready") is True, f"main path not ready: {main_path}"
                assert sub_path.get("ready") is True, f"sub path not ready: {sub_path}"
                assert main_hls.status_code == 200 and "#EXTM3U" in main_hls.text
                assert sub_hls.status_code == 200 and "#EXTM3U" in sub_hls.text
                assert sub_whep.status_code in (200, 204)

                report["checks"]["real_substream"] = {
                    "camera_id": cam_id,
                    "main_ready": main_path["ready"],
                    "sub_ready": sub_path["ready"],
                    "main_bytes_received": main_path.get("bytesReceived"),
                    "sub_bytes_received": sub_path.get("bytesReceived"),
                    "main_hls_status": main_hls.status_code,
                    "sub_hls_status": sub_hls.status_code,
                    "sub_whep_options": sub_whep.status_code,
                }

                # 2. Hot reload active stream: switch main from sim-1-main -> sim-2-main and target_fps 25 -> 15
                t_patch = time.monotonic()
                patch_res = await client.patch(f"/api/v1/cameras/{cam_id}", json={
                    "rtsp_url": "rtsp://127.0.0.1:8654/sim-2-main",
                    "sub_rtsp_url": "rtsp://127.0.0.1:8654/sim-2-sub",
                    "target_fps": 15,
                })
                assert patch_res.status_code == 200, patch_res.text
                updated = patch_res.json()
                assert updated["target_fps"] == 15

                # Wait for re-synced path to stay/return CONNECTED with new source
                deadline = time.monotonic() + 20.0
                rt_after = {}
                cfg_main = {}
                while time.monotonic() < deadline:
                    cfg_main = (await mtx.get(f"http://127.0.0.1:9997/v3/config/paths/get/cam-{cam_id}-main")).json()
                    rt_after = (await client.get(f"/api/v1/cameras/{cam_id}/status")).json()
                    if "sim-2-main" in cfg_main.get("source", "") and rt_after.get("status") == "CONNECTED":
                        break
                    await asyncio.sleep(0.5)

                assert "sim-2-main" in cfg_main.get("source", ""), f"MediaMTX source not updated: {cfg_main}"
                assert rt_after.get("status") == "CONNECTED", f"Camera not CONNECTED after hot reload: {rt_after}"
                report["checks"]["active_stream_hot_reload"] = {
                    "reload_elapsed_sec": round(time.monotonic() - t_patch, 2),
                    "new_mediamtx_source": cfg_main.get("source"),
                    "target_fps_after": updated["target_fps"],
                    "status_after": rt_after["status"],
                    "received_fps_after": rt_after.get("received_fps"),
                    "frame_age_ms_after": rt_after.get("frame_age_ms"),
                }

            report["status"] = "passed"
        finally:
            if cam_id is not None:
                await client.delete(f"/api/v1/cameras/{cam_id}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="tests/logs/day5-remaining-acceptance.json")
    args = parser.parse_args()
    res = asyncio.run(verify(Path(args.out)))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
