"""Verify actual browser playback, grid paging, and the per-tile FPS control."""

import argparse
import asyncio
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

import httpx
import websockets


class DevToolsPage:
    def __init__(self, socket: websockets.ClientConnection) -> None:
        self.socket = socket
        self.next_id = 0
        self.exceptions: list[str] = []
        self.browser_logs: list[dict] = []
        self.network_failures: list[dict] = []
        self.http_errors: list[dict] = []

    async def command(self, method: str, params: dict | None = None) -> dict:
        self.next_id += 1
        command_id = self.next_id
        await self.socket.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))
        while True:
            message = json.loads(await self.socket.recv())
            if message.get("method") == "Runtime.exceptionThrown":
                details = message.get("params", {}).get("exceptionDetails", {})
                self.exceptions.append(details.get("text", "Uncaught browser exception"))
            elif message.get("method") == "Log.entryAdded":
                entry = message.get("params", {}).get("entry", {})
                if entry.get("level") in {"error", "warning"}:
                    self.browser_logs.append({"level": entry.get("level"), "text": entry.get("text", "")})
            elif message.get("method") == "Network.loadingFailed":
                self.network_failures.append(message.get("params", {}))
            elif message.get("method") == "Network.responseReceived":
                response = message.get("params", {}).get("response", {})
                if response.get("status", 0) >= 400:
                    self.http_errors.append({"status": response["status"], "url": response.get("url")})
            if message.get("id") == command_id:
                if "error" in message:
                    raise RuntimeError(message["error"].get("message", "DevTools command failed"))
                return message.get("result", {})

    async def evaluate(self, expression: str) -> object:
        result = await self.command("Runtime.evaluate", {
            "expression": expression,
            "awaitPromise": True,
            "returnByValue": True,
        })
        if result.get("exceptionDetails"):
            raise RuntimeError(result["exceptionDetails"].get("text", "Browser evaluation failed"))
        return result.get("result", {}).get("value")


async def wait_for(page: DevToolsPage, expression: str, timeout: float, description: str) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = await page.evaluate(expression)
        if value:
            return value
        await asyncio.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for {description}")


