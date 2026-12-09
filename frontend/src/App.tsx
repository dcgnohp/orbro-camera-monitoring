import { AlertTriangle, Bell, Camera as CameraIcon, LayoutGrid, X } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { api } from "./api/client"
import { CameraFormModal } from "./components/CameraFormModal"
import { SystemBar } from "./components/SystemBar"
import { useTelemetry } from "./hooks/useTelemetry"
import { CamerasPage } from "./pages/CamerasPage"
import { EventsPage } from "./pages/EventsPage"
import { LiveWallPage } from "./pages/LiveWallPage"
import type { CameraCreatePayload, CameraOut } from "./types/api"

type Tab = "live" | "cameras" | "events"

export function App() {
  const [tab, setTab] = useState<Tab>("live")
  const [cameras, setCameras] = useState<CameraOut[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [modalCamera, setModalCamera] = useState<CameraOut | "new" | null>(null)

  const { wsState, system, runtimeById, alerts, alertSeq, dismissAlert } = useTelemetry()

  const loadCameras = useCallback(async () => {
    try {
      const list = await api.listCameras()
      setCameras(list)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load cameras")
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadCameras()
  }, [loadCameras])

  const handleSaveCamera = async (payload: CameraCreatePayload, editingId?: number) => {
    if (editingId != null) {
      await api.updateCamera(editingId, payload)
    } else {
      await api.createCamera(payload)
    }
    await loadCameras()
  }

  const handleToggleEnabled = async (camera: CameraOut) => {
    await api.updateCamera(camera.id, { enabled: !camera.enabled })
    await loadCameras()
  }

  const handleReconnect = useCallback(async (cameraId: number) => {
    try {
      await api.reconnectCamera(cameraId)
    } catch {
      // Ignore if disabled; runtime state will reflect status.
    }
  }, [])

  const handleDelete = async (camera: CameraOut) => {
    await api.deleteCamera(camera.id)
    await loadCameras()
  }

  const connectedCount = cameras.filter(
    (c) => (runtimeById[c.id]?.status ?? c.runtime.status) === "CONNECTED",
  ).length

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      {/* Header Navigation */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="font-mono text-sm font-bold tracking-tight text-slate-900">
            ORBRO NVR
          </span>
          <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">
            B1 Stream Monitor
          </span>
        </div>

        <nav className="flex items-center gap-1 text-xs">
          <button
            type="button"
            onClick={() => setTab("live")}
            className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 font-medium ${
              tab === "live"
                ? "bg-slate-900 text-white"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5" />
            Live Wall
          </button>
          <button
            type="button"
            onClick={() => setTab("cameras")}
            className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 font-medium ${
              tab === "cameras"
                ? "bg-slate-900 text-white"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            <CameraIcon className="h-3.5 w-3.5" />
            Cameras ({cameras.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("events")}
            className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 font-medium ${
              tab === "events"
                ? "bg-slate-900 text-white"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            <Bell className="h-3.5 w-3.5" />
            Events
            {alerts.length > 0 && (
              <span className="rounded bg-rose-600 px-1.5 py-0.5 text-[10px] text-white tabular-nums">
                {alerts.length}
              </span>
            )}
          </button>
        </nav>
      </header>

      <SystemBar
        system={system}
        wsState={wsState}
        connectedCameras={connectedCount}
        totalCameras={cameras.length}
      />

      <main className="mx-auto max-w-[1600px] p-4">
        {error && (
          <div className="mb-3 rounded border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
            {error}
          </div>
        )}

        {loading ? (
          <div className="rounded border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
            Loading cameras...
          </div>
        ) : tab === "live" ? (
          <LiveWallPage
            cameras={cameras}
            runtimeById={runtimeById}
            onAddCamera={() => setModalCamera("new")}
            onReconnect={handleReconnect}
          />
        ) : tab === "cameras" ? (
          <CamerasPage
            cameras={cameras}
            runtimeById={runtimeById}
            onAdd={() => setModalCamera("new")}
            onEdit={(cam) => setModalCamera(cam)}
            onToggleEnabled={handleToggleEnabled}
            onReconnect={handleReconnect}
            onDelete={handleDelete}
          />
        ) : (
          <EventsPage cameras={cameras} liveAlertVersion={alertSeq} />
        )}
      </main>

      {/* Realtime Alert Toasts */}
      {alerts.length > 0 && (
        <div className="fixed right-4 bottom-4 z-40 flex w-80 flex-col gap-2">
          {alerts.slice(0, 3).map((alert, idx) => (
            <div
              key={`${alert.created_at}-${alert.camera_id}-${idx}`}
              className={`flex items-start justify-between gap-2 rounded border px-3 py-2 text-xs shadow-sm ${
                alert.severity === "critical"
                  ? "border-rose-300 bg-rose-50 text-rose-900"
                  : alert.severity === "warning"
                    ? "border-amber-300 bg-amber-50 text-amber-900"
                    : "border-emerald-300 bg-emerald-50 text-emerald-900"
              }`}
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <div>
                  <div className="font-semibold">
                    {alert.camera_name} · {alert.event_type}
                  </div>
                  <div className="text-[11px] opacity-90">{alert.message}</div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => dismissAlert(idx)}
                className="rounded p-0.5 hover:bg-black/5"
                aria-label="Dismiss alert"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      {modalCamera && (
        <CameraFormModal
          initial={modalCamera === "new" ? null : modalCamera}
          onClose={() => setModalCamera(null)}
          onSubmit={handleSaveCamera}
        />
      )}
    </div>
  )
}
export default App
