import type {
  CameraCreatePayload,
  CameraOut,
  CameraRuntime,
  CameraUpdatePayload,
  EventPage,
  SystemMetrics,
} from "../types/api"

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  })
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const data = await response.json()
      if (typeof data?.detail === "string") {
        detail = data.detail
      } else if (Array.isArray(data?.detail)) {
        detail = data.detail.map((item: { msg?: string }) => item.msg ?? JSON.stringify(item)).join("; ")
      }
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail)
  }
  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

export const api = {
  listCameras: () => request<CameraOut[]>("/api/v1/cameras"),
  createCamera: (payload: CameraCreatePayload) =>
    request<CameraOut>("/api/v1/cameras", { method: "POST", body: JSON.stringify(payload) }),
  updateCamera: (id: number, payload: CameraUpdatePayload) =>
    request<CameraOut>(`/api/v1/cameras/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  deleteCamera: (id: number) =>
    request<void>(`/api/v1/cameras/${id}`, { method: "DELETE" }),
  reconnectCamera: (id: number) =>
    request<{ status: string }>(`/api/v1/cameras/${id}/reconnect`, { method: "POST" }),
  getCameraStatus: (id: number) =>
    request<CameraRuntime>(`/api/v1/cameras/${id}/status`),
  listEvents: (params: { camera_id?: number; severity?: string; limit?: number; offset?: number } = {}) => {
    const query = new URLSearchParams()
    if (params.camera_id != null) query.set("camera_id", String(params.camera_id))
    if (params.severity) query.set("severity", params.severity)
    if (params.limit != null) query.set("limit", String(params.limit))
    if (params.offset != null) query.set("offset", String(params.offset))
    const qs = query.toString()
    return request<EventPage>(`/api/v1/events${qs ? `?${qs}` : ""}`)
  },
  getSystemMetrics: () => request<SystemMetrics>("/api/v1/metrics/system"),
}
