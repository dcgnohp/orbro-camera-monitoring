import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Callable

import av

from app.config import Settings
from app.domain import CameraStatus, EventType
from app.infrastructure.mediamtx_client import MediaMTXClient, mtx
from app.services.backoff import backoff_delay
from app.utils.stream import stream_path

logger = logging.getLogger(__name__)


def no_frame_expired(
    last_frame_at: datetime | None,
    now: datetime,
    timeout_sec: float,
) -> bool:
    if last_frame_at is None:
        return False
    return (now - last_frame_at).total_seconds() > timeout_sec


@dataclass(frozen=True)
class CameraProbeConfig:
    camera_id: int
    rtsp_url: str
    no_frame_timeout_sec: float
    sub_rtsp_url: str | None = None


_OPEN_SEMAPHORE = threading.Semaphore(4)
_RTSP_PROBE_OPTIONS = {
    "rtsp_transport": "tcp",
    "probesize": "65536",
    "analyzeduration": "500000",
    "fflags": "nobuffer",
    "flags": "low_delay",
}


@dataclass(frozen=True)
class PacketBatch:
    received_at: float
    last_frame_wall: float
    received_fps: float | None
    source_fps: float | None


@dataclass(frozen=True)
class ProbeFailure:
    message: str


ProbeMessage = PacketBatch | ProbeFailure
RuntimeCallback = Callable[[dict[str, Any], str | None, str | None], Any]


