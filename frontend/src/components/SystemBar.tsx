import { Cpu, HardDrive, Monitor } from "lucide-react"
import type { WsState } from "../hooks/useTelemetry"
import type { SystemMetrics } from "../types/api"

interface SystemBarProps {
  system: SystemMetrics | null
  wsState: WsState
  connectedCameras: number
  totalCameras: number
}

function barColor(percent: number): string {
  if (percent >= 90) return "bg-rose-600"
  if (percent >= 75) return "bg-amber-500"
  return "bg-slate-800"
}

export function SystemBar({ system, wsState, connectedCameras, totalCameras }: SystemBarProps) {
  const gpu = system?.gpus?.[0]
  const wsBadge =
    wsState === "connected"
      ? "bg-emerald-50 text-emerald-800 border-emerald-200"
      : wsState === "connecting"
        ? "bg-sky-50 text-sky-800 border-sky-200"
        : "bg-amber-50 text-amber-800 border-amber-200"

  return (
    <div className="grid grid-cols-1 gap-2 border-b border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-700 sm:grid-cols-2 lg:grid-cols-4">
      <div className="flex items-center justify-between gap-3 rounded border border-slate-200 bg-slate-50 px-3 py-1.5">
        <div className="flex items-center gap-2 font-medium text-slate-800">
          <Cpu className="h-3.5 w-3.5 text-slate-500" />
          <span>CPU</span>
          {system && <span className="text-[11px] font-normal text-slate-500">({system.cpu_count}T)</span>}
        </div>
        <div className="flex items-center gap-2 tabular-nums">
          <div className="h-1.5 w-16 overflow-hidden rounded bg-slate-200">
            <div
              className={`h-full ${barColor(system?.cpu_percent ?? 0)}`}
              style={{ width: `${Math.min(100, system?.cpu_percent ?? 0)}%` }}
            />
          </div>
          <span className="w-11 text-right font-semibold">
            {system ? `${system.cpu_percent.toFixed(1)}%` : "—"}
          </span>
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 rounded border border-slate-200 bg-slate-50 px-3 py-1.5">
        <div className="flex items-center gap-2 font-medium text-slate-800">
          <HardDrive className="h-3.5 w-3.5 text-slate-500" />
          <span>RAM</span>
          {system && (
            <span className="text-[11px] font-normal text-slate-500 tabular-nums">
              {Math.round(system.memory_used_mb)} / {Math.round(system.memory_total_mb)} MB
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 tabular-nums">
          <div className="h-1.5 w-14 overflow-hidden rounded bg-slate-200">
            <div
              className={`h-full ${barColor(system?.memory_percent ?? 0)}`}
              style={{ width: `${Math.min(100, system?.memory_percent ?? 0)}%` }}
            />
          </div>
          <span className="w-11 text-right font-semibold">
            {system ? `${system.memory_percent.toFixed(1)}%` : "—"}
          </span>
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 rounded border border-slate-200 bg-slate-50 px-3 py-1.5">
        <div className="flex items-center gap-2 truncate font-medium text-slate-800">
          <Monitor className="h-3.5 w-3.5 shrink-0 text-slate-500" />
          <span className="truncate" title={gpu?.name ?? "No NVIDIA GPU"}>
            {gpu ? gpu.name : "GPU: N/A"}
          </span>
        </div>
        <div className="shrink-0 tabular-nums">
          {gpu ? (
            <span className="font-semibold">
              {gpu.utilization_percent.toFixed(0)}% · {Math.round(gpu.memory_used_mb)}/{Math.round(gpu.memory_total_mb)} MB
            </span>
          ) : (
            <span className="text-slate-400">Fallback CPU</span>
          )}
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 rounded border border-slate-200 bg-slate-50 px-3 py-1.5">
        <span className="font-medium text-slate-800 tabular-nums">
          Streams: <span className="font-semibold">{connectedCameras}</span> / {totalCameras} online
        </span>
        <span className={`rounded border px-2 py-0.5 text-[11px] font-medium ${wsBadge}`}>
          WS {wsState}
        </span>
      </div>
    </div>
  )
}
