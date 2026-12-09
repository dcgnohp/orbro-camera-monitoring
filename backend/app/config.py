from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        extra="ignore",
    )

    app_name: str = "ORBRO Camera Monitoring"
    database_url: str = "postgresql+asyncpg://orbro:orbro@127.0.0.1:5432/orbro"
    redis_url: str = ""
    auto_create_tables: bool = False
    reset_db_on_startup: bool = False

    mediamtx_api_url: str = "http://127.0.0.1:9997"
    mediamtx_rtsp_base: str = "rtsp://127.0.0.1:8554"
    mediamtx_sync_enabled: bool = True
    mediamtx_api_timeout_sec: float = 5.0
    rtsp_rewrite_from: str = ""
    rtsp_rewrite_to: str = ""

    public_rtsp_base: str = "rtsp://127.0.0.1:8554"
    public_hls_base: str = "http://127.0.0.1:8888"
    public_webrtc_base: str = "http://127.0.0.1:8889"

    status_poller_enabled: bool = True
    status_poll_interval_sec: float = 2.0
    telemetry_enabled: bool = True
    telemetry_interval_sec: float = 1.0
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    reconnect_base_sec: float = 1.0
    reconnect_max_backoff_sec: float = 30.0
    reconnect_max_consecutive: int = 10
    no_frame_timeout_sec: float = 5.0
    health_monitor_prefer_sub: bool = False
    health_monitor_max_concurrent_opens: int = 4
    mediamtx_paths_cache_ttl_sec: float = 1.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
