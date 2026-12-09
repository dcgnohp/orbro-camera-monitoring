# Benchmark & Optimization Analysis (Before vs After)

This document separates detailed empirical benchmark measurements, optimization impact analysis, and fault-injection results from the core architecture report (`docs/TECHNICAL_REPORT.md`). All values are directly measured on real hardware with raw JSON evidence preserved in `tests/logs/`.

---

## 1. Measured Host Environment

Source: `tests/logs/benchmark-host-environment.json`

| Parameter | Measured Value |
|---|---|
| **OS** | Windows 11 (`10.0.26200`, AMD64) |
| **CPU** | Intel Core i3-9100F @ 3.60 GHz (**4 physical cores / 4 threads**) |
| **Host RAM / WSL2 Docker RAM** | 7.94 GB total host RAM (~3.88 GiB allocated to WSL2 VM) |
| **GPU** | NVIDIA GeForce GTX 1650 (**4096 MB VRAM**, driver `591.86`) |
| **Container Engine** | Docker `29.10.1` · Docker Compose `v5.8.1` |

---

## 2. Input Video Profile & Substream Bitrate Reduction

All 17 clips in `Video_BE/b1_streaming/*.mp4` were inspected via `ffprobe` (`scripts/prepare_substreams.py`):
- **Original main streams:** `1920×1080` (`24–30 FPS`) and `1280×720 @ 60 FPS` (`fire.mp4`) at **2.4–20.8 Mbps**.
- **Pre-encoded substreams (`Video_BE/b1_substreams/*.mp4`):** `640×360 @ 10 FPS`, H.264 Baseline (`-bf 0`), **~330–380 kbps** (**30×–60×** bitrate reduction), looped via `-c:v copy` with minimal simulator CPU.

---

## 3. Multi-Tier Benchmark: Before vs After Code Optimization

Sources: `tests/logs/benchmark-summary-before.json`, `tests/logs/benchmark-summary-after.json`, `tests/logs/benchmark-stream-32ch-after.json`

- **Methodology:** 45s sampling window per tier after 10s stabilization (`scripts/run_benchmarks.py --duration 45`), collecting `/api/v1/metrics/system`, `/api/v1/cameras`, and `docker stats` every 2s.
- **Active channel count note:** Four baseline demo cameras were active in PostgreSQL during both runs, making actual active channels `8 / 12 / 20 / 20 / 35–36`.
- **Key optimizations applied (`docs/CODE_REVIEW_CHECKLIST.md`, `FIX-01` → `FIX-16`):**
  1. In-thread PyAV packet aggregation emitting `0.5s` batches instead of per-packet `call_soon_threadsafe` (~30× fewer asyncio event-loop wakeups).
  2. Single Redis Hash (`HSET`/`HGETALL`) replacing N+1 `SCAN` + `GET` per second.
  3. Persistent pooled `httpx.AsyncClient` + 1s cached `GET /v3/paths/list` in `MediaMTXClient`.
  4. Cached `_latest_snapshot` in `TelemetryService` + single shared Redis Pub/Sub fan-out relay for WebSockets.
  5. `MetricsCollector` GPU binary-missing cache + 3s GPU poll cache.
  6. `React.memo` on `VideoTile`, stable callbacks, and display-scaled `<canvas>` FPS limiter.
  7. Post-measurement 32ch hardening: `av.open()` `Semaphore(4)` + fast probe options (`probesize=65536`, `analyzeduration=500000`, `fflags=nobuffer`) and `HEALTH_MONITOR_PREFER_SUB=true`.

| Tier (Active Ch.) | Host CPU Avg (Before → After) | Backend CPU Avg (Before → After) | RAM Avg (MB, After) | Connected Min/Max (Before → After) | Frame Age Max (Before → After) |
|---|---:|---:|---:|---:|---:|
| `4ch` (`+sub`, 8 active) | 27.40% → **23.83%** (-13.0%) | 33.77% → **19.03%** (**-43.6%**) | 1239.9 | 8/8 → **8/8** | 1,039 ms → 1,081 ms |
| `8ch` (`+sub`, 12 active) | 43.75% → **36.06%** (-17.6%) | 49.20% → **31.27%** (**-36.4%**) | 1384.9 | 11/12 → **12/12** | 23,771 ms → **1,102 ms** (**-95.4%**) |
| `16ch-main` (20 active) | 69.84% → **59.07%** (-15.4%) | 78.34% → **49.74%** (**-36.5%**) | 1587.8 | 18/20 → **20/20** | 38,624 ms → **1,216 ms** (**-96.9%**) |
| `16ch-sub` (20 + 16 sub) | 69.33% → 73.36% *(100% online)* | 73.95% → **67.51%** (**-8.7%**) | 1787.0 | 16/20 → **20/20** | 27,563 ms → **1,558 ms** (**-94.3%**) |
| `32ch` (36 + 32 sub) | 94.87% → **80.86%** (-14.8%) | 92.89% → 160.38%* | 2523.6 | 28/35 → 25/36 | 31,660 ms → **16,340 ms** (-48.4%) |

