# Technical Report — ORBRO Vina Backend Engineer Test C (Assignment B1)

**Selected Assignment:** B1 — Camera Management & Video Streaming System (`orbro-camera-monitoring`)  
**Date:** 2026-12-10

---

## 1. Problem Analysis & Core Architectural Principles

Monitoring 4 to 32+ live RTSP cameras in a web browser introduces four fundamental engineering challenges:
1. **Media relay bottleneck:** Decoding and relaying video directly inside a Python web server rapidly saturates CPU and the Python GIL as channels or viewers grow.
2. **Relay-layer blind spots:** A pure media router (MediaMTX) reports path readiness and `bytesReceived`, but cannot detect frozen RTSP streams (socket open, zero new frames) or measure observed packet FPS.
3. **Browser decode overload on large grids:** Sample clips in `Video_BE/b1_streaming/` are high-bitrate `1080p30` / `720p60` (`2.4–20.8 Mbps`). Rendering 16–32 raw main streams directly in a browser overwhelms client hardware decoders.
4. **Operational resilience & reproducibility:** The system must detect disconnects and stalled streams, recover via jittered exponential backoff without FD/memory leaks, and reproduce via `docker compose up --build`.

---

## 2. System Architecture Diagram

The architecture strictly separates the **Control/Monitoring Plane** (FastAPI Modular Monolith) from the **Media Plane** (MediaMTX + FFmpeg Simulator):

```mermaid
flowchart TB
    subgraph Sim["Camera Simulator (Video_BE.zip)"]
        VID["main.mp4 + pre-encoded sub.mp4 (640x360@10fps)"]
        FF["FFmpeg loop (-re -stream_loop -1 -c:v copy)"]
        MTX_SRC["Source RTSP Server (:8654)\n/sim-N-main & /sim-N-sub"]
        VID --> FF --> MTX_SRC
    end

    subgraph Media["Media Plane"]
        MTX["MediaMTX Core\nRTSP :8554 | HLS :8888 | WebRTC :8889 | API :9997\ncam-{id}-main & cam-{id}-sub"]
    end

    subgraph Control["Backend — FastAPI Modular Monolith (:8000)"]
        API["Camera & Config API\n(/api/v1/cameras, /events, /metrics)"]
        SM["Stream Manager\n(MediaMTX API v3 sync main+sub + Hot Reload)"]
        HM["PyAV Health Monitor Worker\n(Demux packet PTS -> FPS, Timeout, Backoff+Jitter)"]
        MC["System Metrics Collector\n(psutil CPU/RAM + nvidia-smi GPU)"]
        WSM["WebSocket Manager\n(/ws/telemetry)"]
    end

    subgraph Storage["Persistence & Runtime State"]
        PG[("PostgreSQL 16\ncameras, camera_events")]
        RD[("Redis 7 / In-Memory Fallback\ncamera:runtimes Hash, Pub/Sub")]
    end

    subgraph Client["Frontend — React + TypeScript (:5173)"]
        UI_WALL["Video Wall Grid (4x4 default, 6x6 option, Paging)\nSub in Grid / Main on Zoom + Per-Tile FPS Limiter"]
        UI_CRUD["Camera Management\nCRUD + Dynamic Config (main/sub URL, res, FPS)"]
        UI_MON["System & Alert Monitor\nCPU/GPU/RAM + Incident Log"]
    end

    MTX_SRC -->|"RTSP pull (main & sub)"| MTX
    SM -->|"POST/PATCH/DELETE paths"| MTX
    MTX -->|"Internal RTSP packet stream"| HM
    API --> SM
    API --> PG
    HM --> RD
    HM -->|"Log incidents"| PG
    MC --> RD
    RD --> WSM
    WSM -->|"Realtime status, FPS, delay, alerts, CPU/GPU/RAM"| Client
    API <-->|"REST CRUD + Dynamic Config"| Client
    MTX -->|"WebRTC WHEP / LL-HLS"| UI_WALL
```

---

## 3. Finalized Tech Stack

