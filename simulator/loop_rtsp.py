import os
import signal
import subprocess
import time
from pathlib import Path


VIDEO_DIR = Path(os.getenv("VIDEO_DIR", "/videos"))
SUB_VIDEO_DIR = Path(os.getenv("SUB_VIDEO_DIR", "/videos_sub"))
RTSP_BASE = os.getenv("SIMULATOR_RTSP_BASE", "rtsp://mediamtx-src:8554")
VIDEO_NAMES = [
    name.strip()
    for name in os.getenv("SIMULATOR_VIDEOS", "sofa.mp4,slip.mp4,office.mp4,lpr.mp4").split(",")
    if name.strip()
]
SIMULATOR_COUNT = int(os.getenv("SIMULATOR_COUNT", "0"))
ENABLE_SUB = os.getenv("SIMULATOR_ENABLE_SUB", "false").lower() in {"1", "true", "yes"}

processes: dict[str, subprocess.Popen] = {}
stopping = False


def stop(_signum, _frame):
    global stopping
    stopping = True
    for process in processes.values():
        process.terminate()


def start(video_name: str, camera_number: int, stream_kind: str = "main", video_dir: Path | None = None) -> subprocess.Popen:
    root_dir = video_dir or VIDEO_DIR
    source = root_dir / video_name
    if not source.is_file():
        raise FileNotFoundError(f"Video not found: {source}")
    url = f"{RTSP_BASE.rstrip('/')}/sim-{camera_number}-{stream_kind}"
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
        "-re", "-stream_loop", "-1", "-i", str(source),
        "-an", "-c:v", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url,
    ]
    print(f"Publishing {source.name} to {url}", flush=True)
    return subprocess.Popen(command)


def _resolve_plan() -> list[tuple[int, str, str, Path]]:
    available = VIDEO_NAMES or sorted(p.name for p in VIDEO_DIR.glob("*.mp4"))
    if not available:
        raise RuntimeError(f"No MP4 files found in {VIDEO_DIR}")
    total = SIMULATOR_COUNT if SIMULATOR_COUNT > 0 else len(available)
    plan: list[tuple[int, str, str, Path]] = []
    for number in range(1, total + 1):
        video = available[(number - 1) % len(available)]
        plan.append((number, video, "main", VIDEO_DIR))
        if ENABLE_SUB and (SUB_VIDEO_DIR / video).is_file():
            plan.append((number, video, "sub", SUB_VIDEO_DIR))
    return plan


def main() -> None:
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    plan = _resolve_plan()
    for number, video, kind, directory in plan:
        key = f"{number}-{kind}"
        processes[key] = start(video, number, stream_kind=kind, video_dir=directory)
        time.sleep(0.15)
    while not stopping:
        for number, video, kind, directory in plan:
            key = f"{number}-{kind}"
            process = processes[key]
            if process.poll() is not None and not stopping:
                print(f"Publisher {key} exited ({process.returncode}); restarting {video}", flush=True)
                processes[key] = start(video, number, stream_kind=kind, video_dir=directory)
        time.sleep(1)
    for process in processes.values():
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    main()
