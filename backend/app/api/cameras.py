from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import get_session
from app.infrastructure.mediamtx_client import MediaMTXError
from app.schemas.camera import CameraCreate, CameraOut, CameraUpdate
from app.services.camera_service import CameraNotFound, CameraService

router = APIRouter(prefix="/api/v1/cameras", tags=["cameras"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _service_error(exc: MediaMTXError) -> HTTPException:
    return HTTPException(status_code=502, detail=str(exc))


@router.get("", response_model=list[CameraOut])
async def list_cameras(session: SessionDep) -> list[CameraOut]:
    return await CameraService(session).list()


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
async def create_camera(payload: CameraCreate, session: SessionDep) -> CameraOut:
    try:
        return await CameraService(session).create(payload)
    except MediaMTXError as exc:
        raise _service_error(exc) from exc


@router.get("/{camera_id}", response_model=CameraOut)
async def get_camera(camera_id: int, session: SessionDep) -> CameraOut:
    try:
        return await CameraService(session).get(camera_id)
    except CameraNotFound as exc:
        raise HTTPException(status_code=404, detail="Camera not found") from exc


@router.patch("/{camera_id}", response_model=CameraOut)
async def update_camera(camera_id: int, payload: CameraUpdate, session: SessionDep) -> CameraOut:
    try:
        return await CameraService(session).update(camera_id, payload)
    except CameraNotFound as exc:
        raise HTTPException(status_code=404, detail="Camera not found") from exc
    except MediaMTXError as exc:
        raise _service_error(exc) from exc


@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_camera(camera_id: int, session: SessionDep) -> Response:
    try:
        await CameraService(session).delete(camera_id)
    except CameraNotFound as exc:
        raise HTTPException(status_code=404, detail="Camera not found") from exc
    except MediaMTXError as exc:
        raise _service_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)
