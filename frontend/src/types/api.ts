export type CameraStatus = "CONNECTED" | "CONNECTING" | "RECONNECTING" | "DISCONNECTED"

export interface PlaybackUrls {
  rtsp: string
  hls: string
  webrtc: string
}

export interface CameraRuntime {
  camera_id: number
  status: CameraStatus | string
  source_fps: number | null
  received_fps: number | null
  latency_ms: number | null
  reconnect_count: number
  consecutive_retries: number
  uptime_seconds: number
  last_connected_at: string | null
  last_disconnected_at: string | null
  last_frame_at: string | null
  last_error: string | null
  mediamtx_ready: boolean | null
  bytes_received: number | null
  frame_age_ms: number | null
}

export interface CameraOut {
  id: number
  name: string
  rtsp_url: string
  sub_rtsp_url: string | null
  target_width: number | null
  target_height: number | null
  target_fps: number
  enabled: boolean
  no_frame_timeout_sec: number
  created_at: string
  updated_at: string
  main: PlaybackUrls
  sub: PlaybackUrls | null
  runtime: CameraRuntime
}

export interface CameraCreatePayload {
  name: string
  rtsp_url: string
  sub_rtsp_url?: string | null
  target_width?: number | null
  target_height?: number | null
  target_fps?: number
  enabled?: boolean
  no_frame_timeout_sec?: number
}

export interface CameraUpdatePayload {
  name?: string
  rtsp_url?: string
  sub_rtsp_url?: string | null
  target_width?: number | null
  target_height?: number | null
  target_fps?: number
  enabled?: boolean
  no_frame_timeout_sec?: number
}

export interface CameraEventOut {
  id: number
  camera_id: number
  event_type: string
  severity: string
  message: string
  retry_attempt: number
  created_at: string
}

export interface EventPage {
  total: number
  items: CameraEventOut[]
}

export interface GpuMetrics {
  name: string
  utilization_percent: number
  memory_used_mb: number
  memory_total_mb: number
}

export interface SystemMetrics {
  timestamp: string
  cpu_percent: number
  cpu_count: number
  memory_percent: number
  memory_used_mb: number
  memory_total_mb: number
  platform: string
  gpus: GpuMetrics[]
}

export interface TelemetrySnapshotMessage {
  type: "telemetry_snapshot"
  timestamp: string
  system: SystemMetrics
  cameras: CameraRuntime[]
}

export interface CameraAlertMessage {
  type: "camera_alert"
  id: number | null
  camera_id: number
  camera_name: string
  event_type: string
  severity: string
  message: string
  retry_attempt: number
  created_at: string
}

export type TelemetryMessage = TelemetrySnapshotMessage | CameraAlertMessage
