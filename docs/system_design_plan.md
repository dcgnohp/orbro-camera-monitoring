# System Design & Implementation Plan — ORBRO Vina Test (B1)

> **Mục tiêu tài liệu:** Bản thiết kế kỹ thuật (Architecture & Implementation Blueprint) cho bài tập **B1 — Hệ thống quản lý camera và streaming video**, xây dựng trong repository mới (`orbro-camera-monitoring`), đảm bảo đáp ứng 100% yêu cầu đề bài, có thể tái lập hoàn toàn qua Docker Compose / script, và tối ưu cho báo cáo kỹ thuật.

---

## 1. Tổng quan & Quyết định kiến trúc cốt lõi

Hệ thống tách biệt rõ **Control Plane / Monitoring** (FastAPI) và **Media Plane** (MediaMTX + FFmpeg):

1. **Không để FastAPI relay hay full-decode toàn bộ video cho mọi viewer:** MediaMTX đảm nhận RTSP ingestion, giữ 1 upstream session duy nhất cho mỗi camera, và fan-out sang WebRTC (WHEP) / LL-HLS cho trình duyệt.
2. **Tách Simulator nguồn (`:8654`) khỏi MediaMTX hệ thống (`:8554`):**
   - `RTSP Simulator` (FFmpeg `-re -stream_loop -1 -c:v copy` đẩy `Video_BE.zip` vào MediaMTX nguồn ở cổng `8654`) đóng vai trò các **IP camera vật lý ngoài mạng**.
   - `MediaMTX Core` (cổng `8554` RTSP / `8889` WebRTC / `8888` HLS / `9997` Control API) đóng vai trò **media server của hệ thống NVR**, nhận đăng ký động từ FastAPI qua `/v3/config/paths/*`.
   - Cách tách này cho phép test chân thực việc **ngắt camera nguồn, timeout, auto-reconnect, đổi RTSP URL động** mà không làm sập MediaMTX chính.
3. **Backend Health Monitor bằng PyAV (`av`) — Packet-first Probing:** Vì MediaMTX `/v3/paths/list` chỉ cung cấp `ready` và `bytesReceived` (không đo FPS hay phát hiện khung hình đứng), Backend chạy một `PyAV Monitor Worker` độc lập cho mỗi camera để đọc trực tiếp từ MediaMTX internal RTSP:
   - **Đọc packet & metadata (`container.demux(video=0)`):** Không full-decode mọi frame liên tục để tránh ngốn CPU/RAM; chỉ bóc `packet.pts / packet.dts` và thời gian nhận packet thực tế (`last_frame_at`) để tính `received_fps` (sliding window) và phát hiện **no-frame timeout** (stream treo dù TCP chưa rớt). Chỉ decode mẫu khi cần kiểm tra frame hợp lệ lúc khởi tạo/phục hồi.
   - **Dùng `ffprobe` cho bước kiểm tra ban đầu / debug:** Dùng `ffprobe` một lần khi inspect `Video_BE.zip` hoặc probe metadata tĩnh lúc đăng ký nếu cần, không spawn subprocess `ffprobe` liên tục trong vòng lặp monitoring.
   - **Lifecycle sạch:** Mỗi worker có timeout (`open_timeout`, `read_timeout`), đóng `container.close()` dứt điểm khi reconnect/stop để tránh leak memory/file descriptor.
4. **Video Wall phân trang 4×4 + 6×6, Substream thật & Per-Tile FPS Limiter:**
   - **Layout Grid:** Mặc định **4×4 (16 camera/trang)** có nút chuyển trang xem 32+ camera; hỗ trợ thêm **2×2**, **3×3**, và **6×6 (36 ô)** khi cần quan sát toàn cảnh cùng lúc.
   - **Dual-stream thật (`main` + `sub`):** Mỗi camera hỗ trợ 2 path trên MediaMTX (`cam-{id}/main` và `cam-{id}/sub`). Grid `4×4` / `6×6` tự động kéo **Substream (`640×360 @ 10 FPS`)** để giảm băng thông và tải decode trình duyệt; khi click mở chi tiết / fullscreen (`1×1`) tự động chuyển sang **Main Stream (`1080p @ 25 FPS`)**.
   - **Tạo substream không làm méo benchmark CPU:** Nếu `Video_BE.zip` chỉ có 1 video gốc, **tạo trước 1 lần** file `sample_sub.mp4` (`640×360, 10 FPS`) bằng FFmpeg trước khi chạy benchmark, sau đó simulator loop cả `main` và `sub` bằng `-c:v copy` (gần 0% CPU transcode trong lúc đo).
   - **Per-Tile FPS Limiter:** Từng ô có selector FPS riêng (vd `1 / 5 / 10 / 15 / 25 / 30 FPS`), dùng `<video>` + `<canvas>` (`requestAnimationFrame` / `requestVideoFrameCallback` throttle) giới hạn tốc độ cập nhật hình ảnh cho riêng ô đó ngay lập tức mà không cắt kết nối stream.

