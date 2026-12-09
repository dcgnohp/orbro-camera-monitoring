# AI Usage Log

## 1. AI Tool & Model Metadata

| Field | Details |
|---|---|
| **AI Tool** | Antigravity IDE (Google DeepMind Agentic Coding Assistant) |
| **Model / Version** | Gemini 4 (Hydrogen & Neon variants across architecture, implementation, testing, and code-review optimization phases) |
| **Usage Period** | 2026-12-05 → 2026-12-10 |
| **Purpose** | Evaluating reference architecture, critiquing system design, scaffolding FastAPI + React modules, writing automated unit/integration/benchmark/fault-injection scripts, auditing performance bottlenecks, and compiling evidence-backed reports |

---

## 2. Six (06) Key Conversations & Candidate Verifications / Edits

### Conversation 1 — Reference Codebase Evaluation & Build-vs-Trim Decision (2026-12-05)
- **Summary:**
  - *Candidate:* Provided the ORBRO Vina B1 specification and an existing reference repository (`Shah-NVR`); asked AI to audit requirement coverage and evaluate whether to trim `Shah-NVR` or build a clean minimal FastAPI + MediaMTX repository.
  - *AI:* Inspected `central_manager/`, `media_node/`, `nvr_client/`, `nvr_desktop/`, and `tools/`, estimating ~55–60% requirement fit (missing per-tile FPS control, backend no-frame timeout, retry counts, and uptime) alongside ~70% unnecessary complexity (PySide6 desktop, ONVIF, PTZ, VOD recording, RBAC). Recommended a clean standalone repository (`orbro-camera-monitoring`).
- **Candidate Verification & Edits:**
  - Cross-checked every B1 requirement and report topic (decoding, hung decoder handling, per-tile FPS control, 8→80+ bottleneck analysis).
  - Decided to create a clean standalone repo with zero dead features so every component is explainable and fits comfortably on a 4-core / 8 GB RAM benchmark host.

### Conversation 2 — System Design Critique: PyAV Packet-First & Real Dual-Stream (2026-12-05)
- **Summary:**
  - *Candidate:* Proposed an initial architecture (FastAPI Modular Monolith, MediaMTX, FFmpeg `-c:v libx264`, PostgreSQL, Redis, 4-state health machine, exponential backoff + jitter) and asked AI to identify flaws.
  - *AI:* Flagged 5 operational risks: (1) live `libx264` re-encoding in the simulator would saturate CPU before reaching 32 channels; (2) MediaMTX API alone does not report observed FPS or frame staleness; (3) sharing port `8554` between simulator and relay hinders disconnect testing; (4) `<video>` elements cannot natively throttle WebRTC FPS; (5) missing `target_width`/`height`/`fps` and `sub_rtsp_url` fields.
  - *Candidate:* Selected **PyAV (`av`) packet-first demuxing** (avoiding continuous full frame decoding) and **paginated `4×4` / `6×6` grid + real pre-encoded substreams + `<canvas>` per-tile FPS limiter**.
- **Candidate Verification & Edits:**
  - Changed MediaMTX path naming from `cam-{id}/main` to single-segment `cam-{id}-main` (`backend/app/utils/stream.py`) to avoid URL-encoding issues on `PATCH`/`DELETE`.
  - Enforced honest metrics: kept backend `latency_ms: null` when no synchronized wall-clock timestamp exists in RTSP packets and added `frame_age_ms`.

### Conversation 3 — Minimal Flat React Dashboard & Contract Alignment (2026-12-08)
- **Summary:**
  - *Candidate:* After completing the backend (`22` passing unit tests + live integration on GTX 1650), requested a minimal, flat, gradient-free React + TypeScript dashboard aligned with the new REST/WebSocket contract.
  - *AI:* Identified contract mismatches against `Shah-NVR` (backend `webrtc` URLs already include `/whep`; old UI polled HTTP instead of consuming `/ws/telemetry`), then scaffolded `frontend/` (`VideoTile`, `LiveWallPage`, `CamerasPage`, `EventsPage`, `SystemBar`, `useTelemetry`, `whep.ts`, `fpsLimiter.ts`) with 8 offline unit tests.
