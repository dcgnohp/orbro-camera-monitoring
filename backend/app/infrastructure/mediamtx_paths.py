from app.config import Settings, get_settings
from app.infrastructure.mediamtx_client import mtx
from app.utils.stream import rewrite_source_url, stream_path


async def sync_camera_paths(camera, settings: Settings | None = None, remove_sub: bool = False) -> None:
    config = settings or get_settings()
    if not config.mediamtx_sync_enabled:
        return
    if not camera.enabled:
        await mtx.delete_path(stream_path(camera.id))
        if camera.sub_rtsp_url or remove_sub:
            await mtx.delete_path(stream_path(camera.id, "sub"))
        return

    main_url = rewrite_source_url(camera.rtsp_url, config.rtsp_rewrite_from, config.rtsp_rewrite_to)
    await mtx.add_path(stream_path(camera.id), main_url)
    if camera.sub_rtsp_url:
        sub_url = rewrite_source_url(camera.sub_rtsp_url, config.rtsp_rewrite_from, config.rtsp_rewrite_to)
        await mtx.add_path(stream_path(camera.id, "sub"), sub_url)
    elif remove_sub:
        await mtx.delete_path(stream_path(camera.id, "sub"))
