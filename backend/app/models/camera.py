from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, true as sql_true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, utcnow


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
        "CameraEvent",
        back_populates="camera",
        cascade="all, delete-orphan",
    )
