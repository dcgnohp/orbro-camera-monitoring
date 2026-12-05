"""MediaMTX path names and source URL rewrite.

Path names use `cam-{id}-main` instead of `cam-{id}/main`. MediaMTX allows a
slash in an RTSP path, but the Control API takes the name as one URL segment.
A leading `~` is reserved for regex paths, so it is not used as an escape.
"""


def stream_path(camera_id: int, kind: str) -> str:
    if kind not in {"main", "sub"}:
        raise ValueError(f"unsupported stream kind: {kind}")
    return f"cam-{camera_id}-{kind}"


def rewrite_source_url(url: str, rewrite_from: str, rewrite_to: str) -> str:
    if rewrite_from and rewrite_to:
        return url.replace(rewrite_from, rewrite_to, 1)
    return url
