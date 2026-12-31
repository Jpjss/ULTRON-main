"""Private Sentinela routes. No photos or tokens in notification payloads."""
import asyncio
import re
import threading
import time
from datetime import datetime

from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from core import sentinel

STAMP = "%Y-%m-%d_%H-%M-%S_%f"
ID = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}_[0-9]{6}")
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


def incidents(before):
    results = []
    for path in sorted(sentinel.DIRECTORY.glob("*"), reverse=True):
        if not ID.fullmatch(path.stem) or path.suffix not in (".jpg", ".error", ".activity"):
            continue
        if (before and path.stem >= before) or path.is_symlink() or not path.is_file():
            continue
        try:
            stamp = datetime.strptime(path.stem, STAMP)
        except ValueError:
            continue
        label = None
        marker = path.with_suffix(".match")
        if path.suffix == ".jpg" and marker.is_file() and not marker.is_symlink():
            try:
                label = sentinel.LABELS.get(marker.read_text(encoding="ascii"))
            except (OSError, UnicodeError):
                pass
        results.append(dict(id=path.stem, time=stamp.strftime("%d/%m/%Y · %H:%M:%S"),
                            kind=path.suffix[1:], label=label))
        if len(results) == 31:
            break
    return {"items": results[:30], "more": len(results) > 30}


def install(app, server, auth, static):
    viewing = asyncio.Lock()
    last_test = 0

    async def test_alert(endpoint):
        from memory.config_manager import load_api_keys
        await asyncio.sleep(12)
        if endpoint in load_api_keys().get("sentinel_endpoints", []):
            try:
                await asyncio.to_thread(server.push.send, endpoint)
            except Exception as exc:
                print(f"[Sentinela] Teste: {type(exc).__name__}")

    def require(req):
        if req.url.scheme != "https" or not auth(req):
            raise HTTPException(403)

    @app.get("/sentinel-sw.js")
    async def worker():
        return FileResponse(static / "sentinel-sw.js", media_type="text/javascript",
                            headers={"Cache-Control":"no-cache"})

    @app.get("/sentinel.js")
    async def module():
        return FileResponse(static / "sentinel.js", media_type="text/javascript",
                            headers={"Cache-Control":"no-cache"})

    @app.get("/api/sentinel")
    async def history(req: Request, before: str = ""):
        require(req)
        return JSONResponse(await asyncio.to_thread(incidents, before), headers=PRIVATE)

    @app.get("/api/sentinel/photo/{key}")
    async def photo(req: Request, key: str):
        require(req)
        if not ID.fullmatch(key):
            raise HTTPException(404)
        path = sentinel.DIRECTORY / (key + ".jpg")
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404)
        return FileResponse(path, media_type="image/jpeg", headers=PRIVATE)

    @app.get("/api/sentinel/key")
    async def key(req: Request):
        require(req)
        return {"key": await asyncio.to_thread(server.push.public_key)}

    @app.post("/api/sentinel/push")
    async def subscribe(req: Request):
        nonlocal last_test
        require(req)
        body = await req.json()
        try:
            await asyncio.to_thread(server.push.update, body.get("endpoint"), body.get("remove") is True)
        except ValueError:
            raise HTTPException(400, "Endereço de notificações inválido")
        if body.get("test") is True and not body.get("remove"):
            if time.monotonic() - last_test < 30 and last_test:
                raise HTTPException(429)
            last_test = time.monotonic()
            server._push_test = asyncio.create_task(test_alert(body["endpoint"]))
        return {"ok": True}

    @app.websocket("/ws/sentinel")
    async def watch(ws: WebSocket):
        await ws.accept()
        ui = server.camera_ui
        try:
            token = await asyncio.wait_for(ws.receive_text(), 6)
            if ws.url.scheme != "wss" or not server._valid_token(token):
                return await ws.close(code=4001)
            if not ui or viewing.locked():
                return await ws.close(code=4009)
            async with viewing:
                stop, ready = threading.Event(), threading.Event()
                ui.remote_camera_notice(stop, ready)
                try:
                    if not await asyncio.to_thread(ready.wait, 3):
                        return await ws.close(code=4010)
                    from actions.screen_processor import camera_options
                    options = await asyncio.to_thread(camera_options)
                    if not await asyncio.to_thread(ui.start_camera_stream, *options[0],
                                                   owner=stop, wait_for_frame=True):
                        return await ws.close(code=4010)
                    while not stop.is_set() and server._valid_token(token):
                        frame = ui.current_camera_frame()
                        if not frame:
                            break
                        await asyncio.wait_for(ws.send_bytes(frame), 4)
                        if await asyncio.wait_for(ws.receive_text(), 5) != "next":
                            break
                        await asyncio.sleep(.1)
                    await ws.close()
                finally:
                    stop.set()
                    ui.remote_camera_notice(stop, None)
        except (WebSocketDisconnect, OSError):
            pass
        except (RuntimeError, asyncio.TimeoutError):
            try:
                await ws.close(code=4010)
            except (RuntimeError, OSError):
                pass
