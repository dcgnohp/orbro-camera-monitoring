export type GridLayout = 1 | 4 | 9 | 16 | 36
export type TileFpsOption = "auto" | 0 | 1 | 5 | 10 | 15 | 25 | 30

export const GRID_LAYOUTS: readonly GridLayout[] = [1, 4, 9, 16, 36]
export const TILE_FPS_OPTIONS: readonly TileFpsOption[] = ["auto", 30, 25, 15, 10, 5, 1, 0]

export function frameIntervalMs(targetFps: TileFpsOption): number | null {
  if (targetFps === "auto") return null
  if (targetFps <= 0) return Infinity
  return 1000 / targetFps
}

export function shouldDrawFrame(
  lastDrawMs: number | null,
  nowMs: number,
  targetFps: TileFpsOption,
): boolean {
  if (targetFps === "auto") return true
  if (targetFps <= 0) return false
  if (lastDrawMs === null) return true
  const interval = 1000 / targetFps
  // Slight 0.5 ms tolerance avoids skipping frames due to rAF jitter near exact intervals.
  return nowMs - lastDrawMs >= interval - 0.5
}

export function selectStreamKind(
  layout: GridLayout,
  hasSubStream: boolean,
  forceMain = false,
): "main" | "sub" {
  if (forceMain || layout <= 1) return "main"
  if (layout >= 16 && hasSubStream) return "sub"
  return "main"
}

export function formatUptime(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return "00:00:00"
  const total = Math.floor(seconds)
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  return [hrs, mins, secs].map((v) => String(v).padStart(2, "0")).join(":")
}