class _PacketReader:
    """Read compressed packets on a dedicated thread and emit throttled FPS summaries."""

    def __init__(
        self,
        url: str,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[ProbeMessage],
        emit_interval_sec: float = 0.5,
    ) -> None:
        self.url = url
        self.loop = loop
        self.queue = queue
        self.emit_interval_sec = max(0.1, emit_interval_sec)
        self.stop_event = threading.Event()
        self.last_packet_monotonic: float | None = None
        self.thread = threading.Thread(target=self._read, name="camera-packet-reader", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def join(self, timeout: float) -> None:
        self.thread.join(timeout)

    def _offer(self, message: ProbeMessage) -> None:
        def put() -> None:
            if self.queue.full():
                try:
                    self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            self.queue.put_nowait(message)

        try:
            self.loop.call_soon_threadsafe(put)
        except RuntimeError:
            self.stop_event.set()

    def _read(self) -> None:
        frame_times: deque[float] = deque()
        last_pts: float | None = None
        last_emit: float | None = None
        container = None
        try:
            with _OPEN_SEMAPHORE:
                if self.stop_event.is_set():
                    return
                container = av.open(
                    self.url,
                    options=_RTSP_PROBE_OPTIONS,
                    timeout=(5.0, 1.0),
                )
            with container:
                if not container.streams.video:
                    raise RuntimeError("RTSP source has no video stream")
                stream = container.streams.video[0]
                source_fps = float(stream.average_rate) if stream.average_rate else None
                for packet in container.demux(stream):
                    if self.stop_event.is_set():
                        break
                    if packet.size <= 0 or packet.pts is None or packet.time_base is None:
                        continue
                    now = time.monotonic()
                    self.last_packet_monotonic = now
                    packet_pts = packet.pts * float(packet.time_base)
                    if packet_pts != last_pts:
                        frame_times.append(now)
                        last_pts = packet_pts
                    while frame_times and now - frame_times[0] > 5.0:
                        frame_times.popleft()

                    if last_emit is None or (now - last_emit) >= self.emit_interval_sec:
                        received_fps = None
                        if frame_times:
                            window = max(1.0, min(5.0, now - frame_times[0]))
                            received_fps = len(frame_times) / window
                        self._offer(
                            PacketBatch(
                                received_at=now,
                                last_frame_wall=time.time(),
                                received_fps=received_fps,
                                source_fps=source_fps,
                            )
                        )
                        last_emit = now
        except Exception as exc:
            if not self.stop_event.is_set():
                self._offer(ProbeFailure(str(exc) or type(exc).__name__))


class HealthMonitor:
    def __init__(
        self,
        camera: CameraProbeConfig,
        settings: Settings,
        on_runtime: RuntimeCallback,
        media_client: MediaMTXClient | None = None,
    ) -> None:
        self.camera = camera
        self.settings = settings
        self.on_runtime = on_runtime
        self.media_client = media_client or mtx
        self._stop_event = asyncio.Event()
        self._consecutive_failures = 0
        self._runtime: dict[str, Any] = {
            "camera_id": camera.camera_id,
            "status": CameraStatus.CONNECTING.value,
            "source_fps": None,
            "received_fps": None,
            "latency_ms": None,
            "reconnect_count": 0,
            "consecutive_retries": 0,
            "uptime_seconds": 0.0,
            "last_connected_at": None,
            "last_disconnected_at": None,
            "last_frame_at": None,
            "last_error": None,
            "mediamtx_ready": None,
            "bytes_received": None,
        }

    def stop(self) -> None:
        self._stop_event.set()

    async def run(self, previous: dict[str, Any] | None = None) -> None:
        if previous:
            for key in ("reconnect_count", "consecutive_retries", "last_connected_at", "last_disconnected_at"):
                self._runtime[key] = previous.get(key, self._runtime[key])
        await self._publish(event_type=None, message=None)

        self._consecutive_failures = 0
        while not self._stop_event.is_set():
            try:
                await self._probe()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                self._consecutive_failures += 1
                self._runtime["consecutive_retries"] = self._consecutive_failures
                self._runtime["reconnect_count"] += 1
                self._runtime["last_error"] = str(exc)
                self._runtime["last_disconnected_at"] = datetime.now(timezone.utc).isoformat()
                exhausted = self._consecutive_failures >= self.settings.reconnect_max_consecutive
                next_status = CameraStatus.DISCONNECTED.value if exhausted else CameraStatus.RECONNECTING.value
                event_type = (
                    EventType.DISCONNECTED.value
                    if exhausted
                    else getattr(exc, "event_type", EventType.RECONNECTING.value)
                )
                await self._set_status(next_status, event_type, str(exc))
                # Keep probing gently at max backoff even after DISCONNECTED so the camera self-heals.
                delay = (
                    self.settings.reconnect_max_backoff_sec
                    if exhausted
                    else self._retry_delay(self._consecutive_failures)
                )
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except TimeoutError:
                    pass
            else:
                self._consecutive_failures = 0

    def _retry_delay(self, attempt: int) -> float:
        return backoff_delay(
            attempt,
            self.settings.reconnect_base_sec,
            self.settings.reconnect_max_backoff_sec,
        )

    def _target_stream_kind(self) -> str:
        if self.settings.health_monitor_prefer_sub and self.camera.sub_rtsp_url:
            return "sub"
        return "main"

    async def _probe(self) -> None:
        stream_kind = self._target_stream_kind()
        path_name = stream_path(self.camera.camera_id, stream_kind)
        if self.settings.mediamtx_sync_enabled and self.settings.status_poller_enabled:
            # Allow a brief startup grace period on initial CONNECTING so valid RTSP handshakes
            # do not emit a false-positive RECONNECTING warning during the first ~2 seconds.
            grace_deadline = (
                time.monotonic() + 2.5
                if self._runtime["status"] == CameraStatus.CONNECTING.value
                else time.monotonic()
            )
            path = await self.media_client.get_path(path_name)
            ready = bool(path and path.get("ready"))
            while not ready and not self._stop_event.is_set() and time.monotonic() < grace_deadline:
                await asyncio.sleep(0.5)
                path = await self.media_client.get_path(path_name)
                ready = bool(path and path.get("ready"))
            self._runtime["mediamtx_ready"] = ready
            self._runtime["bytes_received"] = path.get("bytesReceived") if path else None
            await self._publish(event_type=None, message=None)
            if not ready:
                raise ConnectionError("MediaMTX path is not ready")
            url = f"{self.settings.mediamtx_rtsp_base.rstrip('/')}/{path_name}"
        else:
            url = self.camera.sub_rtsp_url if stream_kind == "sub" and self.camera.sub_rtsp_url else self.camera.rtsp_url

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[ProbeMessage] = asyncio.Queue(maxsize=32)
        reader = _PacketReader(url, loop, queue)
        reader.start()
        connected_at: float | None = None
        probe_started = time.monotonic()
        last_published = probe_started
        try:
            while not self._stop_event.is_set():
                try:
                    message = await asyncio.wait_for(
                        queue.get(), timeout=max(0.1, self.settings.status_poll_interval_sec)
                    )
                except TimeoutError:
                    last_packet = reader.last_packet_monotonic
                    if last_packet is None:
                        if time.monotonic() - probe_started > self.camera.no_frame_timeout_sec:
                            raise NoFrameTimeout("No video packet received before timeout")
                    elif time.monotonic() - last_packet > self.camera.no_frame_timeout_sec:
                        raise NoFrameTimeout("No video packet received before timeout")
                    if self.settings.mediamtx_sync_enabled and self.settings.status_poller_enabled:
                        path = await self.media_client.get_path(path_name)
                        self._runtime["mediamtx_ready"] = bool(path and path.get("ready"))
                        self._runtime["bytes_received"] = path.get("bytesReceived") if path else None
                        if not self._runtime["mediamtx_ready"]:
                            raise ConnectionError("MediaMTX path is not ready")
                    await self._publish(event_type=None, message=None)
                    continue

                if isinstance(message, ProbeFailure):
                    raise ConnectionError(message.message)

                now = message.received_at
                if message.source_fps is not None:
                    self._runtime["source_fps"] = message.source_fps
                if message.received_fps is not None:
                    self._runtime["received_fps"] = message.received_fps
                self._runtime["last_frame_at"] = datetime.fromtimestamp(
                    message.last_frame_wall, tz=timezone.utc
                ).isoformat()
                self._runtime["last_error"] = None
                if connected_at is None:
                    connected_at = now
                    self._consecutive_failures = 0
                    self._runtime["last_connected_at"] = datetime.now(timezone.utc).isoformat()
                    self._runtime["consecutive_retries"] = 0
                    await self._set_status(
                        CameraStatus.CONNECTED.value,
                        EventType.CONNECTED.value,
                        "Video packets received",
                    )
                    last_published = now
                self._runtime["uptime_seconds"] = max(0.0, now - connected_at)
                if now - last_published >= 1.0:
                    await self._publish(event_type=None, message=None)
                    last_published = now
        finally:
            reader.stop()
            await asyncio.to_thread(reader.join, 2.0)

    async def _set_status(self, status: str, event_type: str, message: str) -> None:
        changed = self._runtime["status"] != status
        self._runtime["status"] = status
        await self._publish(event_type=event_type if changed else None, message=message if changed else None)

    async def _publish(self, event_type: str | None, message: str | None) -> None:
        result = self.on_runtime(dict(self._runtime), event_type, message)
        if asyncio.iscoroutine(result):
            await result


class NoFrameTimeout(TimeoutError):
    event_type = EventType.NO_FRAME_TIMEOUT.value
