from pydantic import BaseModel


class GpuMetrics(BaseModel):
    name: str
    utilization_percent: float
    memory_used_mb: float
    memory_total_mb: float


class SystemMetrics(BaseModel):
    cpu_percent: float
    cpu_count: int | None
    memory_percent: float
    memory_used_mb: float
    memory_total_mb: float
    platform: str
    gpus: list[GpuMetrics]