---

## 2. Sơ đồ kiến trúc hệ thống

```mermaid
flowchart TB
    subgraph Sim["Camera Simulator (Video_BE.zip)"]
        VID["main.mp4 + pre-encoded sub.mp4 (640x360@10fps)"]
        FF["FFmpeg loop (-re -stream_loop -1 -c:v copy)"]
        MTX_SRC["Source RTSP Server (:8654)\n/sim-N/main & /sim-N/sub"]
        VID --> FF --> MTX_SRC
    end

    subgraph Media["Media Plane"]
        MTX["MediaMTX Core\nRTSP :8554 | HLS :8888 | WebRTC :8889 | API :9997\ncam-{id}/main & cam-{id}/sub"]
    end

    subgraph Control["Backend — FastAPI Modular Monolith (:8000)"]
        API["Camera & Config API\n(/api/v1/cameras, /events, /metrics)"]
        SM["Stream Manager\n(MediaMTX API v3 sync main+sub + Hot Reload)"]
        HM["PyAV Health Monitor Worker\n(Demux packet PTS -> FPS, Timeout, Backoff+Jitter)"]
        MC["System Metrics Collector\n(psutil CPU/RAM + nvidia-smi GPU)"]
        WSM["WebSocket Manager\n(/ws/telemetry)"]
    end

    subgraph Storage["Persistence & Runtime State"]
        PG[("PostgreSQL\ncameras, camera_events")]
        RD[("Redis\nruntime metrics, pub/sub")]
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
    WSM -->|"Realtime status, FPS, latency, alerts, CPU/GPU/RAM"| Client
    API <-->|"REST CRUD + Dynamic Config"| Client
    MTX -->|"WebRTC WHEP / LL-HLS"| UI_WALL
```

---

## 3. Tech Stack chốt sử dụng

| Thành phần | Công nghệ | Vai trò cụ thể | Ghi chú triển khai |
|---|---|---|---|
| **Backend API** | Python 3.12 + FastAPI + Uvicorn | REST API, lifecycle, WebSocket | Modular monolith, async I/O |
| **ORM & Migration** | SQLAlchemy 2.0 (asyncpg) + Alembic | Lưu `cameras`, `camera_events` | Chuẩn công nghiệp, dễ giải thích |
| **Media Server** | MediaMTX (`bluenviron/mediamtx`) | RTSP ingest, relay, WebRTC (WHEP), LL-HLS | Chạy process/container riêng |
| **Video Source Sim** | FFmpeg | Loop video mẫu `Video_BE.zip` thành RTSP | Mặc định `-c:v copy` (0% encode load) |
| **Stream Monitoring** | PyAV (`av`) packet-first worker | Demux packet timestamps đo FPS, `last_frame_at`, timeout, reconnect | Đọc packet (hạn chế full-decode); `ffprobe` chỉ dùng inspect ban đầu |
| **System Metrics** | `psutil` + `nvidia-smi` CLI | CPU %, RAM %, GPU %, VRAM % | Đã kiểm chứng từ `metrics.py` |
| **Cache / Runtime** | Redis (tùy chọn tắt/bật qua env) | Lưu telemetry realtime, Pub/Sub WS | Có fallback in-memory nếu chạy đơn lẻ |
| **Database** | PostgreSQL 16 | Cấu hình camera, cấu hình grid, event log | Không ghi FPS mỗi giây vào DB |
| **Frontend** | React 19 + TypeScript + Vite + Tailwind | Video Wall (4–32), FPS per tile, CRUD, Monitor | WebRTC WHEP + `hls.js` fallback |
| **Packaging** | Docker Compose | Chạy trọn gói 1 lệnh `docker compose up` | Hỗ trợ chạy native Windows khi dùng GPU/demo |

