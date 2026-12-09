import { useEffect, useRef, useState } from "react"
import { appendAlert } from "../lib/telemetryReducer"
import type {
  CameraAlertMessage,
  CameraRuntime,
  SystemMetrics,
  TelemetryMessage,
} from "../types/api"

export type WsState = "connecting" | "connected" | "reconnecting"

export function useTelemetry() {
  const [wsState, setWsState] = useState<WsState>("connecting")
  const [system, setSystem] = useState<SystemMetrics | null>(null)
  const [runtimeById, setRuntimeById] = useState<Record<number, CameraRuntime>>({})
  const [alerts, setAlerts] = useState<CameraAlertMessage[]>([])
  const [alertSeq, setAlertSeq] = useState(0)
  const [lastUpdated, setLastUpdated] = useState<string | null>(null)
  const attemptsRef = useRef(0)

  useEffect(() => {
    let closed = false
    let ws: WebSocket | null = null
    let timer: ReturnType<typeof setTimeout> | undefined

    const connect = () => {
      if (closed) return
      setWsState(attemptsRef.current === 0 ? "connecting" : "reconnecting")
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:"
      ws = new WebSocket(`${protocol}//${window.location.host}/ws/telemetry`)

      ws.onopen = () => {
        attemptsRef.current = 0
        setWsState("connected")
      }

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data) as TelemetryMessage
          if (msg.type === "telemetry_snapshot") {
            setSystem(msg.system)
            setLastUpdated(msg.timestamp)
            const next: Record<number, CameraRuntime> = {}
            for (const cam of msg.cameras) {
              next[cam.camera_id] = cam
            }
            setRuntimeById(next)
          } else if (msg.type === "camera_alert") {
            setAlerts((prev) => appendAlert(prev, msg, 15))
            setAlertSeq((n) => n + 1)
          }
        } catch {
          // ignore malformed WS frames
        }
      }

      ws.onclose = () => {
        if (closed) return
        setWsState("reconnecting")
        const delay = Math.min(15000, 1000 * 2 ** Math.min(attemptsRef.current++, 4))
        timer = setTimeout(connect, delay)
      }

      ws.onerror = () => {
        ws?.close()
      }
    }

    connect()
    return () => {
      closed = true
      clearTimeout(timer)
      ws?.close()
    }
  }, [])

  const dismissAlert = (index: number) => {
    setAlerts((prev) => prev.filter((_, i) => i !== index))
  }

  return { wsState, system, runtimeById, alerts, alertSeq, lastUpdated, dismissAlert }
}
