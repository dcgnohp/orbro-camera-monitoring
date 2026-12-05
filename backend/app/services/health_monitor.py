"""Stage-2 health probe contract.

The process that runs today is `status_poller`: it reads MediaMTX `ready`
and drives connection state. That catches a dropped RTSP session. It does
not measure received FPS and it does not treat a TCP session that sends no
frames as a freeze.

`no_frame_expired` is the check the PyAV packet probe will call once it
records `last_frame_at`. A missing timestamp is not a timeout: a camera
that is still connecting has not produced a sample yet.
"""

from datetime import datetime


def no_frame_expired(
    last_frame_at: datetime | None,
    now: datetime,
    timeout_sec: float,
) -> bool:
    if last_frame_at is None:
        return False
    return (now - last_frame_at).total_seconds() > timeout_sec
