from datetime import datetime

from pydantic import BaseModel, Field


class GpuMetrics(BaseModel):
    name: str
    utilization_percent: float
    memory_used_mb: float
    memory_total_mb: float


class SystemMetrics(BaseModel):
    timestamp: datetime
    cpu_percent: float
    cpu_count: int
    memory_percent: float
    memory_used_mb: float
    memory_total_mb: float
    platform: str
    gpus: list[GpuMetrics] = Field(default_factory=list)
