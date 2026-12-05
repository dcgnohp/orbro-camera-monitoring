from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _check_rtsp(value: str) -> str:
    if not value.startswith(("rtsp://", "rtsps://")):
        raise ValueError("URL must start with rtsp:// or rtsps://")
    return value


class CameraCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    rtsp_url: str = Field(min_length=1, max_length=1024)
    sub_rtsp_url: str | None = Field(default=None, max_length=1024)
    target_width: int | None = Field(default=None, ge=16, le=7680)
    target_height: int | None = Field(default=None, ge=16, le=4320)
    target_fps: int = Field(default=25, ge=1, le=60)
    enabled: bool = True
    no_frame_timeout_sec: float = Field(default=5.0, gt=0, le=120)

    @field_validator("rtsp_url")
    @classmethod
    def validate_rtsp(cls, value: str) -> str:
        return _check_rtsp(value.strip())

    @field_validator("sub_rtsp_url")
    @classmethod
    def validate_sub(cls, value: str | None) -> str | None:
        cleaned = _clean_optional(value)
        if cleaned is None:
            return None
        return _check_rtsp(cleaned)


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    rtsp_url: str | None = Field(default=None, min_length=1, max_length=1024)
    sub_rtsp_url: str | None = Field(default=None, max_length=1024)
    target_width: int | None = Field(default=None, ge=16, le=7680)
    target_height: int | None = Field(default=None, ge=16, le=4320)
    target_fps: int | None = Field(default=None, ge=1, le=60)
    enabled: bool | None = None
    no_frame_timeout_sec: float | None = Field(default=None, gt=0, le=120)

    @field_validator("rtsp_url")
    @classmethod
    def validate_rtsp(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _check_rtsp(value.strip())

    @field_validator("sub_rtsp_url")
    @classmethod
    def validate_sub(cls, value: str | None) -> str | None:
        cleaned = _clean_optional(value)
        if cleaned is None:
            return None
        return _check_rtsp(cleaned)


class PlaybackUrls(BaseModel):
    rtsp: str
    hls: str
    webrtc: str


class CameraRuntime(BaseModel):
    camera_id: int
    status: str
    source_fps: float | None = None
    received_fps: float | None = None
    latency_ms: float | None = None
    reconnect_count: int = 0
    consecutive_retries: int = 0
    uptime_seconds: float = 0
    last_connected_at: datetime | None = None
    last_disconnected_at: datetime | None = None
    last_frame_at: datetime | None = None
    last_error: str | None = None
    mediamtx_ready: bool | None = None
    bytes_received: int | None = None


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    rtsp_url: str
    sub_rtsp_url: str | None
    target_width: int | None
    target_height: int | None
    target_fps: int
    enabled: bool
    no_frame_timeout_sec: float
    created_at: datetime
    updated_at: datetime
    main: PlaybackUrls
    sub: PlaybackUrls | None
    runtime: CameraRuntime


class CameraEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: int
    event_type: str
    severity: str
    message: str
    retry_attempt: int
    created_at: datetime


class EventPage(BaseModel):
    total: int
    items: list[CameraEventOut]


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
