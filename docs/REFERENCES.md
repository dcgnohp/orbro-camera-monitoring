# References

All publicly verifiable libraries, protocol specifications, tools, and datasets used in designing, implementing, and validating `orbro-camera-monitoring` (Assignment B1):

| # | Tool / Library / Specification | Usage in Project | Official URL | Access Date |
|---:|---|---|---|---|
| 1 | **MediaMTX (`bluenviron/mediamtx` v1.22.1)** | RTSP ingestion, stream relay, WebRTC (WHEP), LL-HLS, and Control API v3 | https://github.com/bluenviron/mediamtx | 2026-12-05 |
| 2 | **MediaMTX Control API v3 Specification** | Dynamic camera path sync (`/v3/config/paths/*`, `/v3/paths/list`) | https://bluenviron.github.io/mediamtx/ | 2026-12-06 |
| 3 | **FastAPI** | Async Control Plane REST API and `/ws/telemetry` WebSocket endpoint | https://fastapi.tiangolo.com/ | 2026-12-05 |
| 4 | **SQLAlchemy 2.0 (AsyncIO + `asyncpg`)** | Async ORM for `cameras` and `camera_events` tables in PostgreSQL | https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html | 2026-12-06 |
| 5 | **Alembic** | Database schema migrations (`0001_camera_tables`, `0002_event_indexes`) | https://alembic.sqlalchemy.org/en/latest/ | 2026-12-06 |
| 6 | **PyAV (`av`)** | Packet-first RTSP probing (`av.open`, `container.demux`) for FPS and no-frame timeout detection | https://pyav.org/docs/stable/ | 2026-12-06 |
| 7 | **FFmpeg & FFprobe** | Local MP4-to-RTSP loop (`-re -stream_loop -1 -c:v copy`), clip probing, and substream pre-encoding | https://ffmpeg.org/documentation.html | 2026-12-05 |
| 8 | **PostgreSQL 16** | Persistent storage for camera configurations and incident/event history | https://www.postgresql.org/docs/16/ | 2026-12-06 |
| 9 | **Redis 7 & `redis-py`** | Runtime telemetry hash (`camera:runtimes`) and WebSocket Pub/Sub fan-out | https://redis.io/docs/latest/ | 2026-12-06 |
| 10 | **psutil** | Host/container CPU and RAM utilization telemetry | https://psutil.readthedocs.io/en/latest/ | 2026-12-07 |
| 11 | **NVIDIA System Management Interface (`nvidia-smi`)** | Live NVIDIA GTX 1650 GPU utilization and VRAM telemetry via Docker GPU override | https://developer.nvidia.com/system-management-interface | 2026-12-07 |
| 12 | **React 18, Vite 6, Tailwind CSS v4** | Web dashboard (Video Wall, Camera Registry, Events, SystemBar) | https://react.dev/ · https://vite.dev/ · https://tailwindcss.com/ | 2026-12-08 |
| 13 | **hls.js** | LL-HLS playback and automatic fallback for H.264 B-frame streams | https://github.com/video-dev/hls.js/ | 2026-12-08 |
| 14 | **WHEP (WebRTC-HTTP Egress Protocol — IETF Draft)** | WebRTC session negotiation (`POST /whep`) and teardown (`DELETE`) | https://datatracker.ietf.org/doc/draft-ietf-wish-whep/ | 2026-12-08 |
| 15 | **WebRTC `RTCPeerConnection.getStats()` (MDN)** | Client-side jitter-buffer delay (`jitterBufferDelay / jitterBufferEmittedCount`) | https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/getStats | 2026-12-08 |
| 16 | **Docker Compose v2** | Reproducible 7-service orchestration with GPU and benchmark overrides | https://docs.docker.com/compose/ | 2026-12-06 |
| 17 | **Shah-NVR (Initial Reference Codebase)** | Reviewed for MediaMTX v3 API & WHEP patterns before building a clean standalone B1 repository | Local reference workspace (`Shah-NVR`) | 2026-12-05 |
| 18 | **Supplied Video Dataset (`Video_BE.zip`)** | 17 MP4 sample clips under `Video_BE/b1_streaming/` provided with the assessment | Supplied with `[ORBRO Vina] Backend Engineer Test C (2026.11)` | 2026-12-06 |