| Component | Technology | Specific Role | Implementation Notes |
|---|---|---|---|
| **Backend API** | Python 3.12 + FastAPI + Uvicorn | REST CRUD, lifecycle, WebSocket `/ws/telemetry` | Async modular monolith |
| **ORM & Migrations** | SQLAlchemy 2.0 (`asyncpg`) + Alembic | `cameras` and indexed `camera_events` tables | `0001_camera_tables`, `0002_event_indexes` |
| **Media Server** | MediaMTX (`bluenviron/mediamtx:1.22.1`) | RTSP ingest, relay, WebRTC (WHEP), LL-HLS | Isolated container; Control API v3 (`:9997`) |
| **Video Simulator** | FFmpeg (`-c:v copy`) | Loops `Video_BE.zip` clips into `:8654` | Zero live transcoding overhead |
| **Stream Monitoring** | PyAV (`av`) packet-first worker | Demux packet PTS/timestamps -> FPS, timeout, reconnect | In-thread 5s window; `ffprobe` for initial inspection only |
| **System Metrics** | `psutil` + `nvidia-smi` | Live host CPU %, RAM %, NVIDIA GPU %, VRAM | 3s GPU poll cache; graceful CPU-only fallback |
| **Runtime Store** | Redis 7 (optional / auto-fallback) | Single Hash (`camera:runtimes`) + single Pub/Sub relay | Auto-fallback to in-memory & periodic reconnect |
| **Database** | PostgreSQL 16 | Camera config & state-transition event log | No per-second FPS writes to DB |
| **Frontend** | React 18 + TypeScript + Vite + Tailwind | Video Wall (`1×1`–`6×6`), per-tile FPS, CRUD, Events | WebRTC WHEP + automatic `hls.js` LL-HLS fallback |
| **Packaging** | Docker Compose v2 | One-command reproducible 7-service stack | Optional `gpu` and `bench` compose overrides |

---

## 4. State Machine & Health Monitoring Mechanism

### 4.1. Camera Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> DISCONNECTED : Camera created (enabled=false) / stopped
    [*] --> CONNECTING : Camera enabled / StreamManager adds path
    CONNECTING --> CONNECTED : First valid video packet received
    CONNECTING --> RECONNECTING : Connect error or no-frame timeout
    CONNECTED --> RECONNECTING : Stream dropped OR No-frame timeout (> 5s)
    RECONNECTING --> CONNECTED : Retry succeeded (consecutive_retries = 0)
    RECONNECTING --> DISCONNECTED : Max consecutive retries exceeded (keeps 30s self-heal probe)
    DISCONNECTED --> CONNECTED : Slow self-heal probe succeeded
    DISCONNECTED --> CONNECTING : Manual /reconnect OR PATCH config update
