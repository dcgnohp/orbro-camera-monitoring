import asyncio
import csv
from datetime import datetime, timezone
import io
import logging
import platform
import time

import psutil

from app.schemas.system import SystemMetrics

logger = logging.getLogger(__name__)


class MetricsCollector:
    def __init__(self, gpu_poll_interval_sec: float = 3.0) -> None:
        psutil.cpu_percent(interval=None)
        self._gpu_unavailable_logged = False
        self._gpu_binary_missing = False
        self._gpu_poll_interval_sec = max(0.0, gpu_poll_interval_sec)
        self._last_gpu_poll: float | None = None
        self._cached_gpus: list[dict] = []

    async def collect(self) -> SystemMetrics:
        cpu, memory, gpus = await asyncio.gather(
            asyncio.to_thread(psutil.cpu_percent, None),
            asyncio.to_thread(psutil.virtual_memory),
            self._gpu_metrics(),
        )
        return SystemMetrics(
            timestamp=datetime.now(timezone.utc),
            cpu_percent=cpu,
            cpu_count=psutil.cpu_count() or 1,
            memory_percent=memory.percent,
            memory_used_mb=memory.used / (1024 * 1024),
            memory_total_mb=memory.total / (1024 * 1024),
            platform=platform.platform(),
            gpus=gpus,
        )

    async def _gpu_metrics(self) -> list[dict]:
        if self._gpu_binary_missing:
            return []
        now = time.monotonic()
        if (
            self._last_gpu_poll is not None
            and (now - self._last_gpu_poll) < self._gpu_poll_interval_sec
        ):
            return list(self._cached_gpus)
        try:
            process = await asyncio.create_subprocess_exec(
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except (FileNotFoundError, OSError):
            self._gpu_binary_missing = True
            if not self._gpu_unavailable_logged:
                logger.info("GPU metrics unavailable: nvidia-smi was not found")
                self._gpu_unavailable_logged = True
            return []
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout=1.5)
            if process.returncode != 0:
                if not self._gpu_unavailable_logged:
                    logger.warning("GPU metrics unavailable: nvidia-smi exited with %s", process.returncode)
                    self._gpu_unavailable_logged = True
                self._last_gpu_poll = now
                self._cached_gpus = []
                return []
            result = []
            for row in csv.reader(io.StringIO(output.decode(errors="replace"))):
                if len(row) != 4:
                    continue
                name, utilization, used, total = (value.strip() for value in row)
                result.append({
                    "name": name,
                    "utilization_percent": float(utilization),
                    "memory_used_mb": float(used),
                    "memory_total_mb": float(total),
                })
            self._last_gpu_poll = now
            self._cached_gpus = result
            return result
        except (TimeoutError, ValueError):
            if not self._gpu_unavailable_logged:
                logger.warning("nvidia-smi timed out or returned invalid metrics")
                self._gpu_unavailable_logged = True
            try:
                process.kill()
                await process.wait()
            except ProcessLookupError:
                pass
            return []
