import Hls from "hls.js"
import { Maximize2, Minimize2, RotateCw, VideoOff } from "lucide-react"
import { memo, useEffect, useRef, useState } from "react"
import {
  formatUptime,
  selectStreamKind,
  shouldDrawFrame,
  TILE_FPS_OPTIONS,
  type GridLayout,
  type TileFpsOption,
} from "../lib/fpsLimiter"
import { formatDelayOrAge } from "../lib/telemetryReducer"
import { startWhep, webrtcDelayMs, type WhepSession } from "../lib/whep"
import type { CameraOut, CameraRuntime } from "../types/api"
import { StatusBadge } from "./StatusBadge"

export type ProtocolPreference = "auto" | "webrtc" | "hls"

interface VideoTileProps {
  camera: CameraOut
  runtime: CameraRuntime
  layout: GridLayout
  protocol: ProtocolPreference
  isExpanded: boolean
  onToggleExpand: (cameraId: number) => void
  onReconnect: (cameraId: number) => void
}

export const VideoTile = memo(function VideoTile({
  camera,
  runtime,
  layout,
  protocol,
  isExpanded,
  onToggleExpand,
  onReconnect,
}: VideoTileProps) {
  const [tileFps, setTileFps] = useState<TileFpsOption>("auto")
  const [playerMode, setPlayerMode] = useState<"WebRTC" | "HLS" | null>(null)
  const [playerPhase, setPlayerPhase] = useState<"idle" | "loading" | "playing" | "error">("idle")
  const [playerError, setPlayerError] = useState<string | null>(null)
  const [clientDelayMs, setClientDelayMs] = useState<number | null>(null)
  const [canvasFps, setCanvasFps] = useState<number | null>(null)
  const [resolution, setResolution] = useState<string>("")
  const [attempt, setAttempt] = useState(0)

  const videoRef = useRef<HTMLVideoElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const tileFpsRef = useRef<TileFpsOption>(tileFps)
  const failuresRef = useRef(0)
  const prevStatusRef = useRef<string>(runtime.status)

  useEffect(() => {
    tileFpsRef.current = tileFps
    if (tileFps === "auto") {
      setCanvasFps(null)
    }
  }, [tileFps])

  // Automatically trigger player reload when backend transitions back to CONNECTED.
  useEffect(() => {
    if (prevStatusRef.current !== "CONNECTED" && runtime.status === "CONNECTED") {
      failuresRef.current = 0
      setAttempt((a) => a + 1)
    }
    prevStatusRef.current = runtime.status
  }, [runtime.status])

  const streamKind = selectStreamKind(layout, Boolean(camera.sub), isExpanded)
  const playback = streamKind === "sub" && camera.sub ? camera.sub : camera.main
  const webrtcUrl = playback.webrtc
  const hlsUrl = playback.hls

  useEffect(() => {
    const video = videoRef.current
    if (!video || !camera.enabled) {
      setPlayerPhase("idle")
      setPlayerMode(null)
      setPlayerError(camera.enabled ? null : "Camera disabled")
      return
    }

    let cancelled = false
    let whep: WhepSession | null = null
    let hls: Hls | null = null
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let statsTimer: ReturnType<typeof setInterval> | undefined
    let fallbackStarted = false
    let noDecodedVideoSamples = 0

    const scheduleRetry = (message: string) => {
      if (cancelled) return
      setPlayerPhase("error")
      setPlayerError(message)
      const delay = Math.min(15_000, 2000 * 2 ** Math.min(failuresRef.current++, 3))
      retryTimer = setTimeout(() => {
        if (!cancelled) setAttempt((a) => a + 1)
      }, delay)
    }

    const startHls = () => {
      if (cancelled) return
      fallbackStarted = true
      video.pause()
      video.srcObject = null
      video.removeAttribute("src")
      setPlayerMode("HLS")
      setPlayerPhase("loading")
      setPlayerError(null)
      if (Hls.isSupported()) {
        hls = new Hls({
          lowLatencyMode: true,
          liveSyncDurationCount: 2,
          maxBufferLength: 10,
          liveDurationInfinity: true,
        })
        hls.on(Hls.Events.ERROR, (_e, data) => {
          if (data.fatal) {
            hls?.destroy()
            hls = null
            scheduleRetry(`HLS: ${data.details}`)
          }
        })
        hls.loadSource(hlsUrl)
        hls.attachMedia(video)
        hls.on(Hls.Events.MANIFEST_PARSED, () => {
          video.play().catch(() => {})
        })
        statsTimer = setInterval(() => {
          const latency = hls?.latency
          if (latency != null && Number.isFinite(latency)) {
            setClientDelayMs(Math.round(latency * 1000))
          }
        }, 2000)
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = hlsUrl
        video.play().catch(() => {})
      } else {
        scheduleRetry("HLS not supported")
      }
    }

    const fallbackOrRetry = (message: string) => {
      if (cancelled) return
      clearInterval(statsTimer)
      statsTimer = undefined
      if (protocol === "auto" && !fallbackStarted) {
        whep?.close()
        whep = null
        startHls()
        return
      }
      if (protocol !== "auto") scheduleRetry(message)
    }

    const startWebRtc = async () => {
      setPlayerMode("WebRTC")
      setPlayerPhase("loading")
      setPlayerError(null)
      try {
        const session = await startWhep(webrtcUrl, video, 8000)
        if (cancelled) {
          session.close()
          return
        }
        whep = session
        video.play().catch(() => {})
        session.pc.addEventListener("connectionstatechange", () => {
          if (session.pc.connectionState === "failed" || session.pc.connectionState === "disconnected") {
            fallbackOrRetry("WebRTC disconnected")
          }
        })
        statsTimer = setInterval(async () => {
          const delay = await webrtcDelayMs(session.pc).catch(() => null)
          if (delay != null) setClientDelayMs(delay)
          if (video.videoWidth <= 2 || video.videoHeight <= 2) {
            noDecodedVideoSamples += 1
            if (noDecodedVideoSamples >= 3) {
              clearInterval(statsTimer)
              fallbackOrRetry("WebRTC connected without decodable video frames")
            }
          } else {
            noDecodedVideoSamples = 0
          }
        }, 2000)
      } catch (err) {
        if (cancelled) return
        fallbackOrRetry(err instanceof Error ? err.message : "WebRTC failed")
      }
    }

    if (protocol === "hls") {
      startHls()
    } else {
      void startWebRtc()
    }

    return () => {
      cancelled = true
      clearTimeout(retryTimer)
      clearInterval(statsTimer)
      whep?.close()
      hls?.destroy()
      video.removeAttribute("src")
      video.srcObject = null
    }
  }, [camera.enabled, webrtcUrl, hlsUrl, protocol, attempt])

  // Canvas per-tile FPS limiter loop (active only when tileFps !== "auto").
  useEffect(() => {
    if (tileFps === "auto") return
    let rafId = 0
    let lastDrawMs: number | null = null
    let windowStart = performance.now()
    let drawnCount = 0
    let ctx: CanvasRenderingContext2D | null = null

    const loop = (now: number) => {
      const video = videoRef.current
      const canvas = canvasRef.current
      if (video && canvas && video.videoWidth > 0 && video.videoHeight > 0) {
        const dpr = Math.min(window.devicePixelRatio || 1, 2)
        const targetW =
          canvas.clientWidth > 0
            ? Math.min(video.videoWidth, Math.max(1, Math.round(canvas.clientWidth * dpr)))
            : video.videoWidth
        const targetH = Math.max(
          1,
          Math.min(video.videoHeight, Math.round((targetW * video.videoHeight) / video.videoWidth)),
        )
        if (canvas.width !== targetW || canvas.height !== targetH) {
          canvas.width = targetW
          canvas.height = targetH
        }
        if (shouldDrawFrame(lastDrawMs, now, tileFpsRef.current)) {
          ctx ??= canvas.getContext("2d")
          if (ctx) {
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
            lastDrawMs = now
            drawnCount += 1
          }
        }
      }

      if (now - windowStart >= 1000) {
        const elapsedSec = (now - windowStart) / 1000
        setCanvasFps(Number((drawnCount / elapsedSec).toFixed(1)))
        drawnCount = 0
        windowStart = now
      }
      rafId = requestAnimationFrame(loop)
    }

    rafId = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(rafId)
  }, [tileFps])

  const useCanvas = tileFps !== "auto"
  const compact = layout >= 36 && !isExpanded
  const delayLabel = formatDelayOrAge(runtime.latency_ms, clientDelayMs, runtime.frame_age_ms)
  const fpsDisplay =
    tileFps === "auto"
      ? `${runtime.received_fps != null ? runtime.received_fps.toFixed(1) : "—"} fps`
      : tileFps === 0
        ? "Paused (0 fps)"
        : `${canvasFps != null ? canvasFps.toFixed(1) : tileFps} / ${runtime.received_fps != null ? runtime.received_fps.toFixed(1) : "—"} fps`

  return (
    <div className="flex flex-col overflow-hidden rounded border border-slate-300 bg-white">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-2.5 py-1.5">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-xs font-semibold text-slate-900" title={camera.name}>
            {camera.name}
          </span>
          <span className="rounded border border-slate-300 bg-white px-1 py-0.5 font-mono text-[10px] uppercase text-slate-600">
            {streamKind}
          </span>
          {!compact && <StatusBadge status={runtime.status} />}
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <label className="sr-only" htmlFor={`fps-${camera.id}`}>
            Grid FPS
          </label>
          <select
            id={`fps-${camera.id}`}
            title="Grid tile FPS limit"
            value={String(tileFps)}
            onChange={(e) => {
              const raw = e.target.value
              setTileFps(raw === "auto" ? "auto" : (Number(raw) as TileFpsOption))
            }}
            className="rounded border border-slate-300 bg-white px-1.5 py-0.5 text-[11px] font-medium text-slate-800"
          >
            {TILE_FPS_OPTIONS.map((opt) => (
              <option key={String(opt)} value={String(opt)}>
                {opt === "auto" ? "Auto FPS" : opt === 0 ? "Pause (0)" : `${opt} FPS`}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => {
              onReconnect(camera.id)
              failuresRef.current = 0
              setAttempt((a) => a + 1)
            }}
            title="Reconnect camera monitor and player"
            className="rounded border border-slate-300 bg-white p-1 text-slate-700 hover:bg-slate-100"
          >
            <RotateCw className="h-3 w-3" />
          </button>

          <button
            type="button"
            onClick={() => onToggleExpand(camera.id)}
            title={isExpanded ? "Return to grid" : "Expand 1x1 (main stream)"}
            className="rounded border border-slate-300 bg-white p-1 text-slate-700 hover:bg-slate-100"
          >
            {isExpanded ? <Minimize2 className="h-3 w-3" /> : <Maximize2 className="h-3 w-3" />}
          </button>
        </div>
      </div>

      {/* Video Surface */}
      <div className="relative aspect-video w-full bg-slate-950">
        <video
          ref={videoRef}
          muted
          autoPlay
          playsInline
          onPlaying={() => {
            failuresRef.current = 0
            setPlayerPhase("playing")
            setPlayerError(null)
            if (videoRef.current?.videoWidth) {
              setResolution(`${videoRef.current.videoWidth}x${videoRef.current.videoHeight}`)
            }
          }}
          onResize={() => {
            if (videoRef.current?.videoWidth) {
              setResolution(`${videoRef.current.videoWidth}x${videoRef.current.videoHeight}`)
            }
          }}
          className={
            useCanvas
              ? "pointer-events-none absolute inset-0 h-full w-full object-contain opacity-0"
              : "h-full w-full object-contain"
          }
        />

        {useCanvas && (
          <canvas
            ref={canvasRef}
            className="absolute inset-0 h-full w-full object-contain"
          />
        )}

        {(!camera.enabled || playerPhase === "error" || playerPhase === "loading") && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 bg-slate-950/75 px-3 text-center text-xs text-slate-200">
            <VideoOff className="h-4 w-4 text-slate-400" />
            <span>
              {!camera.enabled
                ? "Camera disabled"
                : playerPhase === "loading"
                  ? `Connecting (${playerMode ?? "WebRTC"})...`
                  : playerError ?? runtime.last_error ?? "Stream unavailable"}
            </span>
          </div>
        )}

        {playerPhase === "playing" && (
          <div className="pointer-events-none absolute bottom-1.5 left-1.5 rounded bg-slate-950/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-100 tabular-nums">
            {resolution || "Live"} · {playerMode ?? "WebRTC"}
          </div>
        )}
      </div>

      {/* Telemetry Footer */}
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-700 tabular-nums">
        <span>FPS: {fpsDisplay}</span>
        <span>Delay: {delayLabel}</span>
        <span>Up: {formatUptime(runtime.uptime_seconds)}</span>
        <span>Retry: {runtime.reconnect_count}</span>
      </div>
    </div>
  )
})
