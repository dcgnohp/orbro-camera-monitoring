import assert from "node:assert/strict"
import test from "node:test"
import { appendAlert, formatDelayOrAge, mergeTelemetrySnapshot } from "../src/lib/telemetryReducer.ts"
import { normalizeWhepUrl } from "../src/lib/whep.ts"
import type { CameraAlertMessage, CameraOut, TelemetrySnapshotMessage } from "../src/types/api.ts"

const sampleCam = (id: number): CameraOut => ({
  id,
  name: `Cam ${id}`,
  rtsp_url: `rtsp://127.0.0.1:8654/sim-${id}-main`,
  sub_rtsp_url: null,
  target_width: 1280,
  target_height: 720,
  target_fps: 25,
  enabled: true,
  no_frame_timeout_sec: 5,
  created_at: "2026-12-08T00:00:00Z",
  updated_at: "2026-12-08T00:00:00Z",
  main: {
    rtsp: `rtsp://127.0.0.1:8554/cam-${id}-main`,
    hls: `http://127.0.0.1:8888/cam-${id}-main/index.m3u8`,
    webrtc: `http://127.0.0.1:8889/cam-${id}-main/whep`,
  },
  sub: null,
  runtime: {
    camera_id: id,
    status: "CONNECTING",
    source_fps: null,
    received_fps: null,
    latency_ms: null,
    reconnect_count: 0,
    consecutive_retries: 0,
    uptime_seconds: 0,
    last_connected_at: null,
    last_disconnected_at: null,
    last_frame_at: null,
    last_error: null,
    mediamtx_ready: null,
    bytes_received: null,
    frame_age_ms: null,
  },
})

test("telemetryReducer: merges snapshot runtime into matching camera", () => {
  const snapshot: TelemetrySnapshotMessage = {
    type: "telemetry_snapshot",
    timestamp: "2026-12-08T00:01:00Z",
    system: {
      timestamp: "2026-12-08T00:01:00Z",
      cpu_percent: 12.5,
      cpu_count: 4,
      memory_percent: 40,
      memory_used_mb: 1600,
      memory_total_mb: 4000,
      platform: "Linux",
      gpus: [],
    },
    cameras: [
      {
        ...sampleCam(1).runtime,
        status: "CONNECTED",
        received_fps: 25,
        uptime_seconds: 60,
        frame_age_ms: 14.2,
      },
    ],
  }
  const merged = mergeTelemetrySnapshot([sampleCam(1), sampleCam(2)], snapshot)
  assert.equal(merged[0].runtime.status, "CONNECTED")
  assert.equal(merged[0].runtime.received_fps, 25)
  assert.equal(merged[1].runtime.status, "CONNECTING")
})

test("telemetryReducer: formats delay or frame age honestly when latency_ms is null", () => {
  assert.equal(formatDelayOrAge(120, 40, 15), "120 ms")
  assert.equal(formatDelayOrAge(null, 42.4, 15), "buf 42 ms")
  assert.equal(formatDelayOrAge(null, null, 18.7), "age 19 ms")
  assert.equal(formatDelayOrAge(null, null, null), "—")
})

test("telemetryReducer: caps alert history list", () => {
  let list: CameraAlertMessage[] = []
  for (let i = 1; i <= 5; i += 1) {
    list = appendAlert(
      list,
      {
        type: "camera_alert",
        id: i,
        camera_id: 1,
        camera_name: "Cam 1",
        event_type: "NO_FRAME_TIMEOUT",
        severity: "critical",
        message: `Alert ${i}`,
        retry_attempt: i,
        created_at: "2026-12-08T00:00:00Z",
      },
      3,
    )
  }
  assert.equal(list.length, 3)
  assert.equal(list[0].message, "Alert 5")
})

test("whep: normalizeWhepUrl does not duplicate /whep suffix", () => {
  assert.equal(
    normalizeWhepUrl("http://127.0.0.1:8889/cam-1-main/whep"),
    "http://127.0.0.1:8889/cam-1-main/whep",
  )
  assert.equal(
    normalizeWhepUrl("http://127.0.0.1:8889/cam-1-main/"),
    "http://127.0.0.1:8889/cam-1-main/whep",
  )
})
