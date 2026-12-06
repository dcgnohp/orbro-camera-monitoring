"""Helpers for stable MediaMTX path and playback URL construction."""

from urllib.parse import quote


def stream_path(camera_id: int, kind: str = "main") -> str:
    if kind not in {"main", "sub"}:
        raise ValueError(f"unsupported stream kind: {kind}")
    return f"cam-{camera_id}-{kind}"


def rewrite_source_url(url: str, rewrite_from: str, rewrite_to: str) -> str:
    if rewrite_from and rewrite_to:
        return url.replace(rewrite_from, rewrite_to, 1)
    return url


def playback_urls(rtsp_base: str, hls_base: str, webrtc_base: str, path: str) -> dict[str, str]:
    encoded_path = quote(path, safe="-")
    return {
        "rtsp": f"{rtsp_base.rstrip('/')}/{encoded_path}",
        "hls": f"{hls_base.rstrip('/')}/{encoded_path}/index.m3u8",
        "webrtc": f"{webrtc_base.rstrip('/')}/{encoded_path}/whep",
    }