- **Candidate Verification & Edits:**
  - Enforced strict directory separation: all test/benchmark evidence under `tests/logs/`, documentation under `docs/`, and AI logs under `docs/logs/`.
  - Verified `whep.ts` guards `sessionUrl = null` with `keepalive: true` so WHEP `DELETE` teardown fires at most once on unmount or layout switch.

### Conversation 4 — Live Integration & Real Chrome E2E Verification (2026-12-08)
- **Summary:**
  - *Candidate:* Requested multi-round live integration and browser E2E testing against the full 7-container Docker Compose stack.
  - *AI:* Executed unit tests (`8/8`), `tsc -b && vite build`, API/stream integration, and Chrome E2E (`verify_browser_video_wall.py`). Caught an HTTP `302` session redirect bug in the HLS test client (`follow_redirects=True` needed in `httpx`) and confirmed automatic LL-HLS fallback on an H.264 B-frame clip.
- **Candidate Verification & Edits:**
  - Verified live decoded video (`readyState=4`), per-tile canvas FPS limiting (`1.0 / 30.3 fps`), and `111 ms` WebRTC jitter-buffer delay directly in Chrome.
  - Kept unverified items unchecked until dedicated substream and hot-reload (`1.66s`) verification scripts passed.

### Conversation 5 — Substream Pre-encoding, Multi-Tier Benchmarks & Fault Injection (2026-12-09)
- **Summary:**
  - *Candidate:* Requested real hardware benchmarking across `4 / 8 / 16-main / 16-sub / 32` channels and fault injection (`FI-01`–`FI-04`).
  - *AI:* Probed all 17 `Video_BE/b1_streaming/*.mp4` clips with `ffprobe` (revealing 2.4–20.8 Mbps bitrates and a 60 FPS clip), pre-encoded `640×360 @ 10 FPS` baseline substreams (`~350 kbps`, `-bf 0`), and ran the 5-tier benchmark + fault injection suite.
- **Candidate Verification & Edits:**
  - Audited `connected_cameras_max` in raw JSON outputs and discovered 4 background demo cameras were active in DB (`8 / 12 / 20 / 35–36` total active channels); documented actual counts transparently rather than rounding to target tiers.
  - Separated simulator CPU (`193%/400%`) from system CPU (`backend` `92.9%`, `mediamtx` `82.5%`, `postgres`/`redis` `< 2%`) via `docker stats`.

### Conversation 6 — Code Review, Bottleneck Optimization & Before/After Re-benchmark (2026-12-09 – 2026-12-10)
- **Summary:**
  - *Candidate:* Asked for a full codebase audit targeting speed, scalability, and bugs, followed by fixing all 16 items (`FIX-01` → `FIX-16`) and re-benchmarking (`-after`) for direct comparison.
  - *AI:* Identified 5 bugs (failure counter not resetting on reconnect, `statsTimer` leak on WebRTC→HLS fallback, `EventsPage` refresh cap at 15 alerts, permanent Redis fallback, `_camera_locks` leak) and 6 bottlenecks (per-packet `call_soon_threadsafe` wakeups ~960/s, Redis N+1 `SCAN`+`GET`, unpooled `httpx.AsyncClient`, repeated `nvidia-smi` spawns, per-WS Redis Pub/Sub connections, unmemoized `VideoTile`). Implemented all fixes plus `av.open()` `Semaphore(4)` / fast probe options, batched `/v3/paths/list` caching, and `HEALTH_MONITOR_PREFER_SUB`.
- **Candidate Verification & Edits:**
  - Verified `25` backend unit tests and `8` frontend unit tests + build, then ran Before-vs-After benchmarks proving **36%–44% backend CPU reduction** at 4–16 channels, **100% stream stability**, **18×–31× lower max `frame_age_ms`**, `0` FD leaks, and **26% lower backend RAM**.
  - Spotted the `32ch` `av.open()` reconnect-storm spike in raw logs and required cleaning/renaming all `tests/logs/` and `scripts/` files from schedule-based (`day5`/`day6`) to functional names.