> **Lưu ý hiệu năng khi benchmark trên 1 máy:** Không cài thêm Prometheus/Grafana vào stack chạy test mặc định vì giao diện React đã trực quan hóa toàn bộ CPU/GPU/RAM/FPS/Latency/Alert; bỏ qua giúp tiết kiệm RAM/CPU khi đẩy tải lên 16–32 kênh.

---

## 4. State Machine & Cơ chế Health Monitoring

### 4.1. Vòng đời trạng thái Camera

```mermaid
stateDiagram-v2
    [*] --> DISCONNECTED : Camera created (enabled=false) / stopped
    [*] --> CONNECTING : Camera enabled / Stream Manager adds path
    CONNECTING --> CONNECTED : First valid video frame received
    CONNECTING --> RECONNECTING : Connect timeout (e.g. > 10s)
    CONNECTED --> RECONNECTING : Stream dropped OR No-frame timeout (> 5s)
    RECONNECTING --> CONNECTED : Retry succeeded (reset retry_count or keep cumulative?)
    RECONNECTING --> DISCONNECTED : Max retries exceeded OR camera disabled
    DISCONNECTED --> CONNECTING : Manual restart / Config updated (PATCH)
```

*Quy ước `reconnect_count`:* Ghi nhận tổng số lần thử kết nối lại (`total_retries`) hoặc số lần thử liên tiếp trong sự cố hiện tại (`consecutive_retries`) — **nên lưu cả hai** (`consecutive_retries` để kiểm soát ngưỡng chuyển sang `DISCONNECTED`, và `reconnect_count` cộng dồn hoặc theo phiên để hiển thị lịch sử vận hành).

### 4.2. Exponential Backoff + Full Jitter

Công thức tính thời gian chờ trước lần retry thứ $k$ ($k = 1, 2, \dots$):

$$\text{delay} = \min(\text{MAX\_BACKOFF}, \text{BASE} \times 2^{k-1}) \times \text{random}(0.7, 1.3)$$

- `BASE = 1.0s`, `MAX_BACKOFF = 30.0s`, `MAX_CONSECUTIVE_RETRIES = 10` (hoặc cấu hình được qua `.env`).
- Jitter giúp tránh hiện tượng *Thundering Herd* khi 32 camera cùng mất mạng rồi đồng loạt reconnect vào cùng một millisecond.

### 4.3. Phát hiện 2 loại sự cố khác nhau
1. **Connection Loss (Đứt kết nối):** MediaMTX API báo path `ready == false` hoặc probe đọc RTSP ném EOF / ConnectionRefused.
2. **Stream Freeze / Decoder Hang (Treo frame):** Path vẫn `ready == true` nhưng `now - last_frame_at > NO_FRAME_TIMEOUT_SECONDS` (mặc định `5.0s`). Khi xảy ra:
   - Ghi 1 bản ghi `NO_FRAME_TIMEOUT` vào bảng `camera_events`.
   - Đóng/hủy worker probe hiện tại, gọi MediaMTX `DELETE`/`POST` path để ép reset kết nối RTSP nguồn.
   - Đẩy alert realtime qua WebSocket xuống UI.

---

## 5. Thiết kế Dữ liệu (PostgreSQL & Redis)

### 5.1. PostgreSQL Tables

#### `cameras`
| Cột | Kiểu | Mô tả |
|---|---|---|
| `id` | `UUID / Serial PK` | Định danh duy nhất (`cam-001` hoặc integer ID) |
| `name` | `VARCHAR(128)` | Tên hiển thị |
| `rtsp_url` | `VARCHAR(1024)` | URL nguồn RTSP chính |
| `sub_rtsp_url` | `VARCHAR(1024) NULL` | URL substream (tùy chọn cho grid 16–32) |
| `target_width` | `INT NULL` | Độ phân giải mong muốn (vd `1280`) |
| `target_height` | `INT NULL` | Độ phân giải mong muốn (vd `720`) |
| `target_fps` | `INT DEFAULT 25` | FPS cấu hình cho camera |
| `enabled` | `BOOLEAN DEFAULT true` | Bật/tắt giám sát & stream |
| `no_frame_timeout_sec` | `FLOAT DEFAULT 5.0` | Ngưỡng đánh dấu mất frame |
| `created_at`, `updated_at` | `TIMESTAMPTZ` | Thời điểm tạo/cập nhật |

