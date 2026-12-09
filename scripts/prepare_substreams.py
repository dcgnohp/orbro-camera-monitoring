"""Inspect Video_BE/b1_streaming MP4 files and pre-encode 640x360 @ 10fps substreams once."""

import argparse
import json
from pathlib import Path
import subprocess


def probe_video(path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate,avg_frame_rate,bit_rate,nb_frames",
        "-show_entries", "format=duration,size,bit_rate",
        "-of", "json", str(path),
    ]
    out = subprocess.check_output(cmd, text=True)
    data = json.loads(out)
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return {
        "file": path.name,
        "codec": stream.get("codec_name"),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "r_frame_rate": stream.get("r_frame_rate"),
        "avg_frame_rate": stream.get("avg_frame_rate"),
        "duration_sec": round(float(fmt.get("duration") or 0), 2),
        "size_mb": round(int(fmt.get("size") or 0) / (1024 * 1024), 2),
        "bit_rate_kbps": round(int(fmt.get("bit_rate") or 0) / 1000, 1),
    }


def make_substream(src: Path, dst: Path, width: int, height: int, fps: int) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-an",
        "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "baseline",
        "-bf", "0", "-g", str(fps * 2), "-b:v", "350k", "-maxrate", "450k", "-bufsize", "700k",
        "-movflags", "+faststart",
        str(dst),
    ]
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src-dir", default="/videos")
    parser.add_argument("--dst-dir", default="/videos_sub")
    parser.add_argument("--report", default="/tests_logs/video_be_metadata.json")
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=360)
    parser.add_argument("--fps", type=int, default=10)
    parser.add_argument("--skip-encode", action="store_true")
    args = parser.parse_args()

    src_dir = Path(args.src_dir)
    dst_dir = Path(args.dst_dir)
    files = sorted(src_dir.glob("*.mp4"))
    metadata = []
    for f in files:
        info = probe_video(f)
        sub_file = dst_dir / f.name
        if not args.skip_encode and not sub_file.exists():
            print(f"Pre-encoding substream for {f.name} -> {sub_file}", flush=True)
            make_substream(f, sub_file, args.width, args.height, args.fps)
        if sub_file.exists():
            sub_info = probe_video(sub_file)
            info["substream"] = {
                "width": sub_info["width"],
                "height": sub_info["height"],
                "fps": sub_info["avg_frame_rate"],
                "bit_rate_kbps": sub_info["bit_rate_kbps"],
                "size_mb": sub_info["size_mb"],
            }
        metadata.append(info)

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps({"files": metadata}, indent=2), encoding="utf-8")
    print(f"Saved metadata for {len(metadata)} videos to {report_path}")


if __name__ == "__main__":
    main()
