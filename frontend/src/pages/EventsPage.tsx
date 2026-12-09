import { RefreshCw } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import { api } from "../api/client"
import type { CameraEventOut, CameraOut } from "../types/api"

interface EventsPageProps {
  cameras: CameraOut[]
  liveAlertVersion: number
}

const SEVERITY_CLASS: Record<string, string> = {
  critical: "border-rose-200 bg-rose-50 text-rose-800",
  warning: "border-amber-200 bg-amber-50 text-amber-800",
  info: "border-emerald-200 bg-emerald-50 text-emerald-800",
}

const PAGE_SIZE = 25

export function EventsPage({ cameras, liveAlertVersion }: EventsPageProps) {
  const [cameraId, setCameraId] = useState<string>("")
  const [severity, setSeverity] = useState<string>("")
  const [offset, setOffset] = useState(0)
  const [total, setTotal] = useState(0)
  const [items, setItems] = useState<CameraEventOut[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const cameraNames = new Map(cameras.map((c) => [c.id, c.name]))

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const page = await api.listEvents({
        camera_id: cameraId ? Number(cameraId) : undefined,
        severity: severity || undefined,
        limit: PAGE_SIZE,
        offset,
      })
      setTotal(page.total)
      setItems(page.items)
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch events")
    } finally {
      setLoading(false)
    }
  }, [cameraId, severity, offset])

  useEffect(() => {
    void load()
  }, [load, liveAlertVersion])

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white px-4 py-2.5 text-xs">
        <div>
          <h1 className="text-sm font-semibold text-slate-900">Camera Incident & Event Log</h1>
          <p className="text-slate-500">
            Persisted state transitions, no-frame timeouts, and recovery events ({total} total).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by camera"
            value={cameraId}
            onChange={(e) => {
              setCameraId(e.target.value)
              setOffset(0)
            }}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-800"
          >
            <option value="">All cameras</option>
            {cameras.map((c) => (
              <option key={c.id} value={String(c.id)}>
                #{c.id} {c.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by severity"
            value={severity}
            onChange={(e) => {
              setSeverity(e.target.value)
              setOffset(0)
            }}
            className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-800"
          >
            <option value="">All severities</option>
            <option value="critical">critical</option>
            <option value="warning">warning</option>
            <option value="info">info</option>
          </select>

          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2.5 py-1 font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </div>
      )}

      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wide text-slate-600">
              <th className="px-3 py-2">Time (UTC)</th>
              <th className="px-3 py-2">Camera</th>
              <th className="px-3 py-2">Event</th>
              <th className="px-3 py-2">Severity</th>
              <th className="px-3 py-2">Retry #</th>
              <th className="px-3 py-2">Message</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {items.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-8 text-center text-slate-500">
                  No matching events recorded.
                </td>
              </tr>
            ) : (
              items.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                    {new Date(ev.created_at).toISOString()}
                  </td>
                  <td className="px-3 py-2 font-medium text-slate-900">
                    #{ev.camera_id} {cameraNames.get(ev.camera_id) ?? ""}
                  </td>
                  <td className="px-3 py-2 font-mono text-slate-800">{ev.event_type}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`inline-block rounded border px-2 py-0.5 text-[11px] font-medium ${
                        SEVERITY_CLASS[ev.severity] ?? "border-slate-200 bg-slate-50 text-slate-700"
                      }`}
                    >
                      {ev.severity}
                    </span>
                  </td>
                  <td className="px-3 py-2 tabular-nums text-slate-700">{ev.retry_attempt}</td>
                  <td className="px-3 py-2 text-slate-700">{ev.message}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between rounded border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600 tabular-nums">
          <span>
            Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
              className="rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={offset + PAGE_SIZE >= total}
              onClick={() => setOffset((o) => o + PAGE_SIZE)}
              className="rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
