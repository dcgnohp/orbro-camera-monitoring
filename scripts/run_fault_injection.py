"""Day 6 Fault Injection & Resilience Suite (FI-01, FI-02, FI-03, FI-04).

Runs against the live Docker Compose stack and writes structured evidence to tests/logs/.
Always restores stopped services (simulator, redis) and removes temporary cameras in finally.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time

import httpx
import websockets


def run_cmd(args: list[str], cwd: Path) -> str:
    res = subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def backend_fd_count(cwd: Path) -> int:
    out = run_cmd(
        ["docker", "compose", "exec", "-T", "backend", "sh", "-lc", "find /proc/1/fd -maxdepth 1 -type l | wc -l"],
        cwd,
    )
    return int(out)


def backend_mem_mb(cwd: Path) -> float:
    out = run_cmd(
        ["docker", "stats", "--no-stream", "--format", "{{.Name}}|{{.MemUsage}}"],
        cwd,
    )
    for line in out.splitlines():
        if "backend" in line:
            usage = line.split("|", 1)[1].split("/")[0].strip()
            if usage.endswith("GiB"):
                return round(float(usage[:-3]) * 1024, 2)
            if usage.endswith("MiB"):
                return round(float(usage[:-3]), 2)
    return -1.0


async def wait_status(client: httpx.AsyncClient, cam_id: int, expected: str, timeout: float = 30.0) -> tuple[dict, float]:
    t0 = time.monotonic()
    deadline = t0 + timeout
    latest = {}
    while time.monotonic() < deadline:
        r = await client.get(f"/api/v1/cameras/{cam_id}/status")
        if r.status_code == 200:
            latest = r.json()
            if latest.get("status") == expected:
                return latest, round(time.monotonic() - t0, 2)
        await asyncio.sleep(0.5)
    raise AssertionError(f"Camera {cam_id} did not reach {expected} within {timeout}s; latest={latest}")


async def run_suite(root: Path, batch_count: int, soak_sec: int, reconnect_loops: int, out_path: Path) -> dict:
    created_ids: list[int] = []
    report: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "suite": "day6-fault-injection",
        "results": {},
    }

    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=15.0) as client:
        try:
            # Seed batch_count cameras for FI-01..FI-04
            for i in range(1, batch_count + 1):
                r = await client.post("/api/v1/cameras", json={
                    "name": f"FI Cam {i:02d}",
                    "rtsp_url": f"rtsp://127.0.0.1:8654/sim-{i}-main",
                    "target_width": 1280,
                    "target_height": 720,
                    "target_fps": 25,
                    "enabled": True,
                    "no_frame_timeout_sec": 5.0,
                })
                r.raise_for_status()
                created_ids.append(r.json()["id"])

            # Wait all CONNECTED
            for cid in created_ids:
                await wait_status(client, cid, "CONNECTED", timeout=30.0)

            # FI-01 + FI-02: Stop simulator -> measure detection latency & batch backoff/jitter
            t_stop = time.monotonic()
            run_cmd(["docker", "compose", "stop", "simulator"], root)

            first_rt, first_detect_sec = await wait_status(client, created_ids[0], "RECONNECTING", timeout=20.0)
            batch_detect_times = {}
            for cid in created_ids:
                rt, _ = await wait_status(client, cid, "RECONNECTING", timeout=20.0)
                batch_detect_times[cid] = {
                    "status": rt["status"],
                    "reconnect_count": rt["reconnect_count"],
                    "consecutive_retries": rt["consecutive_retries"],
                }
            # Wait a few seconds so backoff retries accumulate with jitter
            await asyncio.sleep(6.0)
            events_during_outage = (await client.get("/api/v1/events", params={"limit": 100})).json()
            outage_events = [e for e in events_during_outage["items"] if e["camera_id"] in created_ids]

            # Restart simulator -> measure recovery
            t_start = time.monotonic()
            run_cmd(["docker", "compose", "start", "simulator"], root)
            recovered = {}
            for cid in created_ids:
                rt, _ = await wait_status(client, cid, "CONNECTED", timeout=35.0)
                recovered[cid] = {
                    "status": rt["status"],
                    "reconnect_count": rt["reconnect_count"],
                    "consecutive_retries": rt["consecutive_retries"],
                    "received_fps": rt["received_fps"],
                }
            recovery_sec = round(time.monotonic() - t_start, 2)

            report["results"]["FI-01_single_camera_fault"] = {
                "camera_id": created_ids[0],
                "detection_sec": first_detect_sec,
                "status_during_outage": first_rt["status"],
                "recovered_status": recovered[created_ids[0]]["status"],
                "recovery_sec": recovery_sec,
            }
            report["results"]["FI-02_batch_disconnect_backoff"] = {
                "batch_count": batch_count,
                "all_reconnecting_sec": round(time.monotonic() - t_stop, 2),
                "outage_events_recorded": len(outage_events),
                "cameras_during_outage": batch_detect_times,
                "cameras_after_recovery": recovered,
            }

            # FI-03: Soak & reconnect loop FD + Memory stability check
            fd_before = backend_fd_count(root)
            mem_before = backend_mem_mb(root)
            for _ in range(reconnect_loops):
                r = await client.post(f"/api/v1/cameras/{created_ids[0]}/reconnect")
                assert r.status_code == 202
                await asyncio.sleep(0.6)
            await wait_status(client, created_ids[0], "CONNECTED", timeout=25.0)
            if soak_sec > 0:
                await asyncio.sleep(soak_sec)
            fd_after = backend_fd_count(root)
            mem_after = backend_mem_mb(root)
            report["results"]["FI-03_soak_and_reconnect_leak_check"] = {
                "reconnect_loops": reconnect_loops,
                "soak_sec": soak_sec,
                "fd_before": fd_before,
                "fd_after": fd_after,
                "fd_delta": fd_after - fd_before,
                "backend_mem_before_mb": mem_before,
                "backend_mem_after_mb": mem_after,
                "backend_mem_delta_mb": round(mem_after - mem_before, 2),
            }

            # FI-04: Live Redis outage on Compose -> verify REST + WebSocket fallback to in-memory
            run_cmd(["docker", "compose", "stop", "redis"], root)
            await asyncio.sleep(2.5)
            sys_res = await client.get("/api/v1/metrics/system")
            cam_res = await client.get(f"/api/v1/cameras/{created_ids[0]}/status")
            async with websockets.connect("ws://127.0.0.1:8000/ws/telemetry") as ws:
                ws_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
            run_cmd(["docker", "compose", "start", "redis"], root)
            await asyncio.sleep(2.0)

            report["results"]["FI-04_redis_outage_fallback"] = {
                "system_metrics_http_status": sys_res.status_code,
                "camera_status_http_status": cam_res.status_code,
                "ws_message_type": ws_msg.get("type"),
                "ws_cameras_count": len(ws_msg.get("cameras", [])),
                "redis_restarted": True,
            }
            report["status"] = "passed"
        finally:
            # Always restore simulator & redis and delete temp FI cameras
            subprocess.run(["docker", "compose", "start", "simulator"], cwd=root, capture_output=True)
            subprocess.run(["docker", "compose", "start", "redis"], cwd=root, capture_output=True)
            for cid in created_ids:
                try:
                    await client.delete(f"/api/v1/cameras/{cid}")
                except Exception:
                    pass

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--batch-count", type=int, default=4)
    parser.add_argument("--soak-sec", type=int, default=30)
    parser.add_argument("--reconnect-loops", type=int, default=10)
    parser.add_argument("--out", default="tests/logs/fault-injection-after.json")
    args = parser.parse_args()
    result = asyncio.run(
        run_suite(Path(args.root).resolve(), args.batch_count, args.soak_sec, args.reconnect_loops, Path(args.out))
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
