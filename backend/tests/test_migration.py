import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.config import get_settings


def test_initial_migration_creates_camera_tables(tmp_path, monkeypatch):
    database = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database.as_posix()}")
    get_settings.cache_clear()
    try:
        backend_root = Path(__file__).resolve().parents[1]
        config = Config(str(backend_root / "alembic.ini"))
        command.upgrade(config, "head")
    finally:
        get_settings.cache_clear()

    with sqlite3.connect(database) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"cameras", "camera_events", "alembic_version"} <= tables
        camera_columns = {row[1] for row in connection.execute("PRAGMA table_info(cameras)")}
        assert {"id", "name", "rtsp_url", "target_fps", "enabled"} <= camera_columns
        event_foreign_keys = list(connection.execute("PRAGMA foreign_key_list(camera_events)"))
        assert any(row[2] == "cameras" and row[6].upper() == "CASCADE" for row in event_foreign_keys)
