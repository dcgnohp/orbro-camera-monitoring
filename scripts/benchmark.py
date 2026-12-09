"""Collect real system, per-camera, and Docker container metrics over a benchmark window."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import time

import httpx


def docker_stats() -> list[dict]:
    cmd = ["docker", "stats", "--no-stream", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}"]
    out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)
    rows = []
    for line in out.strip().splitlines():
        parts = line.split("|")
        if len(parts) != 4:
            continue
        name, cpu_s, mem_usage, mem_p = parts
        rows.append({
            "container": name,
            "cpu_percent": float(cpu_s.rstrip("%") or 0),
            "mem_usage": mem_usage.strip(),
            "mem_percent": float(mem_p.rstrip("%") or 0),
        })
    return rows


def summarize(values: list[float]) -> dict | None:
    if not values:
        return None
    ordered = sorted(values)
    p95_idx = min(len(ordered) - 1, int(0.95 * (len(ordered) - 1)))
    return {
        "min": round(min(values), 2),
        "avg": round(statistics.mean(values), 2),
        "max": round(max(values), 2),
        "p95": round(ordered[p95_idx], 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=int, default=30, help="Measurement duration in seconds")
    parser.add_argument("--interval", type=float, default=2.0, help="Sampling interval in seconds")
    parser.add_argument("--label", default="bench")
    parser.add_argument("--out", default="tests/logs/benchmark.json")
    args = parser.parse_args()

    samples = []
    cpu_vals, mem_vals, gpu_vals, vram_vals = [], [], [], []
    fps_vals, frame_age_vals, connected_counts = [], [], []
    container_cpu: dict[str, list[float]] = {}

    start_wall = datetime.now(timezone.utc).isoformat()
    deadline = time.monotonic() + args.duration

    with httpx.Client(base_url=args.api.rstrip("/"), timeout=10.0) as client:
        while time.monotonic() < deadline:
            t0 = time.monotonic()
            sys_m = client.get("/api/v1/metrics/system").json()
            cams = client.get("/api/v1/cameras").json()
            try:
                dstats = docker_stats()
            except Exception:
                dstats = []

            cpu_vals.append(sys_m["cpu_percent"])
            mem_vals.append(sys_m["memory_used_mb"])
            if sys_m.get("gpus"):
                gpu_vals.append(sys_m["gpus"][0]["utilization_percent"])
                vram_vals.append(sys_m["gpus"][0]["memory_used_mb"])

            connected = 0
            sample_fps = []
            for cam in cams:
                rt = cam["runtime"]
                if rt["status"] == "CONNECTED":
                    connected += 1
                if rt.get("received_fps") is not None:
                    fps_vals.append(rt["received_fps"])
                    sample_fps.append(rt["received_fps"])
                if rt.get("frame_age_ms") is not None:
                    frame_age_vals.append(rt["frame_age_ms"])
            connected_counts.append(connected)

            for row in dstats:
                container_cpu.setdefault(row["container"], []).append(row["cpu_percent"])

            samples.append({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "cpu_percent": sys_m["cpu_percent"],
                "memory_used_mb": round(sys_m["memory_used_mb"], 1),
                "gpu_percent": sys_m["gpus"][0]["utilization_percent"] if sys_m.get("gpus") else None,
                "gpu_vram_used_mb": sys_m["gpus"][0]["memory_used_mb"] if sys_m.get("gpus") else None,
                "connected_cameras": connected,
                "total_cameras": len(cams),
                "avg_received_fps": round(statistics.mean(sample_fps), 2) if sample_fps else None,
                "containers": dstats,
            })

            sleep_for = max(0.2, args.interval - (time.monotonic() - t0))
            time.sleep(sleep_for)

    result = {
        "label": args.label,
        "started_at": start_wall,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "duration_sec": args.duration,
        "samples_count": len(samples),
        "summary": {
            "cpu_percent": summarize(cpu_vals),
            "memory_used_mb": summarize(mem_vals),
            "gpu_percent": summarize(gpu_vals),
            "gpu_vram_used_mb": summarize(vram_vals),
            "received_fps": summarize(fps_vals),
            "frame_age_ms": summarize(frame_age_vals),
            "connected_cameras_min": min(connected_counts) if connected_counts else 0,
            "connected_cameras_max": max(connected_counts) if connected_counts else 0,
            "container_cpu_avg": {k: round(statistics.mean(v), 2) for k, v in sorted(container_cpu.items())},
        },
        "samples": samples,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"label": args.label, "summary": result["summary"]}, indent=2))


if __name__ == "__main__":
    main()