async def verify(out_path: Path, screenshot_path: Path, browser_path: Path) -> dict:
    prefix = f"Browser Verify {uuid.uuid4().hex[:8]}"
    camera_ids: list[int] = []
    chrome: subprocess.Popen | None = None
    profile_path: Path | None = None
    report: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "scenario": "browser-video-wall",
        "browser": str(browser_path),
        "checks": {},
    }

    try:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as client:
            current = (await client.get("/api/v1/cameras")).json()
            count = max(0, 9 - len(current))
            for index in range(count):
                source = index % 4 + 1
                response = await client.post("/api/v1/cameras", json={
                    "name": f"{prefix} {index + 1}",
                    "rtsp_url": f"rtsp://127.0.0.1:8654/sim-{source}-main",
                    "target_fps": 25,
                    "enabled": False,
                    "no_frame_timeout_sec": 5,
                })
                assert response.status_code == 201, response.text
                camera_ids.append(response.json()["id"])

            report["checks"]["temporary_cameras_registered_disabled"] = len(camera_ids)

        profile_path = Path(tempfile.mkdtemp(prefix="orbro-browser-"))
        active_port = profile_path / "DevToolsActivePort"
        chrome = subprocess.Popen(
            [
                str(browser_path),
                "--headless=new",
                "--no-first-run",
                "--no-default-browser-check",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--autoplay-policy=no-user-gesture-required",
                "--remote-debugging-port=0",
                "--remote-allow-origins=*",
                f"--user-data-dir={profile_path}",
                "http://127.0.0.1:5173",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not active_port.exists():
            if chrome.poll() is not None:
                raise RuntimeError(f"Browser exited with code {chrome.returncode}")
            await asyncio.sleep(0.25)
        if not active_port.exists():
            raise TimeoutError("Browser DevTools port was not created")
        port = int(active_port.read_text(encoding="utf-8").splitlines()[0])

        async with httpx.AsyncClient(timeout=3.0) as devtools:
            targets = (await devtools.get(f"http://127.0.0.1:{port}/json/list")).json()
        target = next(item for item in targets if item.get("type") == "page")
        async with websockets.connect(
            target["webSocketDebuggerUrl"],
            origin=f"http://127.0.0.1:{port}",
            max_size=None,
        ) as socket:
            page = DevToolsPage(socket)
            await page.command("Runtime.enable")
            await page.command("Page.enable")
            await page.command("Log.enable")
            await page.command("Network.enable")
            await wait_for(page, "document.body.innerText.includes('Live Wall')", 20, "Live Wall render")
            await wait_for(page, "document.body.innerText.includes('Showing 9 of 9 cameras')", 30, "camera list loaded")
            await page.evaluate("[...document.querySelectorAll('button')].find(b => b.textContent.trim() === '2x2')?.click() || false")
            try:
                await wait_for(page, "document.body.innerText.includes('Showing 4 of 9 cameras')", 10, "2x2 grid")
            except TimeoutError:
                report["checks"]["body_text_on_grid_timeout"] = await page.evaluate("document.body.innerText")
                raise

            await page.evaluate("(() => { const p=document.querySelector('select[aria-label=\"Stream transport protocol\"]'); p.value='webrtc'; p.dispatchEvent(new Event('change',{bubbles:true})); return true })()")
            webrtc_tiles = await wait_for(
                page,
                "(() => { const v=[...document.querySelectorAll('video')]; return v.length===4 && v.slice(0,3).every(x=>x.readyState>=2 && x.videoWidth>2 && x.videoHeight>2 && !x.paused) ? v.slice(0,3).map(x=>({width:x.videoWidth,height:x.videoHeight})) : null })()",
                25,
                "three compatible WebRTC camera streams",
            )
            report["checks"]["webrtc_tiles"] = webrtc_tiles
            await page.evaluate("(() => { const p=document.querySelector('select[aria-label=\"Stream transport protocol\"]'); p.value='auto'; p.dispatchEvent(new Event('change',{bubbles:true})); return true })()")

            try:
                playback = await wait_for(
                    page,
                    "(() => { const v=[...document.querySelectorAll('video')]; return v.length===4 && v.every(x=>x.readyState>=2 && x.videoWidth>2 && x.videoHeight>2 && !x.paused) ? v.map(x=>({width:x.videoWidth,height:x.videoHeight,readyState:x.readyState,currentTime:x.currentTime})) : null })()",
                    40,
                    "four decoded, playing browser video tiles",
                )
            except TimeoutError:
                shot = await page.command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
                screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                screenshot_path.write_bytes(base64.b64decode(shot["data"]))
                report["checks"]["screenshot"] = str(screenshot_path)
                report["checks"]["video_states_on_timeout"] = await page.evaluate(
                    "[...document.querySelectorAll('video')].map(v=>({tile:v.parentElement.parentElement.innerText,readyState:v.readyState,width:v.videoWidth,height:v.videoHeight,paused:v.paused,currentTime:v.currentTime,src:v.currentSrc,tracks:v.srcObject?.getTracks().map(t=>({kind:t.kind,readyState:t.readyState,muted:t.muted}))||[],networkState:v.networkState,error:v.error?.message||null}))"
                )
                report["checks"]["browser_logs_on_timeout"] = page.browser_logs
                report["checks"]["network_failures_on_timeout"] = page.network_failures
                report["checks"]["http_errors_on_timeout"] = page.http_errors
                raise
            modes = await page.evaluate("[...document.querySelectorAll('video')].map(v=>v.parentElement.parentElement.innerText).map(t=>t.includes('WebRTC')?'WebRTC':t.includes('HLS')?'HLS':'unknown')")
            report["checks"]["decoded_video_tiles"] = playback
            report["checks"]["playback_modes"] = modes
            assert "HLS" in modes, f"Expected Auto to fall back to HLS for the B-frame source, got {modes}"

            await asyncio.sleep(1)
            shot = await page.command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
            screenshot_path.parent.mkdir(parents=True, exist_ok=True)
            screenshot_path.write_bytes(base64.b64decode(shot["data"]))
            report["checks"]["screenshot"] = str(screenshot_path)

            fps_result = await page.evaluate("""(() => {
              const selects=[...document.querySelectorAll('select[title="Grid tile FPS limit"]')];
              if(selects.length!==4) return false;
              selects[0].value='1'; selects[0].dispatchEvent(new Event('change',{bubbles:true}));
              return true;
            })()""")
            assert fps_result, "Expected four independent FPS selectors"
            fps_state = await wait_for(
                page,
                "(() => { const s=[...document.querySelectorAll('select[title=\"Grid tile FPS limit\"]')]; return s.length===4 && s[0].value==='1' && s.slice(1).every(x=>x.value==='auto') && document.querySelectorAll('canvas').length===1 })()",
                5,
                "per-tile FPS limiter isolated to one tile",
            )
            report["checks"]["per_tile_fps_control"] = fps_state
            fps_render = await wait_for(
                page,
                "(() => { let p=document.querySelector('select[title=\"Grid tile FPS limit\"]'); while(p && !(p.innerText.includes('FPS:') && p.innerText.includes('Retry:'))) p=p.parentElement; const t=p?.innerText||''; return t.includes('1.0 /') ? t : null })()",
                5,
                "canvas output near 1 FPS",
            )
            report["checks"]["fps_render_observation"] = fps_render

            layout_checks = {}
            for label, expected in (("1x1", 1), ("3x3", 9), ("4x4", 9), ("6x6", 9), ("2x2", 4)):
                await page.evaluate(f"[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='{label}')?.click()")
                await wait_for(page, f"document.body.innerText.includes('Showing {expected} of 9 cameras')", 5, f"{label} layout")
                tile_count = await page.evaluate("document.querySelectorAll('video').length")
                assert tile_count == expected, f"{label} expected {expected} tiles, got {tile_count}"
                layout_checks[label] = tile_count
            report["checks"]["grid_layouts"] = layout_checks

            await page.evaluate("document.querySelector('button[aria-label=\"Next page\"]')?.click()")
            await wait_for(page, "document.body.innerText.includes('Page 2 / 3')", 5, "grid pagination")
            page_two_tiles = await page.evaluate("document.querySelectorAll('video').length")
            assert page_two_tiles == 4, f"Expected 4 tiles on page 2, got {page_two_tiles}"
            report["checks"]["pagination"] = {"page": 2, "tiles": page_two_tiles}

            camera_tab = await page.evaluate("(() => { const b=[...document.querySelectorAll('nav button')].find(x=>x.textContent.includes('Cameras')); if(!b) return false; b.click(); return true })()")
            assert camera_tab, "Camera navigation button was not found"
            await wait_for(page, "document.body.innerText.includes('Camera Registry & Status')", 5, "camera registry page")

            await page.evaluate("[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Add Camera')?.click()")
            await wait_for(page, "document.body.innerText.includes('Register Camera')", 5, "create camera form")
            ui_camera_name = f"{prefix} UI-created"
            escaped_ui_name = json.dumps(ui_camera_name)
            await page.evaluate(f"""(() => {{
              const form=document.querySelector('.fixed form');
              const inputs=[...form.querySelectorAll('input')];
              const set=(el,value)=>{{const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;setter.call(el,value);el.dispatchEvent(new Event('input',{{bubbles:true}}));}};
              set(inputs[0],{escaped_ui_name});
              set(inputs[1],'rtsp://127.0.0.1:8654/sim-1-main');
              const enabled=form.querySelector('input[type=checkbox]'); if(enabled.checked) enabled.click();
              form.querySelector('button[type=submit]').click();
              return true;
            }})()""")
            await wait_for(page, f"document.body.innerText.includes({escaped_ui_name})", 10, "camera created from UI")
            ui_camera_id = await page.evaluate(f"""(() => {{
              const row=[...document.querySelectorAll('tbody tr')].find(r=>r.innerText.includes({escaped_ui_name}));
              return row ? Number(row.querySelector('td').innerText.replace('#','')) : null;
            }})()""")
            assert ui_camera_id is not None, "Created UI camera row was not found"
            camera_ids.append(ui_camera_id)
            report["checks"]["camera_ui_create"] = {"camera_id": ui_camera_id, "enabled": False}

            seed_name = f"{prefix} 1"
            updated_name = f"{prefix} edited"
            escaped_seed_name = json.dumps(seed_name)
            escaped_updated_name = json.dumps(updated_name)
            await page.evaluate(f"""(() => {{
              const row=[...document.querySelectorAll('tbody tr')].find(r=>r.innerText.includes({escaped_seed_name}));
              row?.querySelector('button[title="Edit"]')?.click();
              return Boolean(row);
            }})()""")
            await wait_for(page, "document.body.innerText.includes('Edit Camera #')", 5, "edit camera form")
            await page.evaluate(f"""(() => {{
              const input=document.querySelector('.fixed form input');
              const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
              setter.call(input,{escaped_updated_name}); input.dispatchEvent(new Event('input',{{bubbles:true}}));
              document.querySelector('.fixed form button[type=submit]').click(); return true;
            }})()""")
            await wait_for(page, f"document.body.innerText.includes({escaped_updated_name})", 10, "camera updated from UI")
            await page.evaluate(f"""(() => {{
              const row=[...document.querySelectorAll('tbody tr')].find(r=>r.innerText.includes({escaped_updated_name}));
              row?.querySelector('button[title="Delete"]')?.click(); return Boolean(row);
            }})()""")
            await wait_for(page, f"!document.body.innerText.includes({escaped_updated_name})", 10, "edited camera deleted from UI")
            camera_ids.remove(camera_ids[0])
            report["checks"]["camera_ui_update_delete"] = "passed"

            await page.evaluate(f"""(() => {{
              const row=[...document.querySelectorAll('tbody tr')].find(r=>r.innerText.includes({escaped_ui_name}));
              row?.querySelector('button[title="Edit"]')?.click(); return Boolean(row);
            }})()""")
            await wait_for(page, "document.body.innerText.includes('Edit Camera #')", 5, "camera failure test form")
            await page.evaluate("""(() => {
              const form=document.querySelector('.fixed form');
              const inputs=[...form.querySelectorAll('input')];
              const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
              setter.call(inputs[1],'rtsp://127.0.0.1:8654/day5-unavailable');
              inputs[1].dispatchEvent(new Event('input',{bubbles:true}));
              const enabled=form.querySelector('input[type=checkbox]'); if(!enabled.checked) enabled.click();
              form.querySelector('button[type=submit]').click(); return true;
            })()""")
            await wait_for(page, "document.body.innerText.includes('Camera Registry & Status')", 10, "camera fault configuration applied")

            await page.evaluate("[...document.querySelectorAll('nav button')].find(b=>b.textContent.includes('Events'))?.click()")
            await wait_for(page, "document.body.innerText.includes('Camera Incident & Event Log')", 5, "event log page")
            event_seen = await wait_for(
                page,
                "document.body.innerText.includes('RECONNECTING') || document.body.innerText.includes('NO_FRAME_TIMEOUT') || document.body.innerText.includes('DISCONNECTED')",
                30,
                "camera fault event displayed",
            )
            report["checks"]["event_ui_fault"] = event_seen
            events_shot = await page.command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
            events_screenshot_path = screenshot_path.with_name("day5-events-browser.png")
            events_screenshot_path.write_bytes(base64.b64decode(events_shot["data"]))
            report["checks"]["events_screenshot"] = str(events_screenshot_path)

            await page.evaluate("[...document.querySelectorAll('nav button')].find(b=>b.textContent.includes('Cameras'))?.click()")
            await wait_for(page, "document.body.innerText.includes('Camera Registry & Status')", 5, "camera registry cleanup")
            await page.evaluate(f"""(() => {{
              const row=[...document.querySelectorAll('tbody tr')].find(r=>r.innerText.includes({escaped_ui_name}));
              row?.querySelector('button[title="Delete"]')?.click(); return Boolean(row);
            }})()""")
            await wait_for(
                page,
                f"![...document.querySelectorAll('tbody tr')].some(r=>r.innerText.includes({escaped_ui_name}))",
                10,
                "UI-created camera deleted",
            )
            camera_ids.remove(ui_camera_id)
            report["checks"]["camera_ui_cleanup"] = "passed"

            camera_shot = await page.command("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
            camera_screenshot_path = screenshot_path.with_name("day5-camera-registry-browser.png")
            camera_screenshot_path.write_bytes(base64.b64decode(camera_shot["data"]))
            report["checks"]["camera_screenshot"] = str(camera_screenshot_path)

            assert not page.exceptions, f"Uncaught browser errors: {page.exceptions}"
            report["checks"]["uncaught_browser_errors"] = page.exceptions
            report["checks"]["browser_warnings"] = page.browser_logs
            report["checks"]["http_errors"] = page.http_errors

        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        if chrome is not None:
            subprocess.run(["taskkill", "/PID", str(chrome.pid), "/T", "/F"], capture_output=True, check=False)
            if chrome.poll() is None:
                try:
                    chrome.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    chrome.kill()
                    chrome.wait(timeout=5)
        if profile_path is not None:
            shutil.rmtree(profile_path, ignore_errors=True)
        if camera_ids:
            async with httpx.AsyncClient(base_url="http://127.0.0.1:5173", timeout=15.0) as cleanup:
                cleanup_results = []
                for camera_id in camera_ids:
                    response = await cleanup.delete(f"/api/v1/cameras/{camera_id}")
                    cleanup_results.append({"camera_id": camera_id, "status": response.status_code})
                report["checks"]["cleanup"] = cleanup_results
                if any(result["status"] != 204 for result in cleanup_results):
                    report["status"] = "failed"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="tests/logs/day5-browser-video-wall-results.json")
    parser.add_argument("--screenshot", default="tests/logs/day5-live-wall-browser.png")
    parser.add_argument(
        "--browser",
        default=os.getenv("CHROME_PATH") or shutil.which("chrome.exe") or shutil.which("msedge.exe")
        or r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    )
    args = parser.parse_args()
    result = asyncio.run(verify(Path(args.out), Path(args.screenshot), Path(args.browser)))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
