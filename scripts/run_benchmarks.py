"""Automated Day 6 multi-tier benchmark runner (4, 8, 16-main, 16-sub, 32 channels)."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx


def compose_simulator(root: Path, count: int, enable_sub: bool) -> None:
    env = {
        **os.environ,
        "SIMULATOR_COUNT": str(count),
        "SIMULATOR_ENABLE_SUB": "true" if enable_sub else "false",
    }
    subprocess.run(
        [
            "docker", "compose",
            "-f", "docker-compose.yml",
            "-f", "docker-compose.gpu.yml",
            "-f", "docker-compose.bench.yml",
            "up", "-d", "--force-recreate", "simulator",
        ],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )


def wait_connected(api: str, prefix: str, expected: int, timeout: float = 45.0) -> int:
    deadline = time.monotonic() + timeout
    connected = 0
    with httpx.Client(base_url=api, timeout=10.0) as client:
        while time.monotonic() < deadline:
            cams = [c for c in client.get("/api/v1/cameras").json() if c["name"].startswith(prefix)]
            connected = sum(1 for c in cams if c["runtime"]["status"] == "CONNECTED")
            if connected >= expected:
                return connected
            time.sleep(1.5)
    return connected


def run_tier(root: Path, api: str, label: str, count: int, with_sub: bool, duration: int, out_file: Path) -> dict:
    print(f"\n=== Tier {label}: count={count}, with_sub={with_sub}, duration={duration}s ===", flush=True)
    subprocess.run([sys.executable, "scripts/seed_cameras.py", "--api", api, "--clean"], cwd=root, check=True)
    compose_simulator(root, count, with_sub)
    time.sleep(max(4.0, count * 0.25))

    seed_cmd = [sys.executable, "scripts/seed_cameras.py", "--api", api, "--count", str(count)]
    if with_sub:
        seed_cmd.append("--with-sub")
    subprocess.run(seed_cmd, cwd=root, check=True)

    connected = wait_connected(api, "Bench Cam", count, timeout=max(35.0, count * 1.5))
    print(f"Connected {connected}/{count} cameras; stabilizing 10s...", flush=True)
    time.sleep(10.0)

    subprocess.run(
        [
            sys.executable, "scripts/benchmark.py",
            "--api", api,
            "--duration", str(duration),
            "--interval", "2.0",
            "--label", label,
            "--out", str(out_file),
        ],
        cwd=root,
        check=True,
    )
    data = json.loads(out_file.read_text(encoding="utf-8"))
    return {
        "label": label,
        "target_channels": count,
        "with_substream": with_sub,
        "duration_sec": duration,
        "output_file": str(out_file),
        "summary": data["summary"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--suffix", default="")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    sfx = args.suffix
    tiers = [
        ("4ch", 4, True, Path(f"tests/logs/benchmark-stream-4ch{sfx}.json")),
        ("8ch", 8, True, Path(f"tests/logs/benchmark-stream-8ch{sfx}.json")),
        ("16ch-main", 16, False, Path(f"tests/logs/benchmark-stream-16ch-main{sfx}.json")),
        ("16ch-sub", 16, True, Path(f"tests/logs/benchmark-stream-16ch-sub{sfx}.json")),
        ("32ch", 32, True, Path(f"tests/logs/benchmark-stream-32ch{sfx}.json")),
    ]

    summary_rows = []
    try:
        for label, count, with_sub, out_rel in tiers:
            row = run_tier(root, args.api, label, count, with_sub, args.duration, root / out_rel)
            summary_rows.append(row)
    finally:
        subprocess.run([sys.executable, "scripts/seed_cameras.py", "--api", args.api, "--clean"], cwd=root, capture_output=True)
        compose_simulator(root, 4, True)

    summary_path = root / f"tests/logs/benchmark-summary{sfx}.json"
    summary_path.write_text(
        json.dumps(
            {
                "captured_at": datetime.now(timezone.utc).isoformat(),
                "duration_per_tier_sec": args.duration,
                "tiers": summary_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved Day 6 benchmark summary to {summary_path}")


if __name__ == "__main__":
    main()
