interface StatusBadgeProps {
  status: string
}

const STYLE_MAP: Record<string, { bg: string; dot: string; label: string }> = {
  CONNECTED: {
    bg: "bg-emerald-50 text-emerald-800 border-emerald-200",
    dot: "bg-emerald-600",
    label: "Connected",
  },
  CONNECTING: {
    bg: "bg-sky-50 text-sky-800 border-sky-200",
    dot: "bg-sky-600",
    label: "Connecting",
  },
  RECONNECTING: {
    bg: "bg-amber-50 text-amber-800 border-amber-200",
    dot: "bg-amber-600",
    label: "Reconnecting",
  },
  DISCONNECTED: {
    bg: "bg-rose-50 text-rose-800 border-rose-200",
    dot: "bg-rose-600",
    label: "Disconnected",
  },
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const normalized = status.toUpperCase()
  const style = STYLE_MAP[normalized] ?? {
    bg: "bg-slate-100 text-slate-700 border-slate-300",
    dot: "bg-slate-500",
    label: status,
  }

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs font-medium whitespace-nowrap ${style.bg}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />
      {style.label}
    </span>
  )
}
