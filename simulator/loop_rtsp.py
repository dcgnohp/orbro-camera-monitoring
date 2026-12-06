import os
import signal
import subprocess
import time
from pathlib import Path


VIDEO_DIR = Path(os.getenv("VIDEO_DIR", "/videos"))
RTSP_BASE = os.getenv("SIMULATOR_RTSP_BASE", "rtsp://mediamtx-src:8554")
VIDEO_NAMES = [
    name.strip()
    for name in os.getenv("SIMULATOR_VIDEOS", "sofa.mp4,slip.mp4,office.mp4,lpr.mp4").split(",")
    if name.strip()
]
processes: dict[str, subprocess.Popen] = {}
stopping = False


def stop(_signum, _frame):
    global stopping
    stopping = True
    for process in processes.values():
        process.terminate()


def start(video_name: str, camera_number: int) -> subprocess.Popen:
    source = VIDEO_DIR / video_name
    if not source.is_file():
        raise FileNotFoundError(f"Video not found: {source}")
    url = f"{RTSP_BASE.rstrip('/')}/sim-{camera_number}-main"
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "warning",
        "-re", "-stream_loop", "-1", "-i", str(source),
        "-an", "-c:v", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", url,
    ]
    print(f"Publishing {source.name} to {url}", flush=True)
    return subprocess.Popen(command)


def main() -> None:
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    for number, video in enumerate(VIDEO_NAMES, start=1):
        processes[video] = start(video, number)
        time.sleep(0.25)
    while not stopping:
        for number, video in enumerate(VIDEO_NAMES, start=1):
            process = processes[video]
            if process.poll() is not None and not stopping:
                print(f"Publisher exited ({process.returncode}); restarting {video}", flush=True)
                processes[video] = start(video, number)
        time.sleep(1)
    for process in processes.values():
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


if __name__ == "__main__":
    main()
