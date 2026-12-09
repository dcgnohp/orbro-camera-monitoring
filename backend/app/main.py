from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.cameras import router as cameras_router
from app.api.telemetry import router as telemetry_router
from app.config import get_settings
from app.infrastructure.database import engine
from app.infrastructure.mediamtx_client import mtx
from app.infrastructure.redis_store import store
from app.services.stream_manager import stream_manager
from app.services.telemetry_service import telemetry_service

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await store.connect()
    await stream_manager.start()
    await telemetry_service.start()
    try:
        yield
    finally:
        await telemetry_service.stop()
        await stream_manager.stop()
        await mtx.aclose()
        await store.close()
        await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(cameras_router)
app.include_router(telemetry_router)


@app.get("/healthz", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