#### `camera_events` (Lịch sử sự cố & cảnh báo — Bonus)
| Cột | Kiểu | Mô tả |
|---|---|---|
| `id` | `BIGSERIAL PK` | ID sự kiện |
| `camera_id` | `FK -> cameras.id (CASCADE)` | Camera liên quan |
| `event_type` | `VARCHAR(32)` | `CONNECTED`, `DISCONNECTED`, `RECONNECTING`, `NO_FRAME_TIMEOUT`, `CONFIG_UPDATED` |
| `severity` | `VARCHAR(16)` | `info`, `warning`, `critical` |
| `message` | `TEXT` | Chi tiết lỗi (vd: `No frame received for 5.2s`) |
| `retry_attempt` | `INT DEFAULT 0` | Số lần retry tại thời điểm sự kiện |
| `created_at` | `TIMESTAMPTZ` | Thời điểm phát sinh (indexed) |

### 5.2. Redis Runtime State (Không ghi vào PostgreSQL mỗi giây)

Key: `camera:runtime:{camera_id}` (Hash/JSON, TTL hoặc xóa khi disable):
```json
{
  "camera_id": 1,
  "status": "CONNECTED",
  "source_fps": 25.0,
  "received_fps": 24.8,
  "latency_ms": 95,
  "reconnect_count": 0,
  "consecutive_retries": 0,
  "uptime_seconds": 1420,
  "last_connected_at": "2026-12-05T08:00:00Z",
  "last_disconnected_at": null,
  "last_frame_at": "2026-12-05T08:23:40Z",
  "last_error": null
}
```

Key: `system:metrics` (cập nhật mỗi 1–2s):
```json
{
  "cpu_percent": 28.4,
  "memory_percent": 46.2,
  "memory_used_mb": 7560,
  "memory_total_mb": 16384,
  "gpus": [
    {
      "name": "NVIDIA GeForce RTX 3060",
      "utilization_percent": 14.0,
      "memory_used_mb": 1120,
      "memory_total_mb": 12288
    }
  ]
}
```

---

## 6. API & WebSocket Contract

### 6.1. REST API (`/api/v1`)

| Method | Endpoint | Chức năng |
|---|---|---|
| `POST` | `/api/v1/cameras` | Đăng ký camera mới (`name`, `rtsp_url`, `target_width`, `target_height`, `target_fps`, `enabled`) -> sync ngay MediaMTX + start monitor |
| `GET` | `/api/v1/cameras` | Danh sách camera kèm playback URL cho cả `main` và `sub` (`webrtc`, `hls`, `rtsp`) và runtime status hiện tại |
| `GET` | `/api/v1/cameras/{id}` | Chi tiết cấu hình + trạng thái realtime của 1 camera |
| `PATCH` | `/api/v1/cameras/{id}` | Cập nhật cấu hình (`rtsp_url`, `target_fps`, `resolution`, `enabled`...) -> **Hot reload ngay lập tức** vào MediaMTX & probe worker |
| `DELETE` | `/api/v1/cameras/{id}` | Xóa camera -> gỡ path khỏi MediaMTX, dừng worker |
| `POST` | `/api/v1/cameras/{id}/reconnect` | Ép reconnect thủ công một camera |
| `GET` | `/api/v1/cameras/{id}/status` | Tra cứu nhanh trạng thái, FPS, latency, uptime, retry count |
| `GET` | `/api/v1/events` | Tra cứu lịch sử sự cố & cảnh báo (lọc theo `camera_id`, `severity`, phân trang) |
| `GET` | `/api/v1/metrics/system` | Lấy snapshot CPU, RAM, GPU hiện tại |

### 6.2. WebSocket (`/ws/telemetry`)

Backend push định kỳ mỗi **1 giây** (và push ngay lập tức khi có state transition / alert):
```json
{
  "type": "telemetry_snapshot",
  "timestamp": "2026-12-05T08:23:40Z",
  "system": { "cpu_percent": 28.4, "memory_percent": 46.2, "gpus": [] },
  "cameras": [
    {
      "camera_id": 1,
      "status": "CONNECTED",
      "received_fps": 24.9,
      "latency_ms": 88,
      "reconnect_count": 1,
      "uptime_seconds": 3600
    }
  ]
}
```

Khi có sự cố hoặc thay đổi trạng thái:
```json
{
  "type": "camera_alert",
  "camera_id": 3,
  "camera_name": "Camera 03",
  "event_type": "NO_FRAME_TIMEOUT",
  "severity": "critical",
  "message": "No frame received for 5.1s, starting reconnect #1",
  "timestamp": "2026-12-05T08:23:45Z"
}
```

---

