import { Pencil, Plus, RotateCw, Trash2 } from "lucide-react"
import { StatusBadge } from "../components/StatusBadge"
import { formatUptime } from "../lib/fpsLimiter"
import { formatDelayOrAge } from "../lib/telemetryReducer"
import type { CameraOut, CameraRuntime } from "../types/api"

interface CamerasPageProps {
  cameras: CameraOut[]
  runtimeById: Record<number, CameraRuntime>
  onAdd: () => void
  onEdit: (camera: CameraOut) => void
  onToggleEnabled: (camera: CameraOut) => void
  onReconnect: (cameraId: number) => void
  onDelete: (camera: CameraOut) => void
}

export function CamerasPage({
  cameras,
  runtimeById,
  onAdd,
  onEdit,
  onToggleEnabled,
  onReconnect,
  onDelete,
}: CamerasPageProps) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between rounded border border-slate-200 bg-white px-4 py-2.5">
        <div>
          <h1 className="text-sm font-semibold text-slate-900">Camera Registry & Status</h1>
          <p className="text-xs text-slate-500">
            Create, configure, enable/disable, and hot-reload RTSP camera streams.
          </p>
        </div>
        <button
          type="button"
          onClick={onAdd}
          className="inline-flex items-center gap-1 rounded bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
        >
          <Plus className="h-3.5 w-3.5" />
          Add Camera
        </button>
      </div>

      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <th className="px-3 py-2">ID</th>
              <th className="px-3 py-2">Name & Source URLs</th>
              <th className="px-3 py-2">Target Config</th>
              <th className="px-3 py-2">Enabled</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">FPS (Recv / Src)</th>
              <th className="px-3 py-2">Delay / Age</th>
              <th className="px-3 py-2">Uptime</th>
              <th className="px-3 py-2">Retry</th>
              <th className="px-3 py-2">Last Error</th>
              <th className="px-3 py-2 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {cameras.length === 0 ? (
              <tr>
                <td colSpan={11} className="px-3 py-8 text-center text-slate-500">
                  No cameras registered.
                </td>
              </tr>
            ) : (
              cameras.map((cam) => {
                const rt = runtimeById[cam.id] ?? cam.runtime
                return (
                  <tr key={cam.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-mono text-slate-500">#{cam.id}</td>
                    <td className="px-3 py-2">
                      <div className="font-semibold text-slate-900">{cam.name}</div>
                      <div className="font-mono text-[11px] text-slate-600">{cam.rtsp_url}</div>
                      {cam.sub_rtsp_url && (
                        <div className="font-mono text-[11px] text-slate-400">
                          sub: {cam.sub_rtsp_url}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2 tabular-nums text-slate-700">
                      <div>
                        {cam.target_width && cam.target_height
                          ? `${cam.target_width}x${cam.target_height}`
                          : "Native"}{" "}
                        @ {cam.target_fps} fps
                      </div>
                      <div className="text-[11px] text-slate-400">
                        timeout {cam.no_frame_timeout_sec}s
                      </div>
                    </td>
                    <td className="px-3 py-2">
                      <button
                        type="button"
                        onClick={() => onToggleEnabled(cam)}
                        className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                          cam.enabled
                            ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                            : "border-slate-300 bg-slate-100 text-slate-600"
                        }`}
                      >
                        {cam.enabled ? "ON" : "OFF"}
                      </button>
                    </td>
                    <td className="px-3 py-2">
                      <StatusBadge status={rt.status} />
                    </td>
                    <td className="px-3 py-2 tabular-nums text-slate-800">
                      {rt.received_fps != null ? rt.received_fps.toFixed(1) : "—"} /{" "}
                      {rt.source_fps != null ? rt.source_fps.toFixed(1) : "—"}
                    </td>
                    <td className="px-3 py-2 tabular-nums text-slate-700">
                      {formatDelayOrAge(rt.latency_ms, null, rt.frame_age_ms)}
                    </td>
                    <td className="px-3 py-2 font-mono tabular-nums text-slate-700">
                      {formatUptime(rt.uptime_seconds)}
                    </td>
                    <td className="px-3 py-2 tabular-nums text-slate-700">
                      {rt.reconnect_count}
                    </td>
                    <td className="max-w-xs truncate px-3 py-2 text-[11px] text-rose-700" title={rt.last_error ?? ""}>
                      {rt.last_error ?? "—"}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => onReconnect(cam.id)}
                          disabled={!cam.enabled}
                          title="Reconnect"
                          className="rounded border border-slate-300 bg-white p-1 text-slate-700 hover:bg-slate-100 disabled:opacity-40"
                        >
                          <RotateCw className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onEdit(cam)}
                          title="Edit"
                          className="rounded border border-slate-300 bg-white p-1 text-slate-700 hover:bg-slate-100"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => onDelete(cam)}
                          title="Delete"
                          className="rounded border border-rose-200 bg-white p-1 text-rose-700 hover:bg-rose-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
