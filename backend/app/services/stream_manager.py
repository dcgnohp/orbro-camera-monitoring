import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any

from sqlalchemy import select

from app.config import Settings, get_settings
from app.domain import CameraStatus, EventType
from app.infrastructure.database import SessionLocal
from app.infrastructure.mediamtx_paths import sync_camera_paths
from app.infrastructure.redis_store import TELEMETRY_CHANNEL, store
from app.models.camera import Camera
from app.models.camera_event import CameraEvent
from app.schemas.camera import CameraEventOut
from app.services.health_monitor import CameraProbeConfig, HealthMonitor

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ManagedCamera:
    id: int
    name: str
    rtsp_url: str
    sub_rtsp_url: str | None
    enabled: bool
    no_frame_timeout_sec: float

    @classmethod
    def from_model(cls, camera: Camera) -> "ManagedCamera":
        return cls(
            id=camera.id,
            name=camera.name,
            rtsp_url=camera.rtsp_url,
            sub_rtsp_url=camera.sub_rtsp_url,
            enabled=camera.enabled,
            no_frame_timeout_sec=camera.no_frame_timeout_sec,
        )


class StreamManager:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._tasks: dict[int, asyncio.Task[None]] = {}
        self._camera_locks: dict[int, asyncio.Lock] = {}
        self._running = False

    @property
    def task_count(self) -> int:
        return sum(not task.done() for task in self._tasks.values())

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        async with SessionLocal() as session:
            cameras = list((await session.scalars(select(Camera).order_by(Camera.id))).all())
        for model in cameras:
            camera = ManagedCamera.from_model(model)
            try:
                await sync_camera_paths(model, self.settings)
            except Exception:
                logger.exception("Could not reconcile MediaMTX paths for camera %s", camera.id)
            await self.upsert(camera)
        logger.info("stream manager started with %s cameras", len(cameras))

    async def stop(self) -> None:
        self._running = False
        tasks = list(self._tasks.values())
        self._tasks.clear()
        self._camera_locks.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("stream manager stopped")

    async def upsert(self, camera: Camera | ManagedCamera) -> None:
        managed = camera if isinstance(camera, ManagedCamera) else ManagedCamera.from_model(camera)
        async with self._camera_lock(managed.id):
            await self._cancel_locked(managed.id)
            if not self._running:
                return
            if not managed.enabled:
                await store.put_runtime(managed.id, self._disconnected_runtime(managed))
                return
            previous = await store.get_runtime(managed.id)
            config = CameraProbeConfig(
                camera_id=managed.id,
                rtsp_url=managed.rtsp_url,
                no_frame_timeout_sec=managed.no_frame_timeout_sec,
                sub_rtsp_url=managed.sub_rtsp_url,
            )
            task = asyncio.create_task(
                HealthMonitor(
                    config,
                    self.settings,
                    lambda runtime, event_type, message: self._on_runtime(managed, runtime, event_type, message),
                ).run(previous),
                name=f"camera-monitor-{managed.id}",
            )
            self._tasks[managed.id] = task
            task.add_done_callback(lambda done, camera_id=managed.id: self._task_done(camera_id, done))

    async def remove(self, camera_id: int) -> None:
        lock = self._camera_lock(camera_id)
        async with lock:
            await self._cancel_locked(camera_id)
        if not lock.locked() and self._camera_locks.get(camera_id) is lock:
            self._camera_locks.pop(camera_id, None)
        await store.delete_runtime(camera_id)

    async def reconnect(self, camera: Camera | ManagedCamera) -> bool:
        managed = camera if isinstance(camera, ManagedCamera) else ManagedCamera.from_model(camera)
        if not self._running or not managed.enabled:
            return False
        await self.upsert(managed)
        return True

    def _camera_lock(self, camera_id: int) -> asyncio.Lock:
        return self._camera_locks.setdefault(camera_id, asyncio.Lock())

    async def _cancel_locked(self, camera_id: int) -> None:
        task = self._tasks.pop(camera_id, None)
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def _task_done(self, camera_id: int, task: asyncio.Task[None]) -> None:
        if self._tasks.get(camera_id) is not task:
            return
        self._tasks.pop(camera_id, None)
        if not task.cancelled() and task.exception() is not None:
            exc = task.exception()
            logger.error("camera monitor crashed for %s", camera_id, exc_info=(type(exc), exc, exc.__traceback__))

    async def _on_runtime(
        self,
        camera: ManagedCamera,
        runtime: dict[str, Any],
        event_type: str | None,
        message: str | None,
    ) -> None:
        await store.put_runtime(camera.id, runtime)
        if not event_type:
            return

        severity = (
            "critical" if event_type in {EventType.NO_FRAME_TIMEOUT.value, EventType.DISCONNECTED.value}
            else "info" if event_type == EventType.CONNECTED.value
            else "warning"
        )
        created_at = datetime.now(timezone.utc).isoformat()
        event_data: dict[str, Any] = {
            "id": None,
            "camera_id": camera.id,
            "camera_name": camera.name,
            "event_type": event_type,
            "severity": severity,
            "message": message or event_type,
            "retry_attempt": runtime.get("consecutive_retries", 0),
            "created_at": created_at,
        }
        try:
            async with SessionLocal() as session:
                event = CameraEvent(
                    camera_id=camera.id,
                    event_type=event_type,
                    severity=severity,
                    message=message or event_type,
                    retry_attempt=runtime.get("consecutive_retries", 0),
                )
                session.add(event)
                await session.commit()
                await session.refresh(event)
                event_data = CameraEventOut.model_validate(event).model_dump(mode="json")
                event_data["camera_name"] = camera.name
        except Exception:
            logger.exception("Could not persist camera event for camera %s", camera.id)

        await store.publish(
            TELEMETRY_CHANNEL,
            {"type": "camera_alert", **event_data},
        )

    @staticmethod
    def _disconnected_runtime(camera: ManagedCamera) -> dict[str, Any]:
        return {
            "camera_id": camera.id,
            "status": CameraStatus.DISCONNECTED.value,
            "source_fps": None,
            "received_fps": None,
            "latency_ms": None,
            "reconnect_count": 0,
            "consecutive_retries": 0,
            "uptime_seconds": 0.0,
            "last_connected_at": None,
            "last_disconnected_at": None,
            "last_frame_at": None,
            "last_error": "Camera is disabled",
            "mediamtx_ready": False,
            "bytes_received": None,
        }


stream_manager = StreamManager()