## 7. Cấu trúc thư mục Repository mới (`orbro-camera-monitoring`)

```text
orbro-camera-monitoring/
├── backend/
│   ├── app/
│   │   ├── api/v1/
│   │   │   ├── cameras.py          # CRUD + dynamic reload + manual reconnect
│   │   │   ├── events.py           # Incident/alert history query
│   │   │   └── metrics.py          # System CPU/RAM/GPU + health summary
│   │   ├── models/
│   │   │   ├── camera.py           # SQLAlchemy Camera model
│   │   │   └── camera_event.py     # SQLAlchemy CameraEvent model
│   │   ├── schemas/
│   │   │   └── camera.py           # Pydantic request/response schemas
│   │   ├── services/
│   │   │   ├── camera_service.py   # Business logic & hot-reload orchestration
│   │   │   ├── stream_manager.py   # Lifecycle quản lý worker từng camera
│   │   │   ├── health_monitor.py   # Probe FPS/frame, timeout, backoff+jitter
│   │   │   └── metrics_collector.py# psutil + nvidia-smi collector
│   │   ├── infrastructure/
│   │   │   ├── mediamtx_client.py  # Async HTTP client cho MediaMTX API v3
│   │   │   ├── database.py         # Async SQLAlchemy engine & session
│   │   │   └── redis_store.py      # Redis runtime cache + in-memory fallback
│   │   ├── websocket/
│   │   │   └── manager.py          # Broadcast telemetry & alerts
│   │   ├── config.py               # Pydantic Settings (.env)
│   │   └── main.py                 # FastAPI lifespan & router mounting
│   ├── alembic/                    # DB migrations
│   ├── tests/                      # Unit & integration tests (API, backoff, state machine)
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/                    # Axios/fetch client & WS hook
│   │   ├── components/
│   │   │   ├── VideoTile.tsx       # WebRTC/HLS player + Canvas per-tile FPS limiter + overlay
│   │   │   ├── SystemBar.tsx       # CPU, GPU, RAM meters
│   │   │   ├── CameraModal.tsx     # Form thêm/sửa camera (dynamic apply)
│   │   │   └── AlertDrawer.tsx     # Toast + lịch sử sự cố realtime
│   │   ├── pages/
│   │   │   ├── LiveWallPage.tsx    # Grid 2×2 / 3×3 / 4×4 / 32 (4×4×2 pages or 6×6)
│   │   │   └── CamerasPage.tsx     # Bảng quản lý camera & status chi tiết
│   │   ├── lib/
│   │   │   └── whep.ts             # Minimal WebRTC WHEP client cho MediaMTX
│   │   └── App.tsx
│   ├── Dockerfile
│   └── package.json
├── mediamtx/
│   ├── mediamtx.yml                # Config MediaMTX core (:8554, :8888, :8889, :9997)
│   └── mediamtx-src.yml            # Config MediaMTX simulator (:8654)
├── scripts/
│   ├── start_simulators.py         # Loop main + pre-encoded sub từ Video_BE.zip thành N×2 RTSP streams (-c:v copy)
│   ├── seed_cameras.py             # Gọi POST /api/v1/cameras đăng ký N camera tự động
│   └── benchmark.py                # Ghi log CPU/RAM/GPU/FPS/Latency theo 4, 8, 16, 32 kênh
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 8. Kịch bản Benchmark & Kiểm chứng (Bắt buộc cho Báo cáo)

Trước khi chạy benchmark, giải nén `Video_BE.zip` và dùng `ffprobe` ghi lại thông số video mẫu gốc (codec, resolution, FPS, bitrate). Ghi rõ cấu hình máy chạy (Model CPU, số nhân/luồng, GPU + VRAM, tổng RAM, OS).

### Các bài đo thực tế cần thực hiện:
1. **Load test theo các mốc kênh:** `4 kênh` -> `8 kênh` -> `16 kênh` -> `32 kênh` (đo ổn định trong ít nhất 5–10 phút mỗi mốc):
   - Đo: CPU % tổng, CPU của MediaMTX, CPU của Backend Probe, RAM (MB), GPU/VRAM % (nếu hardware decode ở client/server), Actual FPS trung bình từng kênh, End-to-end / WebRTC jitter latency (ms).
2. **Thử nghiệm Per-Tile FPS Control:**
   - Mở grid 16 kênh: so sánh tải CPU/GPU của trình duyệt & hệ thống khi tất cả chạy `25–30 FPS` vs hạ các ô phụ xuống `5–10 FPS`.
3. **Thử nghiệm Fault Injection (Sự cố):**
   - Kill 1 process FFmpeg simulator -> đo thời gian phát hiện mất frame (`~5s`), log chuyển `CONNECTED -> RECONNECTING`, tăng `reconnect_count`, ghi DB `camera_events` + alert UI.
   - Bật lại simulator -> kiểm tra tự động phục hồi `RECONNECTING -> CONNECTED` và reset/cập nhật uptime.
   - Gọi `PATCH /api/v1/cameras/{id}` đổi `rtsp_url` hoặc `target_fps` khi đang live -> kiểm tra áp dụng ngay không cần restart server.
4. **Phân tích Bottleneck khi nâng từ 8 -> 80+ kênh (cho Báo cáo):**
   - Tách rõ 3 nút thắt theo thứ tự xuất hiện thực tế:
     1. **Browser decode & render bottleneck** (khi 1 tab trình duyệt mở >16–32 WebRTC decoders cùng lúc -> giải quyết bằng substream, grid pagination, per-tile FPS limit).
     2. **Backend Probe & OS Socket/Process overhead** (khi 80+ PyAV/FFmpeg probe chạy đồng thời trên 1 process -> giải quyết bằng worker pool / MediaMTX webhook + light keyframe probe / tách media nodes).
     3. **Network NIC & MediaMTX fan-out bandwidth** (`80 × bitrate × viewers` -> giải quyết bằng Horizontal Scaling nhiều MediaMTX edge nodes do Control Plane điều phối).

---

## 9. Lộ trình thực hiện 7 ngày

| Ngày | Mục tiêu chính | Đầu ra kiểm chứng được (Deliverable) |
|---|---|---|
| **Day 1** | Dựng môi trường MediaMTX + FFmpeg simulator (`Video_BE.zip`) + `docker-compose.yml` khung | Chạy được 4 luồng RTSP loop từ `Video_BE.zip`, xem thử bằng VLC/ffplay |
| **Day 2** | FastAPI + PostgreSQL + Alembic + Camera CRUD API + `mediamtx_client.py` sync path | `POST/GET/PATCH/DELETE /api/v1/cameras` tự động thêm/sửa/xóa path trên MediaMTX |
| **Day 3** | `StreamManager` (sync `main`/`sub`) + `HealthMonitor` (`PyAV` demux packet `fps`, `last_frame_at`, timeout, backoff+jitter, `camera_events`) | Ngắt 1 FFmpeg -> log `RECONNECTING` + backoff -> bật lại -> `CONNECTED` + có event DB |
| **Day 4** | `MetricsCollector` (`psutil` + `nvidia-smi`) + Redis state + WebSocket `/ws/telemetry` | WS push đầy đủ status, FPS, latency, uptime, retry, CPU/RAM/GPU mỗi 1s |
| **Day 5** | React Dashboard: Video Wall (`4×4` mặc định có phân trang + tùy chọn `6×6`, auto `sub` trong grid / `main` khi zoom), WebRTC WHEP (`whep.ts`), `<canvas>` per-tile FPS limiter, CRUD modal, Alert panel | Xem 4–32+ video mượt trên web, đổi FPS từng ô grid, sửa cấu hình ăn ngay |
| **Day 6** | Viết `scripts/benchmark.py`, test mốc `4 - 8 - 16 - 32` kênh, test fault injection, quay video demo & chụp screenshot | Bảng số liệu đo thực tế + biểu đồ/log + video demo |
| **Day 7** | Hoàn thiện `README.md` (kiểm tra người khác chạy lại được từ đầu), Báo cáo (body ≤ 2 trang A4 + tóm tắt Tiếng Anh nếu viết TV), Nhật ký AI (≥5 hội thoại), AI Retrospective (300–500 chữ), Trích dẫn nguồn | Gói nộp hoàn chỉnh (GitHub repo / zip + PDF report) |

---

## 10. Đối chiếu thiết kế với repository (cập nhật 2026-12-07)

> **Cách đọc:** Các mục 1–9 ở trên giữ nguyên làm tài liệu yêu cầu và thiết kế đích. Bảng dưới đây là nguồn trạng thái triển khai hiện tại. Nội dung thiết kế ở các mục trước không đồng nghĩa chức năng đó đã được code hoặc kiểm chứng.

| Hạng mục | Trạng thái trong repo | Nơi tham chiếu / cách kiểm tra |
|---|---|---|
| MediaMTX source/core trong Compose | Đã chạy và xác nhận trong Compose; đủ sáu service ở trạng thái running | `docker compose ps`, `docs/evidence/day1-day2-compose.log` |
| Loop 4 video thành RTSP | Đã xác nhận đủ bốn publisher có frame; `sofa.mp4` lặp lại đúng frame sau 171 frame | `backend/tests/test_live_stack.py`, `docs/evidence/day1-day2-live-results.json` |
| Camera CRUD | Đã kiểm tra live POST/GET/PATCH/DELETE qua PostgreSQL | `backend/tests/test_live_stack.py`, `docs/evidence/day1-day2-live-results.json` |
| Camera schema và database model | Đã có | `backend/app/schemas/camera.py`, `backend/app/models/camera.py`, `backend/app/models/camera_event.py` |
| PostgreSQL migration | Đã áp dụng thành công khi backend Compose khởi động; schema cũng được kiểm tra bằng SQLite test | `backend/alembic/versions/0001_camera_tables.py`, `docs/evidence/day1-day2-compose.log`, `backend/tests/test_migration.py` |
| Đăng ký/xóa path MediaMTX | Đã xác nhận live: POST tạo path, PATCH đổi source RTSP, DELETE gỡ path | `backend/tests/test_live_stack.py`, `docs/evidence/day1-day2-live-results.json` |
| Trạng thái kết nối, frame timeout, FPS và reconnect | Chưa triển khai worker; runtime API hiện mặc định `DISCONNECTED` | `backend/app/services/health_monitor.py` hiện chỉ có hàm kiểm tra thời gian từ timestamp được truyền vào; chưa có nguồn cập nhật timestamp |
| Camera events API, telemetry/WebSocket, CPU/GPU/RAM collector | Chưa triển khai | Chưa có route/collector tương ứng trong `backend/app/api` hoặc `backend/app/services` |
| Frontend/video grid, đổi FPS từng tile | Chưa triển khai | Chưa có thư mục frontend trong repo; URL playback hiện trả từ API để kiểm tra độc lập bằng VLC |
| Benchmark 4/8/16/32, fault injection, demo evidence | Chưa chạy/chưa có số liệu | Ghi log và cấu hình máy theo mục 8 sau khi chạy được demo; không dùng số dự kiến như số đo |
| README tái lập Day 1–2 | Đã cập nhật hướng dẫn Compose, API và host development; chưa được người khác chạy lại | `README.md` |

### Quy ước tên path đang dùng

Thiết kế ban đầu ở mục 2/6 dùng dạng `cam-{id}/main` và `cam-{id}/sub`. Implementation hiện dùng `cam-{id}-main` và `cam-{id}-sub` tại `backend/app/utils/stream.py`, để tên path MediaMTX được truyền như một segment trong Control API. Dùng dạng implementation này khi kiểm tra path; nếu đổi quy ước cần cập nhật đồng thời API, MediaMTX và tài liệu.

### Day 1–2: checklist nghiệm thu có thể chạy

**Tự động hóa:** các test offline dùng SQLite tạm và mock MediaMTX; test live cần stack Compose đang chạy. Từ thư mục gốc chạy:

Các assertions nằm tại `backend/tests/test_simulator.py` (FFmpeg loop command/path), `backend/tests/test_camera_api.py` (CRUD, validation, rollback, MediaMTX path sync), `backend/tests/test_migration.py` (Alembic schema/foreign key), `backend/tests/test_helpers.py` (path, URL rewrite, retry backoff, no-frame timeout) và `backend/tests/test_live_stack.py` (4 publisher RTSP → API → playback RTSP). Test live tự xóa camera đăng ký sau khi chạy.

**Kết quả nghiệm thu thực tế ngày 2026-12-07:** 10 test offline passed; 1 live integration test passed. Compose có đủ sáu service đang chạy. Live test đã xác nhận frame đầu tiên của `sofa.mp4` xuất hiện lại sau đúng 171 frame; đã xác nhận PATCH đổi nguồn MediaMTX thật và DELETE gỡ path. Bằng chứng được lưu tại `docs/evidence/day1-day2-live-results.json`, `docs/evidence/day1-day2-compose.log` và ảnh Swagger tại `docs/evidence/day1-day2-api-docs.png`.

```powershell
cd backend
pip install -r requirements-dev.txt
python -m pytest -m "not integration" -q
```

Để kiểm tra luồng simulator → đăng ký API → playback RTSP → cập nhật/xóa camera, chạy `docker compose up --build` ở terminal khác rồi:

```powershell
cd backend
$env:RUN_LIVE_INTEGRATION = "1"
python -m pytest -m integration -q
```

Test live bỏ qua mặc định. Test offline không xác nhận Docker, FFmpeg/MediaMTX đang chạy hay chất lượng playback thực tế; hãy chạy cả hai nhóm để nghiệm thu Day 1–2. Migration được áp dụng tự động khi backend khởi động trong Compose (`alembic upgrade head`).

- [x] Chạy `docker compose up --build` từ thư mục gốc; xác nhận backend, hai MediaMTX, PostgreSQL, Redis và simulator đều ở trạng thái chạy.
- [x] Xem log simulator; xác nhận bốn publisher phát `sim-1-main` tới `sim-4-main`.
- [x] Xác nhận video có frame qua live test PyAV: `rtsp://127.0.0.1:8654/sim-1-main`; test cũng đọc cả bốn nguồn và xác minh `sofa.mp4` quay lại cùng frame sau một vòng. VLC chưa cài trên môi trường chạy test.
- [x] Gọi `http://localhost:8000/healthz` và mở `http://localhost:8000/docs`.
- [x] Gọi `POST /api/v1/cameras` với `rtsp://127.0.0.1:8654/sim-1-main`; xác nhận nhận được ID và các playback URL.
- [x] Gọi `GET /api/v1/cameras` và `GET /api/v1/cameras/{id}`; xác nhận camera được lưu và đọc lại được.
- [x] Gọi `PATCH /api/v1/cameras/{id}` đổi tên và RTSP URL; xác nhận nguồn path MediaMTX đổi từ `sim-1-main` sang `sim-2-main` và playback URL tiếp tục có frame.
- [x] Gọi `DELETE /api/v1/cameras/{id}`; xác nhận API xóa thành công và MediaMTX trả 404 cho path đã gỡ.
- [x] Lưu request/response, log và ảnh chụp làm bằng chứng tại `docs/evidence/`.

