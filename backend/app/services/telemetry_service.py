import asyncio
from datetime import datetime, timezone
import logging

from app.config import get_settings
from app.infrastructure.redis_store import TELEMETRY_CHANNEL, store
from app.schemas.camera import CameraRuntime
from app.services.metrics_collector import MetricsCollector

logger = logging.getLogger(__name__)


class TelemetryService:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.collector = MetricsCollector()
        self._task: asyncio.Task | None = None
        self._latest_snapshot: dict | None = None

    async def start(self) -> None:
        if self.settings.telemetry_enabled and self._task is None:
            self._task = asyncio.create_task(self._run(), name="system-telemetry")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def get_latest_snapshot(self) -> dict:
        if self._latest_snapshot is not None:
            return self._latest_snapshot
        return await self.snapshot()

    async def snapshot(self) -> dict:
        metrics = await self.collector.collect()
        metrics_data = metrics.model_dump(mode="json")
        await store.put_system(metrics_data)
        now = datetime.now(timezone.utc)
        cameras = []
        for runtime in await store.list_runtimes():
            last_frame = runtime.get("last_frame_at")
            frame_age = None
            if last_frame:
                try:
                    frame_time = datetime.fromisoformat(last_frame.replace("Z", "+00:00"))
                    frame_age = max(0, (now - frame_time).total_seconds() * 1000)
                except ValueError:
                    pass
            cameras.append(CameraRuntime.model_validate({**runtime, "frame_age_ms": frame_age}).model_dump(mode="json"))
        payload = {
            "type": "telemetry_snapshot",
            "timestamp": now.isoformat(),
            "system": metrics_data,
            "cameras": cameras,
        }
        self._latest_snapshot = payload
        return payload

    async def _run(self) -> None:
        while True:
            started = asyncio.get_running_loop().time()
            try:
                await store.publish(TELEMETRY_CHANNEL, await self.snapshot())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("telemetry collection failed")
            delay = max(0.1, self.settings.telemetry_interval_sec - (asyncio.get_running_loop().time() - started))
            await asyncio.sleep(delay)


telemetry_service = TelemetryService()
