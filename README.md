# ORBRO Camera Monitoring — Assignment B1

Multi-camera RTSP management, live video streaming, and real-time health monitoring platform built with **FastAPI**, **MediaMTX**, **FFmpeg**, **PyAV**, **PostgreSQL**, **Redis**, and **React (TypeScript)**, packaged with **Docker Compose**.

## Submission Documents

- **Technical Report (≤ 2 A4 pages):** [`docs/TECHNICAL_REPORT.md`](docs/TECHNICAL_REPORT.md)
- **Benchmark & Before-vs-After Optimization Report:** [`docs/BENCHMARK_AND_OPTIMIZATION.md`](docs/BENCHMARK_AND_OPTIMIZATION.md) (raw evidence in `tests/logs/`)
- **System Design & Architecture Specification:** [`docs/system_design_plan.md`](docs/system_design_plan.md)
- **Code Review & Optimization Checklist:** [`docs/CODE_REVIEW_CHECKLIST.md`](docs/CODE_REVIEW_CHECKLIST.md)
- **AI Usage Log (6 conversations):** [`docs/logs/AI_USAGE_LOG.md`](docs/logs/AI_USAGE_LOG.md)
- **AI Retrospective (300–500 words):** [`docs/logs/AI_RETROSPECTIVE.md`](docs/logs/AI_RETROSPECTIVE.md)
- **References:** [`docs/REFERENCES.md`](docs/REFERENCES.md)

---

## Dashboard Preview

### Live Video Wall (`2×2`–`6×6` Grid, Per-Tile FPS Limiter, WebRTC + LL-HLS, Live CPU/RAM/GPU)

![Live Video Wall](docs/images/live-wall.png)

### Camera Registry & Dynamic Configuration (CRUD + Hot-Reload + Real-Time Alerts)

![Camera Registry](docs/images/camera-registry.png)

### Incident & Event Log (State Transitions, Retry Tracking & Real-Time Toast Alerts)

![Events Log](docs/images/events-log.png)

---

## Requirements & Verified Environment

- **Docker Desktop** with Docker Compose v2
- **Input video clips** placed under `Video_BE/b1_streaming/`
- **Verified host environment:** Windows 11, Intel Core i3-9100F (4C/4T, 3.60 GHz), 7.94 GB RAM (~3.88 GiB WSL2), NVIDIA GeForce GTX 1650 (4096 MB VRAM), Docker 29.10.1 / Compose v5.8.1

---

## Quick Start (All 7 Services)

From the repository root:

```bash
docker compose up --build -d
```

