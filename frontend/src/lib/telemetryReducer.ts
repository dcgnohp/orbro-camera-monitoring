import type { CameraAlertMessage, CameraOut, CameraRuntime, TelemetrySnapshotMessage } from "../types/api"

export function mergeTelemetrySnapshot(
  cameras: CameraOut[],
  snapshot: TelemetrySnapshotMessage,
): CameraOut[] {
  const runtimeById = new Map<number, CameraRuntime>(
    snapshot.cameras.map((item) => [item.camera_id, item]),
  )
  return cameras.map((cam) => {
    const next = runtimeById.get(cam.id)
    return next ? { ...cam, runtime: next } : cam
  })
}

export function buildRuntimeMap(
  cameras: CameraOut[],
  snapshot: TelemetrySnapshotMessage | null,
): Map<number, CameraRuntime> {
  const map = new Map<number, CameraRuntime>()
  for (const cam of cameras) {
    map.set(cam.id, cam.runtime)
  }
  if (snapshot) {
    for (const item of snapshot.cameras) {
      map.set(item.camera_id, item)
    }
  }
  return map
}

export function appendAlert(
  alerts: CameraAlertMessage[],
  alert: CameraAlertMessage,
  maxItems = 20,
): CameraAlertMessage[] {
  const next = [alert, ...alerts]
  return next.length > maxItems ? next.slice(0, maxItems) : next
}

export function formatDelayOrAge(
  backendLatencyMs: number | null | undefined,
  clientDelayMs: number | null | undefined,
  frameAgeMs: number | null | undefined,
): string {
  if (backendLatencyMs != null && Number.isFinite(backendLatencyMs)) {
    return `${Math.round(backendLatencyMs)} ms`
  }
  if (clientDelayMs != null && Number.isFinite(clientDelayMs)) {
    return `buf ${Math.round(clientDelayMs)} ms`
  }
  if (frameAgeMs != null && Number.isFinite(frameAgeMs)) {
    return `age ${Math.round(frameAgeMs)} ms`
  }
  return "—"
}
