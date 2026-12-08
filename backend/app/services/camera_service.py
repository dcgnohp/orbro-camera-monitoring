from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.infrastructure.mediamtx_client import mtx
from app.infrastructure.mediamtx_paths import sync_camera_paths
from app.infrastructure.redis_store import store
from app.models.camera import Camera
from app.schemas.camera import CameraCreate, CameraOut, CameraRuntime, CameraUpdate
from app.utils.stream import playback_urls, stream_path


class CameraNotFound(Exception):
    pass


class CameraService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def list(self) -> list[CameraOut]:
        cameras = (await self.session.scalars(select(Camera).order_by(Camera.id))).all()
        return [await self._to_output(camera) for camera in cameras]

    async def get(self, camera_id: int) -> CameraOut:
        camera = await self._get_model(camera_id)
        return await self._to_output(camera)

    async def create(self, payload: CameraCreate) -> CameraOut:
        camera = Camera(**payload.model_dump())
        self.session.add(camera)
        await self.session.flush()
        try:
            await self._sync_camera(camera)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(camera)
        from app.services.stream_manager import stream_manager

        await stream_manager.upsert(camera)
        return await self._to_output(camera)

    async def update(self, camera_id: int, payload: CameraUpdate) -> CameraOut:
        camera = await self._get_model(camera_id)
        had_sub_stream = camera.sub_rtsp_url is not None
        changes = payload.model_dump(exclude_unset=True)
        # Required fields cannot be cleared with null; optional substream can.
        for key, value in changes.items():
            if key in {"name", "rtsp_url"} and value is None:
                continue
            setattr(camera, key, value)
        try:
            await self._sync_camera(camera, remove_sub=had_sub_stream)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await self.session.refresh(camera)
        from app.services.stream_manager import stream_manager

        await stream_manager.upsert(camera)
        return await self._to_output(camera)

    async def delete(self, camera_id: int) -> None:
        camera = await self._get_model(camera_id)
        if self.settings.mediamtx_sync_enabled:
            await mtx.delete_path(stream_path(camera.id))
            if camera.sub_rtsp_url:
                await mtx.delete_path(stream_path(camera.id, "sub"))
        await self.session.delete(camera)
        await self.session.commit()
        from app.services.stream_manager import stream_manager

        await stream_manager.remove(camera_id)

    async def _get_model(self, camera_id: int) -> Camera:
        camera = await self.session.get(Camera, camera_id)
        if camera is None:
            raise CameraNotFound(camera_id)
        return camera

    async def _sync_camera(self, camera: Camera, remove_sub: bool = False) -> None:
        await sync_camera_paths(camera, self.settings, remove_sub)

    async def reconnect(self, camera_id: int) -> bool:
        camera = await self._get_model(camera_id)
        if not camera.enabled:
            return False
        from app.services.stream_manager import stream_manager

        return await stream_manager.reconnect(camera)

    async def _to_output(self, camera: Camera) -> CameraOut:
        runtime_data = await store.get_runtime(camera.id) or {
            "camera_id": camera.id,
            "status": "DISCONNECTED",
        }
        main_path = stream_path(camera.id)
        sub_path = stream_path(camera.id, "sub")
        frame_age_ms = None
        if runtime_data.get("last_frame_at"):
            from datetime import datetime, timezone

            last_frame = runtime_data["last_frame_at"]
            if isinstance(last_frame, str):
                last_frame = datetime.fromisoformat(last_frame.replace("Z", "+00:00"))
            frame_age_ms = max(0.0, (datetime.now(timezone.utc) - last_frame).total_seconds() * 1000)
        runtime_data = {**runtime_data, "frame_age_ms": frame_age_ms}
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
            runtime=CameraRuntime.model_validate(runtime_data),
        )