With an **NVIDIA GPU** (enables live GPU utilization & VRAM telemetry in the backend):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build -d
```

Check running services:

```bash
docker compose ps
```

### Access URLs

| Service | URL | Purpose |
|---|---|---|
| **Web Dashboard (React)** | http://localhost:5173 | Live Wall (`1×1`–`6×6`), per-tile FPS limiter, Camera CRUD, Events, CPU/RAM/GPU |
| **Backend OpenAPI (Swagger)** | http://localhost:8000/docs | Interactive FastAPI REST API documentation |
| **Backend Liveness** | http://localhost:8000/healthz | Returns `{"status":"ok"}` |
| **MediaMTX Core** | RTSP `:8554` · HLS `:8888` · WebRTC `:8889` | Media relay & Control API (`:9997`, local only) |
| **MediaMTX Source Simulator** | RTSP `:8654` | Loops `Video_BE/b1_streaming/*.mp4` via `-c:v copy` |

Default simulator RTSP endpoints (`sim-1-main` to `sim-4-main`):
- `rtsp://127.0.0.1:8654/sim-1-main` (`sofa.mp4`)
- `rtsp://127.0.0.1:8654/sim-2-main` (`slip.mp4`)
- `rtsp://127.0.0.1:8654/sim-3-main` (`office.mp4`)
- `rtsp://127.0.0.1:8654/sim-4-main` (`lpr.mp4`)

---

## Repository Structure

```text
orbro-camera-monitoring/
├── backend/                   FastAPI REST/WS API, StreamManager, PyAV HealthMonitor, MetricsCollector, Alembic, pytest
├── frontend/                  React 18 + TypeScript + Vite + Tailwind CSS v4 + hls.js + WHEP client
├── mediamtx/                  MediaMTX core (mediamtx.yml) & source simulator (mediamtx-src.yml) configs
├── simulator/                 FFmpeg RTSP loop publisher (supports 4..32 channels + main/sub)
├── scripts/                   Functional verification, seeding, substream prep, benchmark, and fault injection scripts
├── Video_BE/b1_streaming/     Supplied MP4 inputs (pre-encoded substreams stored in Video_BE/b1_substreams/)
├── docs/                      TECHNICAL_REPORT.md, BENCHMARK_AND_OPTIMIZATION.md, system_design_plan.md, REFERENCES.md
│   ├── images/                Dashboard preview screenshots (live-wall.png, camera-registry.png, events-log.png)
│   └── logs/                  AI_USAGE_LOG.md, AI_RETROSPECTIVE.md
├── tests/logs/                BENCHMARK_REPORT.md and functional JSON evidence logs
├── docker-compose.yml         Base 7-service stack
├── docker-compose.gpu.yml     Optional NVIDIA GPU telemetry override
└── docker-compose.bench.yml   Optional 4..32 channel + substream override
```

---

## API Quick Reference

| Operation | Endpoint |
|---|---|
| List / Register cameras | `GET /api/v1/cameras`, `POST /api/v1/cameras` |
| Read / Hot-reload Update / Delete | `GET / PATCH / DELETE /api/v1/cameras/{id}` |
| Per-camera runtime status | `GET /api/v1/cameras/{id}/status` |
| Trigger manual reconnect | `POST /api/v1/cameras/{id}/reconnect` |
| Incident / event history | `GET /api/v1/events?camera_id=&severity=&limit=50&offset=0` |
| Host CPU / RAM / GPU metrics | `GET /api/v1/metrics/system` |
| Real-time telemetry & alerts | `WS /ws/telemetry` |

Example camera registration payload (`POST /api/v1/cameras`):

```json
{
  "name": "Camera 01",
  "rtsp_url": "rtsp://127.0.0.1:8654/sim-1-main",
  "sub_rtsp_url": "rtsp://127.0.0.1:8654/sim-1-sub",
  "target_width": 1280,
  "target_height": 720,
  "target_fps": 25,
  "no_frame_timeout_sec": 5.0,
  "enabled": true
}
```

---

## Acceptance Criteria & Verification Scenarios

A reviewer can consider the system **PASS** when all 8 functional scenarios below succeed against the running stack:

| ID | Feature / Scenario | How to Verify | Pass Criteria |
|---|---|---|---|
| **AC-01** | **Local RTSP Loop Ingest** | Start stack (`docker compose up -d`) and register `rtsp://127.0.0.1:8654/sim-1-main` via `POST /api/v1/cameras` | HTTP `201`; camera transitions to `CONNECTED` within 5s with `received_fps > 0` and MediaMTX path `cam-{id}-main` ready |
| **AC-02** | **Camera CRUD & Hot-Reload (Bonus)** | Create, list, update (`PATCH` RTSP URL / `enabled` / `target_fps`), and delete a camera via UI or Swagger (`/docs`), or run `python scripts/verify_substream_and_hot_reload.py` | DB and MediaMTX paths stay in sync; updating `rtsp_url` applies to the live stream within `< 3s` without restarting backend; renaming does not reset monitor uptime |
| **AC-03** | **Multi-Camera Web Video Wall (≥4 / 16 / 32)** | Seed 4+ cameras (`python scripts/seed_cameras.py --count 4 --with-sub`), open `http://localhost:5173`, switch `1×1`, `2×2`, `3×3`, `4×4`, `6×6` and pagination | ≥4 live video tiles decode simultaneously (`readyState === 4`); `4×4`/`6×6` automatically select `sub` stream when available; expanding to `1×1` switches to `main` |
| **AC-04** | **Per-Tile Grid FPS Limiter** | Change one tile's FPS dropdown to `1 FPS`, `5 FPS`, or `Pause (0)` while leaving adjacent tiles on `Auto FPS` | Selected tile switches to `<canvas>` rendering at target rate (`~1.0 fps` / paused `0 fps`) without slowing down other tiles |
| **AC-05** | **Health Monitoring, Backoff & Auto-Reconnect** | Stop simulator (`docker compose stop simulator`), wait ~5–10s, then restart (`docker compose start simulator`), or run `python scripts/run_fault_injection.py` | Affected cameras transition `CONNECTED → RECONNECTING` within `no_frame_timeout_sec`, increment `reconnect_count`, persist events to `/api/v1/events`, push WS alerts, and recover to `CONNECTED` (`consecutive_retries = 0`) with `uptime_seconds` ticking |
| **AC-06** | **Host Resource Telemetry (CPU / RAM / GPU)** | Inspect top `SystemBar` in UI or `GET /api/v1/metrics/system` | Live CPU %, RAM MB/%, and NVIDIA GPU % + VRAM MB (when run with `docker-compose.gpu.yml`) update every ~1s via `/ws/telemetry` |
| **AC-07** | **Resource Leak & Redis Failover Resilience** | Run `python scripts/run_fault_injection.py --batch-count 4 --soak-sec 30 --reconnect-loops 10` | `FI-03`: backend file descriptor delta `<= 2` (measured `0`) and stable RAM; `FI-04`: stopping `redis` keeps REST (`200`) and WS (`telemetry_snapshot`) working via in-memory fallback and auto-reconnects when Redis restarts |
| **AC-08** | **Automated Offline Unit Tests & Build** | Run backend `pytest` + frontend `npm test && npm run build` (commands below) | Backend: **25/25** tests pass; Frontend: **8/8** tests pass and `tsc -b && vite build` exits `0` |

---

## Verification, Demo & Benchmark Commands

### 1. Offline Unit Tests & Production Build

```powershell
# Backend (25 unit & API tests)
cd backend
pip install -r requirements-dev.txt
python -m pytest -m "not integration" -q

# Frontend (8 unit tests + TypeScript check + Vite production build)
cd ..
docker compose run --rm frontend sh -c "npm test && npm run build"
```

### 2. Pre-encode Substreams & Run Dual-Stream Demo (`main` + `sub`)

```powershell
# Inspect clips with ffprobe and pre-encode 640x360 @ 10 FPS baseline substreams once
New-Item -ItemType Directory -Force Video_BE\b1_substreams, tests\logs | Out-Null
docker run --rm --entrypoint python `
  -v "${PWD}\Video_BE\b1_streaming:/videos:ro" `
  -v "${PWD}\Video_BE\b1_substreams:/videos_sub" `
  -v "${PWD}\scripts:/scripts:ro" `
  -v "${PWD}\tests\logs:/tests_logs" `
  orbro-camera-monitoring-simulator /scripts/prepare_substreams.py

# Start stack with substreams enabled (SIMULATOR_COUNT = 4, 8, 16, or 32)
$env:SIMULATOR_COUNT = "4"
$env:SIMULATOR_ENABLE_SUB = "true"
docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.bench.yml up -d --build

# Seed demo cameras with substreams and open http://localhost:5173
python scripts/seed_cameras.py --count 4 --with-sub
```

### 3. Live Integration, Multi-Tier Benchmarks & Fault Injection

```powershell
# Backend live integration (disconnect/recovery, events, WebSocket, GPU)
cd backend
$env:RUN_LIVE_INTEGRATION = "1"
python -m pytest -q -m integration tests/test_camera_monitoring_integration.py
cd ..

# Substream routing & active-stream hot-reload verification
python scripts/verify_substream_and_hot_reload.py

# Multi-tier load benchmark (4, 8, 16-main, 16-sub, 32 channels)
python scripts/run_benchmarks.py --duration 45 --suffix=-after

# Fault injection suite (single fault, batch backoff, 10x reconnect FD/RAM soak, live Redis failover)
python scripts/run_fault_injection.py --batch-count 4 --soak-sec 30 --reconnect-loops 10
```

> **High-density tip (32–80+ channels):** Set `HEALTH_MONITOR_PREFER_SUB=true` in the backend environment so PyAV health probes read the low-bitrate substream (`~350 kbps`) instead of pulling 32+ full-bitrate `1080p` TCP streams simultaneously.

All benchmark and test evidence files are saved under `tests/logs/`.

---

## Stop & Reset

```bash
docker compose down        # stop containers, preserve PostgreSQL data
docker compose down -v     # stop containers and remove local PostgreSQL volume
```
