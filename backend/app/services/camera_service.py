from datetime import datetime, timezone
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain import CameraStatus
from app.infrastructure.mediamtx_client import mtx
from app.infrastructure.mediamtx_paths import sync_camera_paths
from app.infrastructure.redis_store import store
from app.models.camera import Camera
from app.schemas.camera import CameraCreate, CameraOut, CameraRuntime, CameraUpdate
from app.services import stream_manager as stream_manager_module
from app.utils.stream import playback_urls, stream_path

logger = logging.getLogger(__name__)

_STREAM_SYNC_FIELDS = frozenset({"rtsp_url", "sub_rtsp_url", "enabled"})
_MONITOR_RESTART_FIELDS = frozenset({"rtsp_url", "sub_rtsp_url", "enabled", "no_frame_timeout_sec"})


class CameraNotFound(Exception):
    pass


class CameraService:
    def __init__(
        self,
        session: AsyncSession,
        manager: stream_manager_module.StreamManager | None = None,
    ) -> None:
        self.session = session
        self.settings = get_settings()
        self._manager = manager

    @property
    def manager(self) -> stream_manager_module.StreamManager:
        return self._manager or stream_manager_module.stream_manager

    async def list(self) -> list[CameraOut]:
        cameras = (await self.session.scalars(select(Camera).order_by(Camera.id))).all()
        runtimes_by_id = await store.get_runtimes_map()
        return [self._to_output(camera, runtimes_by_id.get(camera.id)) for camera in cameras]

    async def get(self, camera_id: int) -> CameraOut:
        camera = await self._get_model(camera_id)
        runtime_data = await store.get_runtime(camera.id)
        return self._to_output(camera, runtime_data)

    async def create(self, payload: CameraCreate) -> CameraOut:
        camera = Camera(**payload.model_dump())
        self.session.add(camera)
        await self.session.flush()
        synced = False
        try:
            await self._sync_camera(camera)
            synced = True
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            if synced and self.settings.mediamtx_sync_enabled and camera.enabled:
                await self._cleanup_paths_best_effort(camera.id, bool(camera.sub_rtsp_url))
            raise
        await self.session.refresh(camera)
        await self.manager.upsert(camera)
        runtime_data = await store.get_runtime(camera.id)
        return self._to_output(camera, runtime_data)

    async def update(self, camera_id: int, payload: CameraUpdate) -> CameraOut:
        camera = await self._get_model(camera_id)
        had_sub_stream = camera.sub_rtsp_url is not None
        changes = payload.model_dump(exclude_unset=True)
        changed_fields: set[str] = set()
        # Required fields cannot be cleared with null; optional substream can.
        for key, value in changes.items():
            if key in {"name", "rtsp_url"} and value is None:
                continue
            if getattr(camera, key) != value:
                setattr(camera, key, value)
                changed_fields.add(key)

        needs_sync = bool(changed_fields & _STREAM_SYNC_FIELDS)
        needs_restart = bool(changed_fields & _MONITOR_RESTART_FIELDS)
        try:
            if needs_sync:
                await self._sync_camera(camera, remove_sub=had_sub_stream)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(camera)
        if needs_restart:
            await self.manager.upsert(camera)
        runtime_data = await store.get_runtime(camera.id)
        return self._to_output(camera, runtime_data)

    async def delete(self, camera_id: int) -> None:
        camera = await self._get_model(camera_id)
        if self.settings.mediamtx_sync_enabled:
            await mtx.delete_path(stream_path(camera.id))
            if camera.sub_rtsp_url:
                await mtx.delete_path(stream_path(camera.id, "sub"))
        await self.session.delete(camera)
        await self.session.commit()
        await self.manager.remove(camera_id)

    async def _get_model(self, camera_id: int) -> Camera:
        camera = await self.session.get(Camera, camera_id)
        if camera is None:
            raise CameraNotFound(camera_id)
        return camera

    async def _sync_camera(self, camera: Camera, remove_sub: bool = False) -> None:
        await sync_camera_paths(camera, self.settings, remove_sub)

    async def _cleanup_paths_best_effort(self, camera_id: int, has_sub: bool) -> None:
        try:
            await mtx.delete_path(stream_path(camera_id))
            if has_sub:
                await mtx.delete_path(stream_path(camera_id, "sub"))
        except Exception:
            logger.warning("Best-effort MediaMTX path cleanup failed for camera %s", camera_id, exc_info=True)

    async def reconnect(self, camera_id: int) -> bool:
        camera = await self._get_model(camera_id)
        if not camera.enabled:
            return False
        return await self.manager.reconnect(camera)

    def _to_output(self, camera: Camera, runtime_data: dict | None) -> CameraOut:
        resolved = runtime_data or {
            "camera_id": camera.id,
            "status": CameraStatus.DISCONNECTED.value,
        }
        main_path = stream_path(camera.id)
        sub_path = stream_path(camera.id, "sub")
        frame_age_ms = None
        if resolved.get("last_frame_at"):
            last_frame = resolved["last_frame_at"]
            if isinstance(last_frame, str):
                last_frame = datetime.fromisoformat(last_frame.replace("Z", "+00:00"))
            frame_age_ms = max(0.0, (datetime.now(timezone.utc) - last_frame).total_seconds() * 1000)
        resolved = {**resolved, "frame_age_ms": frame_age_ms}
        return CameraOut(
            id=camera.id,
            name=camera.name,
            rtsp_url=camera.rtsp_url,
            sub_rtsp_url=camera.sub_rtsp_url,
            target_width=camera.target_width,
            target_height=camera.target_height,
            target_fps=camera.target_fps,
            enabled=camera.enabled,
            no_frame_timeout_sec=camera.no_frame_timeout_sec,
            created_at=camera.created_at,
            updated_at=camera.updated_at,
            main=playback_urls(
                self.settings.public_rtsp_base,
                self.settings.public_hls_base,
                self.settings.public_webrtc_base,
                main_path,
            ),
            sub=(
                playback_urls(
                    self.settings.public_rtsp_base,
                    self.settings.public_hls_base,
                    self.settings.public_webrtc_base,
                    sub_path,
                )
                if camera.sub_rtsp_url
                else None
            ),
            runtime=CameraRuntime.model_validate(resolved),
        )
