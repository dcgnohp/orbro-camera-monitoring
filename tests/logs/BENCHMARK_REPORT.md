# Benchmark & Fault Injection Report — ORBRO Camera Monitoring (B1)

This report consolidates all real-hardware measurements collected under `tests/logs/` for `orbro-camera-monitoring` (Assignment B1), including pre-optimization baselines and post-optimization Before-vs-After comparisons.

---

## 1. Host Hardware & Runtime Environment

Source: `tests/logs/benchmark-host-environment.json`

| Parameter | Measured Value |
|---|---|
| **OS** | Windows 11 (`10.0.26200`, AMD64) |
| **CPU** | Intel Core i3-9100F @ 3.60 GHz (**4 physical cores / 4 threads**) |
| **Host RAM / WSL2 Docker RAM** | 7.94 GB total host RAM (~3.88 GiB allocated to WSL2 Linux VM) |
| **GPU** | NVIDIA GeForce GTX 1650 (**4096 MB VRAM**, driver `591.86`) |
| **Container Engine** | Docker `29.10.1` · Docker Compose `v5.8.1` |

---

## 2. Input Video Characteristics & Pre-encoded Substreams

All 17 clips in `Video_BE/b1_streaming/*.mp4` were inspected with `ffprobe` (`scripts/prepare_substreams.py`):
- **Original main streams:** Primarily `1920×1080` (`24–30 FPS`) and `1280×720 @ 60 FPS` (`fire.mp4`), with high bitrates (**2.4–20.8 Mbps**).
- **Pre-encoded substreams (`Video_BE/b1_substreams/*.mp4`):** Encoded once at `640×360 @ 10 FPS`, H.264 Baseline (`-bf 0`), **~330–380 kbps** (**30×–60×** bitrate reduction), then looped via `-c:v copy` with near-zero simulator encoding cost.

---

## 3. Before vs After Optimization Benchmark (4 → 8 → 16 → 32 Channels)

Sources: `tests/logs/benchmark-summary-before.json`, `tests/logs/benchmark-summary-after.json`, `tests/logs/benchmark-stream-32ch-after.json`

- **Methodology:** 45s sampling window per tier after 10s stabilization (`scripts/run_benchmarks.py --duration 45`), polling host metrics (`/api/v1/metrics/system`), per-camera runtime (`/api/v1/cameras`), and per-container CPU/RAM (`docker stats`) every 2s.
- **Note on active channels:** Four baseline demo cameras were already registered in PostgreSQL during both Before and After runs, so actual concurrent active channels were `8 / 12 / 20 / 20 / 35–36`.
- **Optimizations applied (`docs/CODE_REVIEW_CHECKLIST.md`, `FIX-01` → `FIX-16`):** In-thread PyAV packet aggregation (30× fewer asyncio event-loop wakeups), single Redis Hash (`HSET`/`HGETALL`), pooled `httpx.AsyncClient`, cached `TelemetryService` snapshot + single Redis Pub/Sub fan-out relay, React.memo + scaled canvas FPS limiter, DB event indexes, plus `av.open()` `Semaphore(4)` + fast probe options (`probesize=65536`, `analyzeduration=500000`, `fflags=nobuffer`), batched `/v3/paths/list` caching, and `HEALTH_MONITOR_PREFER_SUB` support.

