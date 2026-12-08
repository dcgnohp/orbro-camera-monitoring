# ORBRO Camera Monitoring — B1

Local B1 foundation: four looping MP4-to-RTSP sources, FastAPI camera CRUD, PostgreSQL persistence, and dynamic MediaMTX path registration.

## Requirements

- Docker Desktop with Docker Compose v2
- The supplied clips under `Video_BE/b1_streaming/`

## Start

From the repository root:

```bash
docker compose up --build
```

This starts PostgreSQL, Redis, two MediaMTX instances, four FFmpeg publishers, and the backend. The first startup builds the images and applies the Alembic migration. API docs: <http://localhost:8000/docs>. Liveness: <http://localhost:8000/healthz>.

For an NVIDIA GPU, enable Docker's NVIDIA runtime for the backend with the Compose override:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d
docker compose exec backend nvidia-smi
```

The override exposes GPU telemetry tools to the backend. The base Compose file remains usable on machines without an NVIDIA GPU. Set `EXPECT_NVIDIA_GPU=1` when running the Day 3–4 integration test through this override.

The publishers loop these files by default:

| Camera | File | Local RTSP URL |
|---|---|---|
| 1 | `sofa.mp4` | `rtsp://127.0.0.1:8654/sim-1-main` |
| 2 | `slip.mp4` | `rtsp://127.0.0.1:8654/sim-2-main` |
| 3 | `office.mp4` | `rtsp://127.0.0.1:8654/sim-3-main` |
| 4 | `lpr.mp4` | `rtsp://127.0.0.1:8654/sim-4-main` |

The publisher service can be stopped and restarted independently:

```bash
docker compose stop simulator
docker compose start simulator
```

## Register a demo camera

```bash
curl -X POST http://localhost:8000/api/v1/cameras \
  -H "Content-Type: application/json" \
  -d '{"name":"Demo 1","rtsp_url":"rtsp://127.0.0.1:8654/sim-1-main"}'
```

Inside Compose, the backend rewrites `127.0.0.1:8654` to `mediamtx-src:8554` before registering the source with the core MediaMTX. The response contains RTSP, HLS, and WebRTC playback URLs. The backend monitors enabled cameras and reports their connection state and observed packet FPS. This repository still has no browser UI.

## API quick reference

| Operation | Request |
|---|---|
| List | `GET /api/v1/cameras` |
| Create | `POST /api/v1/cameras` |
| Read | `GET /api/v1/cameras/{id}` |
| Update | `PATCH /api/v1/cameras/{id}` |
| Delete | `DELETE /api/v1/cameras/{id}` |
| Camera status | `GET /api/v1/cameras/{id}/status` |
| Restart monitor | `POST /api/v1/cameras/{id}/reconnect` |
| Events | `GET /api/v1/events?camera_id={id}&severity=critical&limit=50&offset=0` |
| System metrics | `GET /api/v1/metrics/system` |
| Live telemetry | `WS /ws/telemetry` |

Camera create body example:

```json
{
  "name": "Office",
  "rtsp_url": "rtsp://127.0.0.1:8654/sim-3-main",
  "target_fps": 25,
  "enabled": true
}
```

`target_fps`, `target_width`, and `target_height` are persisted settings only. They do not modify or transcode the input stream in this phase.

## Local backend development

For host-based development, start only the dependencies in one PowerShell window:

```powershell
docker compose up -d postgres redis mediamtx mediamtx-src
$env:VIDEO_DIR = "Video_BE/b1_streaming"
$env:SIMULATOR_RTSP_BASE = "rtsp://127.0.0.1:8654"
python simulator/loop_rtsp.py
```

Then start the API from a second window. Use Python 3.12:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DATABASE_URL = "postgresql+asyncpg://orbro:orbro@127.0.0.1:5432/orbro"
$env:MEDIAMTX_API_URL = "http://127.0.0.1:9997"
alembic upgrade head
uvicorn app.main:app --reload
```

The RTSP rewrite environment variables should be empty when the API runs on the host and the source URL points to `127.0.0.1:8654`. Compose sets the container-specific rewrite automatically. Stop the simulator with Ctrl+C; stop its dependencies with `docker compose down` from the repository root.

## Day 1–2 acceptance tests

Run the offline unit/API suite from the repository root. It uses an isolated in-memory SQLite database and mocks MediaMTX, so it does not touch the Compose database or require running containers:

```powershell
cd backend
pip install -r requirements-dev.txt
python -m pytest -m "not integration" -q
```

For the end-to-end check against the four looped RTSP publishers, start the stack in another terminal with `docker compose up --build`, then run:

```powershell
cd backend
$env:RUN_LIVE_INTEGRATION = "1"
python -m pytest -m integration -q
```

The live test checks all six Compose services, validates all four simulator publishers and a full `sofa.mp4` loop, exercises camera CRUD against PostgreSQL and MediaMTX, checks that PATCH changes the configured source and DELETE removes its path, and saves request/response evidence. It skips by default so the offline suite remains safe to run at any time. See `docs/system_design_plan.md` for the item-by-item acceptance checklist.

## Day 3–4 acceptance tests

The offline suite includes unit/API tests for stream manager lifecycle, runtime storage fallback, metrics parsing, and camera status/events/metrics endpoints:

```powershell
cd backend
python -m pytest -q
```

With the Compose stack running, exercise disconnect/recovery, persisted events, WebSocket alerts, and system metrics:

```powershell
cd backend
$env:RUN_LIVE_INTEGRATION = "1"
$env:EXPECT_NVIDIA_GPU = "1"
python -m pytest -q -m integration tests/test_camera_monitoring_integration.py
```

The integration test always starts the simulator again and removes its temporary cameras. It writes the latest measured run to `docs/evidence/camera-monitoring-live-results.json`. GPU metrics are reported only when `nvidia-smi` is available; `latency_ms` remains `null` because the current stream does not provide a synchronized capture timestamp.

## Main structure

```text
backend/app/api/           HTTP endpoints
backend/app/services/      use cases and business orchestration
backend/app/schemas/       request/response DTOs and validation
backend/app/models/        SQLAlchemy tables
backend/app/infrastructure/DB, Redis and MediaMTX adapters
backend/app/utils/         stream path and URL helpers
backend/alembic/           database migration setup
simulator/                 FFmpeg RTSP loop publisher
mediamtx/                  source and core server configuration
Video_BE/b1_streaming/     supplied video inputs
docs/system_design_plan.md design decisions and completion checklist
```

## Stop and reset local data

```bash
docker compose down
```

To remove the local PostgreSQL volume as well, run `docker compose down -v`. This deletes the saved demo database.

## Current limitations

- No frontend/video wall or 4/8/16/32-channel benchmark yet. Day 3 acceptance is complete. Day 4 still needs Redis outage in Compose and multi-client WebSocket checks; see `docs/system_design_plan.md`.
- Compose uses local demo credentials and exposes MediaMTX's unauthenticated Control API; keep the stack on a trusted local machine/network.
- See [docs/system_design_plan.md](docs/system_design_plan.md) for the Day 4 follow-up checks and later phases.
