from typing import Annotated

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_session
from app.infrastructure.redis_store import TELEMETRY_CHANNEL, store
from app.models.camera_event import CameraEvent
from app.schemas.camera import EventPage
from app.schemas.system import SystemMetrics
from app.services.telemetry_service import telemetry_service

router = APIRouter(tags=["telemetry"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/api/v1/events", response_model=EventPage)
async def list_events(
    session: SessionDep,
    camera_id: int | None = None,
    severity: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> EventPage:
    filters = []
    if camera_id is not None:
        filters.append(CameraEvent.camera_id == camera_id)
    if severity is not None:
        filters.append(CameraEvent.severity == severity)
    total = await session.scalar(select(func.count(CameraEvent.id)).where(*filters)) or 0
    items = list((await session.scalars(
        select(CameraEvent).where(*filters).order_by(CameraEvent.created_at.desc(), CameraEvent.id.desc()).limit(limit).offset(offset)
    )).all())
    return EventPage(total=total, items=items)


@router.get("/api/v1/metrics/system", response_model=SystemMetrics)
async def system_metrics() -> SystemMetrics:
    cached = await store.get_system()
    if cached:
        return SystemMetrics.model_validate(cached)
    return await telemetry_service.collector.collect()


@router.websocket("/ws/telemetry")
async def telemetry_socket(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        await websocket.send_json(await telemetry_service.get_latest_snapshot())
        async for message in store.subscribe(TELEMETRY_CHANNEL):
            await websocket.send_json(message)
    except WebSocketDisconnect:
        return

