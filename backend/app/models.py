from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, func, true as sql_true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    from datetime import timezone

    return datetime.now(timezone.utc)


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    rtsp_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    sub_rtsp_url: Mapped[str | None] = mapped_column(String(1024))
    target_width: Mapped[int | None] = mapped_column(Integer)
    target_height: Mapped[int | None] = mapped_column(Integer)
    target_fps: Mapped[int] = mapped_column(Integer, default=25, server_default="25")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sql_true())
    no_frame_timeout_sec: Mapped[float] = mapped_column(Float, default=5.0, server_default="5")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    events: Mapped[list["CameraEvent"]] = relationship(
        back_populates="camera",
        cascade="all, delete-orphan",
    )


class CameraEvent(Base):
    __tablename__ = "camera_events"
    __table_args__ = (Index("ix_camera_events_camera_id_created_at", "camera_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    retry_attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now())

    camera: Mapped[Camera] = relationship(back_populates="events")