```

- Both **`reconnect_count`** (cumulative history across outages) and **`consecutive_retries`** (current outage counter, reset to `0` on `CONNECTED`) are maintained. After `MAX_CONSECUTIVE_RETRIES` (`10`), status transitions to `DISCONNECTED` and records a critical event while continuing slow `30s` recovery probes so the camera self-heals automatically once back online.

### 4.2. Exponential Backoff + Full Jitter

Wait delay before retry attempt $k$ ($k = 1, 2, \dots$, implemented in `backend/app/services/backoff.py`):

$$\text{delay} = \min(\text{MAX\_BACKOFF}, \text{BASE} \times 2^{k-1}) \times \text{random}(0.7, 1.3)$$

- `BASE = 1.0s`, `MAX_BACKOFF = 30.0s`, `MAX_CONSECUTIVE_RETRIES = 10` (configurable via `.env`).
- Jitter spreads retry attempts across time to prevent a **Thundering Herd** storm when 32+ cameras lose connectivity simultaneously.

| Retry $k$ | Capped Base Delay | Jittered Delay Range (`× random(0.7, 1.3)`) |
|---:|---:|---:|
| 1 | `1.0 s` | `0.70 s – 1.30 s` |
| 2 | `2.0 s` | `1.40 s – 2.60 s` |
| 3 | `4.0 s` | `2.80 s – 5.20 s` |
| 4 | `8.0 s` | `5.60 s – 10.40 s` |
| 5 | `16.0 s` | `11.20 s – 20.80 s` |
| 6–10 | `30.0 s` | `21.00 s – 39.00 s` |

### 4.3. Fault Detection & Concurrency Controls

1. **Connection Loss:** MediaMTX path reports `ready == false` or PyAV encounters EOF / socket failure.
2. **Stream Freeze / Hung Decoder:** Path remains `ready == true` but `now - last_frame_at > no_frame_timeout_sec` (default `5.0s`), triggering a `NO_FRAME_TIMEOUT` DB event, container teardown, and reconnect.
3. **Memory Growth Prevention:** Bounded `asyncio.Queue(maxsize=32)` drops stale samples instead of buffering unbounded frames in RAM; `with container:` guarantees PyAV/FFmpeg native memory and file-descriptor teardown before every retry; deleted cameras remove their per-camera `asyncio.Lock` entries.
4. **Concurrency & Storm Protection:** Each camera runs in an isolated `asyncio.Task` + per-camera `asyncio.Lock`. The PyAV thread aggregates packet timestamps in-thread (emitting `0.5s` summaries, cutting event-loop wakeups ~30×), bounds concurrent `av.open()` handshakes with `Semaphore(4)` and low-latency probe options (`probesize=65536`, `analyzeduration=500000`, `fflags=nobuffer`), shares a 1s cached `GET /v3/paths/list` call, and optionally probes the substream via `HEALTH_MONITOR_PREFER_SUB=true`.

---

## 5. Data Separation, Per-Tile Grid FPS & Dual-Stream Design

- **Control API & Real-Time Surface:** `GET/POST/PATCH/DELETE /api/v1/cameras` (CRUD + dynamic hot-reload), `GET /api/v1/cameras/{id}/status`, `POST /api/v1/cameras/{id}/reconnect`, `GET /api/v1/events`, `GET /api/v1/metrics/system`, and `WS /ws/telemetry`.
- **PostgreSQL vs Redis:** PostgreSQL stores durable `cameras` configuration (`rtsp_url`, `sub_rtsp_url`, `target_width/height/fps`, `no_frame_timeout_sec`, `enabled`) and state-transition `camera_events` (indexed on `(camera_id, created_at)`, `(created_at, id)`, and `(severity, created_at)`). High-frequency 1s telemetry lives in a single Redis Hash (`camera:runtimes`) and fans out via one shared Redis Pub/Sub relay to all WebSocket clients.
- **Per-Tile Grid FPS Limiter:** Selecting `30 / 25 / 15 / 10 / 5 / 1 / Pause` switches the tile to a display-scaled `<canvas>` driven by `requestAnimationFrame` whenever $\Delta t \ge 1000 / \text{grid\_fps}$ ms (reducing UI/canvas render cost without disconnecting the stream).
- **Real Dual-Stream (`main` / `sub`):** `scripts/prepare_substreams.py` pre-encodes `640×360 @ 10 FPS` H.264 Baseline substreams (`-bf 0`, `~350 kbps`, **30×–60×** bitrate reduction). `4×4` / `6×6` grids automatically pull `sub`; expanding to `1×1` switches to `main`.
- **Honest Latency Reporting:** Because local RTSP loops carry no synchronized capture wall-clock timestamp, backend `latency_ms` stays `null`; the system exposes directly measured `received_fps`, `frame_age_ms`, and client-side WebRTC jitter-buffer delay (`RTCPeerConnection.getStats()`) or `hls.latency`.

---

## 6. Measurement, Scaling (`8 → 80+` Channels) & Limitations Summary

*Full Before-vs-After benchmark tables, Fault Injection evidence, and raw JSON logs are detailed in [`docs/BENCHMARK_AND_OPTIMIZATION.md`](BENCHMARK_AND_OPTIMIZATION.md) and `tests/logs/`.*

- **Measured Host Environment:** Intel Core i3-9100F (4C/4T, 3.60 GHz) · 7.94 GB RAM (~3.88 GiB WSL2) · NVIDIA GeForce GTX 1650 (4096 MB VRAM) · Windows 11 · Docker 29.10.1.
- **Empirical Highlights (Post-Optimization):** `4ch–16ch` (`8–20` active channels) achieved **100% connection stability**, **19.0%–49.7%** backend CPU (down **36%–44%** vs pre-optimization), **1.2–1.6 GB** WSL2 RAM, **~28.7–32.5** avg received FPS, and **~111 ms** WebRTC jitter-buffer delay on Chrome (with GTX 1650 VRAM `549–582 MB`); `32ch` (`36` active + `32` sub) hit the 4-core ceiling at **80.9%** avg host CPU. Fault injection passed `FI-01..FI-04` (**0** FD leak over 10× reconnect soak, **228.7 → 232.8 MB** backend RAM, `9.37s` outage recovery, live Redis failover).
- **First Bottlenecks (`8 → 80+` Channels):** (1) Single-process PyAV demuxing above ~40–50 full-bitrate main streams (mitigated via `HEALTH_MONITOR_PREFER_SUB=true` and sharded multi-process monitor workers); (2) browser hardware decoders above 16 `1080p` tiles (mitigated via `4×4` pagination + `640×360` substreams); (3) single-node MediaMTX NIC/CPU at 80+ channels (`~320 Mbps` ingress before fan-out — mitigated via horizontal MediaMTX edge nodes), while PostgreSQL (`~1.5%` CPU) and Redis (`~1.8%` CPU) remain far from saturation.
- **Limitations & Next Steps:** `target_fps`/`target_width`/`target_height` are config metadata (no dynamic server-side transcoding); MediaMTX Control API is open for local demo; `FI-03` soak was 30s (multi-hour soak recommended for production); frontend bundle (`789 kB`) can be code-split via lazy routes.

---

## Related Documents

- **Empirical Benchmark, Before-vs-After Optimization & Scaling (`8 → 80+` Channels):** [`docs/BENCHMARK_AND_OPTIMIZATION.md`](BENCHMARK_AND_OPTIMIZATION.md)
- **Raw Measurement & Verification Logs:** `tests/logs/`
- **AI Usage Log & Retrospective:** [`docs/logs/AI_USAGE_LOG.md`](logs/AI_USAGE_LOG.md), [`docs/logs/AI_RETROSPECTIVE.md`](logs/AI_RETROSPECTIVE.md)
- **References:** [`docs/REFERENCES.md`](REFERENCES.md)