*\*At `32ch` (68 total RTSP streams sharing 4 physical cores), CPU saturation triggered concurrent `av.open()` reconnect bursts prior to adding `Semaphore(4)`, `probesize`/`analyzeduration`, and `HEALTH_MONITOR_PREFER_SUB=true`.*

### Engineering Observations
1. **36%–44% Backend CPU reduction & 100% connection stability (4–16ch):** Eliminating per-packet asyncio callbacks and N+1 Redis reads eliminated transient drops (`12/12`, `20/20`) and cut worst-case `frame_age_ms` **18×–31×** (from 23–38s to ~1.1–1.5s).
2. **Database & Cache Headroom:** PostgreSQL (`~1.0–1.6%` CPU) and Redis (`~1.3–1.8%` CPU) remained negligible up to 20 active channels.
3. **4-Core Hardware Limit:** Running 68 FFmpeg + MediaMTX streams plus 36 PyAV monitors on one 4-core CPU hits physical core saturation at 32ch; production deployments above 32 channels should run camera sources/MediaMTX on dedicated nodes and enable `HEALTH_MONITOR_PREFER_SUB=true`.

---

## 4. Fault Injection & Resilience Comparison (Before vs After)

Sources: `tests/logs/fault-injection-before.json`, `tests/logs/fault-injection-after.json`

| Scenario | Test Action | Before | After | Result |
|---|---|---|---|---|
| **FI-01** | Stop `simulator` with active camera, then restart | Detect `1.56s`, recover `12.40s` | Detect `2.08s`, recover **`9.37s`** (-24.4%) | **PASS** |
| **FI-02** | Simultaneous 4-camera disconnect & recovery | 4/4 `RECONNECTING`, 8 DB events, 4/4 recovered | 4/4 `RECONNECTING`, 8 DB events, 4/4 recovered (`consecutive_retries=0`) | **PASS** |
| **FI-03** | 10× `POST /reconnect` loops + 30s soak | FD `23 → 24` (+1), RAM `289.5 → 316.0 MB` (+26.5 MB) | FD **`29 → 29` (0 leak)**, RAM **`228.7 → 232.8 MB` (+4.1 MB, -26% baseline)** | **PASS** |
| **FI-04** | Stop `redis` container live in Compose | REST `200`, WS `telemetry_snapshot` (in-memory) | REST `200`, WS `telemetry_snapshot` + automatic Redis reconnect | **PASS** |

---

## 5. Browser E2E Verification Highlights

Source: `tests/logs/e2e-browser-video-wall.json`
- Decoded 4 concurrent streams in Chrome (`readyState=4`): 3 WebRTC WHEP + 1 automatic LL-HLS fallback (H.264 B-frame clip).
- Measured WebRTC jitter-buffer delay `~111 ms` via `RTCPeerConnection.getStats()`.
- Verified per-tile `<canvas>` FPS limiter at `1.0 / 30.3 fps` on one tile while peer tiles ran unrestricted.
- Verified Camera CRUD modal, `1×1`–`6×6` grid layouts, pagination, and real-time Events log updates.

---

## 6. Operational Scaling (8 → 80+ Channels), Bottleneck Analysis & Limitations

Based on the measured `docker stats` and host CPU/RAM profiles above:

### 6.1. First Bottlenecks Moving from 8 to 80+ Channels
1. **Single 4-core benchmark host (~32–36 channels):** The local RTSP simulator (`simulator` + `mediamtx-src`) consumed ~48% of total CPU (`193%/400%`) at 35 channels. Removing local simulation (connecting external IP cameras) shifts the first backend bottleneck to **single-process PyAV demuxing** across 40–50+ high-bitrate main streams — mitigated by enabling `HEALTH_MONITOR_PREFER_SUB=true` (~30× lower TCP bitrate) and splitting `HealthMonitor` into a sharded multi-process worker pool.
2. **Browser client (>16 concurrent `1080p` streams):** Client hardware video decoders saturate before the server does — solved by `4×4` pagination combined with `640×360 @ 10 FPS` substreams.
3. **80+ production channels (media infrastructure):** PostgreSQL (`~1.5%` CPU) and Redis (`~1.8%` CPU) have substantial headroom. The next infrastructure bottleneck is **single-node MediaMTX NIC & CPU** (`80 × 4 Mbps = 320 Mbps` ingress before viewer fan-out) — solved by horizontally scaling multiple MediaMTX edge nodes assigned via a `media_node_id` registry in PostgreSQL/Redis.

### 6.2. Current Limitations & Next Improvements
- `target_fps`, `target_width`, and `target_height` are persisted configuration fields (no dynamic server-side FFmpeg transcoding on update).
- MediaMTX Control API (`:9997`) is unauthenticated for local assessment convenience and should be restricted behind internal networking or auth in production.
- `FI-03` leak verification ran a 30s automated soak after 10 reconnect loops; multi-hour soak testing is recommended prior to production rollout.
- Frontend bundle (`789 kB`) can be reduced via route-level lazy loading (`React.lazy`).
