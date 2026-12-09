import { X } from "lucide-react"
import { useState, type FormEvent } from "react"
import type { CameraCreatePayload, CameraOut } from "../types/api"

interface CameraFormModalProps {
  initial: CameraOut | null
  onClose: () => void
  onSubmit: (payload: CameraCreatePayload, editingId?: number) => Promise<void>
}

export function CameraFormModal({ initial, onClose, onSubmit }: CameraFormModalProps) {
  const [name, setName] = useState(initial?.name ?? "")
  const [rtspUrl, setRtspUrl] = useState(initial?.rtsp_url ?? "rtsp://127.0.0.1:8654/sim-1-main")
  const [subRtspUrl, setSubRtspUrl] = useState(initial?.sub_rtsp_url ?? "")
  const [targetWidth, setTargetWidth] = useState(initial?.target_width ? String(initial.target_width) : "1280")
  const [targetHeight, setTargetHeight] = useState(initial?.target_height ? String(initial.target_height) : "720")
  const [targetFps, setTargetFps] = useState(String(initial?.target_fps ?? 25))
  const [timeoutSec, setTimeoutSec] = useState(String(initial?.no_frame_timeout_sec ?? 5))
  const [enabled, setEnabled] = useState(initial?.enabled ?? true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const payload: CameraCreatePayload = {
        name: name.trim(),
        rtsp_url: rtspUrl.trim(),
        sub_rtsp_url: subRtspUrl.trim() || null,
        target_width: targetWidth.trim() ? Number(targetWidth) : null,
        target_height: targetHeight.trim() ? Number(targetHeight) : null,
        target_fps: Number(targetFps) || 25,
        no_frame_timeout_sec: Number(timeoutSec) || 5,
        enabled,
      }
      await onSubmit(payload, initial?.id)
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save camera")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4">
      <div className="w-full max-w-lg rounded border border-slate-300 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-900">
            {initial ? `Edit Camera #${initial.id}` : "Register Camera"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3 p-4 text-xs">
          {error && (
            <div className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
              {error}
            </div>
          )}

          <div>
            <label className="mb-1 block font-medium text-slate-700">Camera Name</label>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Camera 01"
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
            />
          </div>

          <div>
            <label className="mb-1 block font-medium text-slate-700">Main RTSP URL</label>
            <input
              required
              value={rtspUrl}
              onChange={(e) => setRtspUrl(e.target.value)}
              placeholder="rtsp://127.0.0.1:8654/sim-1-main"
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono text-slate-900"
            />
          </div>

          <div>
            <label className="mb-1 block font-medium text-slate-700">Substream RTSP URL (Optional)</label>
            <input
              value={subRtspUrl}
              onChange={(e) => setSubRtspUrl(e.target.value)}
              placeholder="rtsp://127.0.0.1:8654/sim-1-sub"
              className="w-full rounded border border-slate-300 px-2.5 py-1.5 font-mono text-slate-900"
            />
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <label className="mb-1 block font-medium text-slate-700">Width</label>
              <input
                type="number"
                min={16}
                max={7680}
                value={targetWidth}
                onChange={(e) => setTargetWidth(e.target.value)}
                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-700">Height</label>
              <input
                type="number"
                min={16}
                max={4320}
                value={targetHeight}
                onChange={(e) => setTargetHeight(e.target.value)}
                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-700">Target FPS</label>
              <input
                type="number"
                min={1}
                max={60}
                value={targetFps}
                onChange={(e) => setTargetFps(e.target.value)}
                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
              />
            </div>
            <div>
              <label className="mb-1 block font-medium text-slate-700">Timeout (s)</label>
              <input
                type="number"
                step="0.5"
                min={1}
                max={120}
                value={timeoutSec}
                onChange={(e) => setTimeoutSec(e.target.value)}
                className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-slate-900"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 pt-1 font-medium text-slate-800">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300"
            />
            Enable stream monitoring immediately
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-200 pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? "Saving..." : initial ? "Save & Apply" : "Create Camera"}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
