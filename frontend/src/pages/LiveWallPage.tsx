import { ChevronLeft, ChevronRight, Plus } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { VideoTile, type ProtocolPreference } from "../components/VideoTile"
import { GRID_LAYOUTS, type GridLayout } from "../lib/fpsLimiter"
import type { CameraOut, CameraRuntime } from "../types/api"

interface LiveWallPageProps {
  cameras: CameraOut[]
  runtimeById: Record<number, CameraRuntime>
  onAddCamera: () => void
  onReconnect: (cameraId: number) => void
}

const GRID_CLASS: Record<GridLayout, string> = {
  1: "grid-cols-1",
  4: "grid-cols-1 sm:grid-cols-2",
  9: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3",
  16: "grid-cols-1 sm:grid-cols-2 lg:grid-cols-4",
  36: "grid-cols-2 sm:grid-cols-3 lg:grid-cols-6",
}

function layoutLabel(layout: GridLayout): string {
  const side = Math.sqrt(layout)
  return `${side}x${side}`
}

export function LiveWallPage({
  cameras,
  runtimeById,
  onAddCamera,
  onReconnect,
}: LiveWallPageProps) {
  const [layout, setLayout] = useState<GridLayout>(16)
  const [page, setPage] = useState(1)
  const [protocol, setProtocol] = useState<ProtocolPreference>("auto")
  const [expandedId, setExpandedId] = useState<number | null>(null)

  const totalPages = Math.max(1, Math.ceil(cameras.length / layout))
  useEffect(() => {
    if (page > totalPages) setPage(totalPages)
  }, [page, totalPages])

  const handleToggleExpand = useCallback((cameraId: number) => {
    setExpandedId((prev) => (prev === cameraId ? null : cameraId))
  }, [])

  const expandedCamera = expandedId != null ? cameras.find((c) => c.id === expandedId) ?? null : null
  const visibleCameras = expandedCamera
    ? [expandedCamera]
    : cameras.slice((page - 1) * layout, page * layout)

  const effectiveLayout: GridLayout = expandedCamera ? 1 : layout

  return (
    <div className="space-y-3">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center overflow-hidden rounded border border-slate-300">
            {GRID_LAYOUTS.map((l) => (
              <button
                key={l}
                type="button"
                onClick={() => {
                  setExpandedId(null)
                  setLayout(l)
                  setPage(1)
                }}
                className={`border-r border-slate-300 px-2.5 py-1 font-medium last:border-r-0 ${
                  !expandedCamera && layout === l
                    ? "bg-slate-900 text-white"
                    : "bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {layoutLabel(l)}
              </button>
            ))}
          </div>

          <select
            aria-label="Stream transport protocol"
            value={protocol}
            onChange={(e) => setProtocol(e.target.value as ProtocolPreference)}
            className="rounded border border-slate-300 bg-white px-2 py-1 font-medium text-slate-700"
          >
            <option value="auto">Auto (WebRTC -&gt; HLS)</option>
            <option value="webrtc">WebRTC only</option>
            <option value="hls">LL-HLS only</option>
          </select>

          {!expandedCamera && cameras.length > 0 && (
            <div className="flex items-center gap-1 rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 tabular-nums">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded p-0.5 text-slate-700 hover:bg-slate-200 disabled:opacity-40"
                aria-label="Previous page"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </button>
              <span className="px-1 font-medium text-slate-700">
                Page {page} / {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="rounded p-0.5 text-slate-700 hover:bg-slate-200 disabled:opacity-40"
                aria-label="Next page"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {expandedCamera && (
            <button
              type="button"
              onClick={() => setExpandedId(null)}
              className="rounded border border-slate-300 bg-slate-100 px-2.5 py-1 font-medium text-slate-800 hover:bg-slate-200"
            >
              Back to {layoutLabel(layout)} Grid
            </button>
          )}
        </div>

        <div className="flex items-center gap-2">
          <span className="text-slate-500 tabular-nums">
            Showing {visibleCameras.length} of {cameras.length} cameras
          </span>
          <button
            type="button"
            onClick={onAddCamera}
            className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 font-medium text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Camera
          </button>
        </div>
      </div>

      {/* Empty State */}
      {cameras.length === 0 ? (
        <div className="rounded border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-600">
          No cameras registered yet. Click <strong>Add Camera</strong> to register an RTSP source from the local simulator.
        </div>
      ) : (
        <div className={`grid gap-2.5 ${GRID_CLASS[effectiveLayout]}`}>
          {visibleCameras.map((camera) => (
            <VideoTile
              key={camera.id}
              camera={camera}
              runtime={runtimeById[camera.id] ?? camera.runtime}
              layout={effectiveLayout}
              protocol={protocol}
              isExpanded={expandedId === camera.id}
              onToggleExpand={handleToggleExpand}
              onReconnect={onReconnect}
            />
          ))}
        </div>
      )}
    </div>
  )
}