### Công việc tiếp theo theo thứ tự ưu tiên

1. [x] **Hoàn tất xác nhận Day 1–2:** chạy offline và live acceptance tests; lưu request/response, log và ảnh Swagger tại `docs/evidence/`.
2. **Day 3 — stream manager và health monitor:** quản lý vòng đời từng camera; đọc trạng thái path; phát hiện disconnect/no-frame; backoff/reconnect; ghi event và kiểm tra phục hồi sau khi dừng/bật simulator.
3. **Day 4 — đo lường và telemetry:** hiện thực CPU/RAM/GPU collector có fallback; xác định phép đo FPS/latency; cập nhật runtime store; WebSocket và API status/metrics/events.
4. **Day 5 — giao diện:** tối thiểu 4 luồng đồng thời, grid, CRUD, trạng thái, per-tile FPS limiter và hiển thị metrics; ghi rõ giới hạn của limiter nếu browser vẫn nhận/decode stream ở tốc độ nguồn.
5. **Day 6 — kiểm chứng:** chạy 4/8/16/32 kênh, fault injection và đo tài nguyên trên máy thật; ghi cấu hình phần cứng, phương pháp, thời lượng và số đo.
6. **Day 7 — gói nộp:** hoàn thiện báo cáo, demo, README tái lập, nhật ký ít nhất 5 hội thoại AI, retrospective 300–500 chữ và nguồn trích dẫn kèm ngày truy cập.

### Các điểm thiết kế cần xác minh trước khi ghi vào báo cáo

- API đang lưu `target_fps`, `target_width`, `target_height`; các giá trị này chưa điều khiển transcoding hoặc FPS nguồn.
- Chưa có worker nên `status`, `received_fps`, `latency_ms`, `uptime_seconds` chưa phải số đo của stream. Chỉ báo cáo số liệu sau khi có cách đo và chạy xác nhận.
- PostgreSQL và MediaMTX không nằm trong cùng transaction. Nếu process dừng giữa lúc cập nhật hai hệ thống, cần có bước reconcile hoặc hướng dẫn khôi phục.
- MediaMTX Control API hiện cấu hình cho môi trường local; không expose cổng API ra mạng không tin cậy.
- Benchmark 80+ kênh là phân tích bottleneck theo mục 8, trừ khi có phép đo thực tế ở quy mô đó.
