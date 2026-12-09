"""Seed or clean N test cameras against the running backend API."""

import argparse
import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--count", type=int, default=4)
    parser.add_argument("--with-sub", action="store_true")
    parser.add_argument("--prefix", default="Bench Cam")
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()

    with httpx.Client(base_url=args.api.rstrip("/"), timeout=15.0) as client:
        existing = client.get("/api/v1/cameras").json()
        if args.clean:
            removed = 0
            for cam in existing:
                if cam["name"].startswith(args.prefix):
                    r = client.delete(f"/api/v1/cameras/{cam['id']}")
                    r.raise_for_status()
                    removed += 1
            print(f"Removed {removed} '{args.prefix}*' cameras")
            return

        by_name = {cam["name"]: cam for cam in existing}
        created = 0
        for i in range(1, args.count + 1):
            name = f"{args.prefix} {i:02d}"
            if name in by_name:
                continue
            payload = {
                "name": name,
                "rtsp_url": f"rtsp://127.0.0.1:8654/sim-{i}-main",
                "sub_rtsp_url": f"rtsp://127.0.0.1:8654/sim-{i}-sub" if args.with_sub else None,
                "target_width": 1280,
                "target_height": 720,
                "target_fps": 25,
                "enabled": True,
                "no_frame_timeout_sec": 5.0,
            }
            r = client.post("/api/v1/cameras", json=payload)
            r.raise_for_status()
            created += 1
        print(f"Seeded {created} cameras (target count={args.count}, with_sub={args.with_sub})")


if __name__ == "__main__":
    main()