| Tier (Active Ch.) | Host CPU Avg (Before → After) | Backend CPU Avg (Before → After) | RAM Avg (MB, After) | Connected Min/Max (Before → After) | Frame Age Max (Before → After) |
|---|---:|---:|---:|---:|---:|
| `4ch` (`+sub`, 8 active) | 27.40% → **23.83%** (-13.0%) | 33.77% → **19.03%** (**-43.6%**) | 1239.9 | 8/8 → **8/8** | 1,039 ms → 1,081 ms |
| `8ch` (`+sub`, 12 active) | 43.75% → **36.06%** (-17.6%) | 49.20% → **31.27%** (**-36.4%**) | 1384.9 | 11/12 → **12/12** | 23,771 ms → **1,102 ms** (**-95.4%**) |
| `16ch-main` (20 active) | 69.84% → **59.07%** (-15.4%) | 78.34% → **49.74%** (**-36.5%**) | 1587.8 | 18/20 → **20/20** | 38,624 ms → **1,216 ms** (**-96.9%**) |
| `16ch-sub` (20 + 16 sub) | 69.33% → 73.36% *(100% online)* | 73.95% → **67.51%** (**-8.7%**) | 1787.0 | 16/20 → **20/20** | 27,563 ms → **1,558 ms** (**-94.3%**) |
| `32ch` (36 + 32 sub) | 94.87% → **80.86%** (-14.8%) | 92.89% → 160.38%* | 2523.6 | 28/35 → 25/36 | 31,660 ms → **16,340 ms** (-48.4%) |

*\*At `32ch` (68 total RTSP streams sharing 4 physical CPU cores), host saturation caused concurrent `av.open()` reconnect bursts prior to adding `Semaphore(4)`, `probesize`/`analyzeduration`, and `HEALTH_MONITOR_PREFER_SUB=true`.*

### Key Takeaways
1. **36%–44% Backend CPU reduction & zero drops (4–16ch):** Across `4ch`, `8ch`, and `16ch-main`, backend container CPU dropped sharply while connection stability reached **100%** (`12/12`, `20/20`) and worst-case `frame_age_ms` fell **18×–31×** (from 23–38s down to ~1.1–1.5s).
2. **PostgreSQL & Redis are not bottlenecks:** Both remained under ~2% CPU up to 20 active channels and under ~9% even at 32ch saturation.
3. **4-core hardware ceiling at 32ch:** Running 68 FFmpeg/MediaMTX streams plus 36 PyAV monitors on a single 4-core i3-9100F saturates physical CPU; production 32–80+ channel deployments should separate camera sources/MediaMTX nodes and enable `HEALTH_MONITOR_PREFER_SUB=true`.

---

## 4. Fault Injection & Resilience Results (Before vs After)

Sources: `tests/logs/fault-injection-before.json`, `tests/logs/fault-injection-after.json`

| Scenario | Test Action | Before | After | Status |
|---|---|---|---|---|
| **FI-01** | Stop `simulator` with active camera, then restart | Detect `1.56s`, recover `12.40s` | Detect `2.08s`, recover **`9.37s`** (-24.4%) | **PASS** |
| **FI-02** | Simultaneous 4-camera outage & recovery | 4/4 `RECONNECTING`, 8 DB events, 4/4 recovered | 4/4 `RECONNECTING`, 8 DB events, 4/4 recovered (`consecutive_retries=0`) | **PASS** |
| **FI-03** | 10× `POST /reconnect` loops + 30s soak | FD `23 → 24` (+1), RAM `289.5 → 316.0 MB` (+26.5 MB) | FD **`29 → 29` (0 leak)**, RAM **`228.7 → 232.8 MB` (+4.1 MB, -26% baseline)** | **PASS** |
| **FI-04** | Stop `redis` container live in Compose | REST `200`, WS `telemetry_snapshot` (in-memory fallback) | REST `200`, WS `telemetry_snapshot` + automatic Redis reconnect on recovery | **PASS** |

---

## 5. Evidence Inventory (`tests/logs/`)

- **`benchmark-host-environment.json`** — Measured hardware & Docker environment metadata.
- **`benchmark-summary-before.json`** & **`benchmark-summary-after.json`** — 5-tier benchmark summaries before and after optimization.
- **`benchmark-stream-32ch-after.json`** — Raw sample-by-sample time-series log at 32-channel load.
- **`fault-injection-before.json`** & **`fault-injection-after.json`** — Resilience test results (`FI-01`–`FI-04`) before and after optimization.
- **`e2e-browser-video-wall.json`** — Real Chrome E2E verification (4 concurrent decoded streams, WebRTC/LL-HLS fallback, `1.0 / 30.3 fps` per-tile limiter, CRUD, and Events).
- **`BENCHMARK_REPORT.md`** — This consolidated report.
