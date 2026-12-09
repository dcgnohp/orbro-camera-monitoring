import assert from "node:assert/strict"
import test from "node:test"
import { formatUptime, frameIntervalMs, selectStreamKind, shouldDrawFrame } from "../src/lib/fpsLimiter.ts"

test("fpsLimiter: auto always draws, paused (0) never draws", () => {
  assert.equal(frameIntervalMs("auto"), null)
  assert.equal(frameIntervalMs(0), Infinity)
  assert.equal(shouldDrawFrame(1000, 1001, "auto"), true)
  assert.equal(shouldDrawFrame(null, 1000, 0), false)
  assert.equal(shouldDrawFrame(1000, 5000, 0), false)
})

test("fpsLimiter: respects target FPS interval (10 FPS -> 100 ms)", () => {
  assert.equal(shouldDrawFrame(null, 0, 10), true)
  assert.equal(shouldDrawFrame(1000, 1050, 10), false)
  assert.equal(shouldDrawFrame(1000, 1099.6, 10), true)
  assert.equal(shouldDrawFrame(1000, 1100, 10), true)
})

test("streamSelector: uses sub on 4x4/6x6 when available, main on 1x1 or when expanded", () => {
  assert.equal(selectStreamKind(16, true, false), "sub")
  assert.equal(selectStreamKind(36, true, false), "sub")
  assert.equal(selectStreamKind(16, false, false), "main")
  assert.equal(selectStreamKind(16, true, true), "main")
  assert.equal(selectStreamKind(1, true, false), "main")
  assert.equal(selectStreamKind(4, true, false), "main")
})

test("formatUptime: formats seconds into HH:MM:SS safely", () => {
  assert.equal(formatUptime(null), "00:00:00")
  assert.equal(formatUptime(-5), "00:00:00")
  assert.equal(formatUptime(65), "00:01:05")
  assert.equal(formatUptime(3661), "01:01:01")
})
