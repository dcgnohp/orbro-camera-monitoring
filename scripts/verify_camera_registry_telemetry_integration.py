"""Day 5 Round 2 regression: UI proxy, camera CRUD/status, events, and telemetry."""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import uuid

import httpx
import websockets


async def verify(out_path: Path) -> dict:
    prefix = f"Day5-R2-{uuid.uuid4().hex[:8]}"
    camera_id: int | None = None
    report: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "round": "day5-round2-regression",
        "checks": {},
    }
    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as client:
            home = await client.get("/")
            assert home.status_code == 200 and "ORBRO Camera Monitoring" in home.text
            report["checks"]["frontend_entry"] = {"status": home.status_code}

            metrics = await client.get("/api/v1/metrics/system")
            metrics.raise_for_status()
            metrics_data = metrics.json()
            assert "cpu_percent" in metrics_data and "memory_percent" in metrics_data
            report["checks"]["metrics_proxy"] = {
                "status": metrics.status_code,
                "gpu_count": len(metrics_data.get("gpus", [])),
            }

            create = await client.post("/api/v1/cameras", json={
                "name": prefix,
                "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main",
                "target_fps": 25,
                "enabled": False,
                "no_frame_timeout_sec": 5,
            })
            assert create.status_code == 201, create.text
            camera_id = create.json()["id"]

            patch = await client.patch(f"/api/v1/cameras/{camera_id}", json={"name": f"{prefix}-updated", "enabled": True})
            assert patch.status_code == 200 and patch.json()["name"] == f"{prefix}-updated"

            deadline = time.monotonic() + 30
            status_data: dict = {}
            while time.monotonic() < deadline:
                status_res = await client.get(f"/api/v1/cameras/{camera_id}/status")
                assert status_res.status_code == 200
                status_data = status_res.json()
                if status_data["status"] == "CONNECTED" and (status_data.get("received_fps") or 0) > 0:
                    break
                await asyncio.sleep(1)
            assert status_data.get("status") == "CONNECTED", f"Camera did not connect: {status_data}"
            report["checks"]["camera_crud_and_status"] = {
                "created_id": camera_id,
                "updated_name": patch.json()["name"],
                "runtime_status": status_data["status"],
                "received_fps": status_data.get("received_fps"),
            }

            events = await client.get("/api/v1/events", params={"camera_id": camera_id, "limit": 10})
            assert events.status_code == 200 and "items" in events.json()
            report["checks"]["events_api_proxy"] = {"status": events.status_code, "total": events.json()["total"]}

        async with websockets.connect("ws://127.0.0.1:5173/ws/telemetry") as ws:
            message = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            assert message.get("type") == "telemetry_snapshot"
            assert "system" in message and "cameras" in message
            report["checks"]["telemetry_websocket_proxy"] = {
                "type": message["type"],
                "camera_count": len(message["cameras"]),
            }

        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        if camera_id is not None:
            async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as cleanup:
                deleted = await cleanup.delete(f"/api/v1/cameras/{camera_id}")
                report["checks"]["cleanup"] = {"camera_id": camera_id, "status": deleted.status_code}
                if deleted.status_code != 204:
                    report["status"] = "failed"
                    report["cleanup_error"] = deleted.text
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="tests/logs/day5-round2-results.json")
    args = parser.parse_args()
    result = asyncio.run(verify(Path(args.out)))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
