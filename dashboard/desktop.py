"""One authenticated viewer with monitor-relative input."""
import asyncio
import hashlib
import secrets
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
import threading
import time

from fastapi import Request, Response, WebSocket, WebSocketDisconnect
from memory.config_manager import load_api_keys, update_config

COOKIE = "__Host-ultron-screen"


def registered():
    return load_api_keys().get("desktop_browser", "")


def revoke():
    update_config(desktop_browser="")


@contextmanager
def physical_pixels():
    import ctypes as c
    change = c.windll.user32.SetThreadDpiAwarenessContext
    change.restype = c.c_void_p
    previous = change(c.c_void_p(-4))
    try:
        yield
    finally:
        if previous:
            change(c.c_void_p(previous))


@physical_pixels()
def monitors():
    import win32api
    return sorted((tuple(m[2]) for m in win32api.EnumDisplayMonitors()),
                  key=lambda r: (r[:2] != (0, 0), r[0], r[1]))


@physical_pixels()
def screenshot(bounds):
    import mss
    from PIL import Image
    try:
        with mss.mss() as capture:
            frame = capture.grab(bounds)
            image = Image.frombytes("RGB", frame.size, frame.bgra, "raw", "BGRX")
    except mss.exception.ScreenShotError as exc:
        raise OSError("Falha na captura do monitor") from exc
    image.thumbnail((1024, 768))
    from PIL import ImageDraw
    import win32api
    left, top, right, bottom = bounds
    x, y = win32api.GetCursorPos()
    if left <= x < right and top <= y < bottom:
        x = round((x-left)*image.width/(right-left))
        y = round((y-top)*image.height/(bottom-top))
        draw = ImageDraw.Draw(image)
        draw.ellipse((x-11,y-11,x+11,y+11), outline="black", width=5)
        draw.ellipse((x-10,y-10,x+10,y+10), outline="#51ecff", width=3)
    out = BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=55)
    return out.getvalue()


class InputFailure(OSError):
    """Fixed diagnostic messages only, never the content of a command."""


class ProtectedWindow(InputFailure):
    def __init__(self):
        super().__init__("Janela protegida pelo Windows. Toque em Mostrar área de trabalho.")


def protected_foreground():
    """Check only the active window's privilege, without reading its title or contents."""
    import win32api
    import win32gui
    import win32process
    import win32security
    import pywintypes
    hwnd = win32gui.GetForegroundWindow()
    if not hwnd:
        return False
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == win32api.GetCurrentProcessId():
            return False
        process = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        token = win32security.OpenProcessToken(process, 8)  # TOKEN_QUERY
        return bool(win32security.GetTokenInformation(token, win32security.TokenElevation))
    except pywintypes.error as exc:
        return exc.winerror == 5 and win32gui.GetForegroundWindow() == hwnd


def show_desktop():
    """Ask the shell to minimize windows without injecting keys into the active app."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        win32com.client.Dispatch("Shell.Application").MinimizeAll()
    finally:
        pythoncom.CoUninitialize()
    for _ in range(15):
        time.sleep(.06)
        if not protected_foreground():
            return
    raise InputFailure("A janela continua protegida. Volte a uma janela comum no PC.")


def mouse_events(events, *, wheel=0):
    import ctypes as c
    class Mouse(c.Structure):
        _fields_ = [("dx", c.c_long), ("dy", c.c_long), ("data", c.c_ulong),
                    ("flags", c.c_ulong), ("time", c.c_ulong), ("extra", c.c_size_t)]
    class Input(c.Structure):
        _fields_ = [("kind", c.c_ulong), ("mouse", Mouse)]
    inputs = (Input * len(events))(*(Input(0, Mouse(x,y,wheel,flags)) for x,y,flags in events))
    if c.windll.user32.SendInput(len(inputs), inputs, c.sizeof(Input)) != len(inputs):
        raise InputFailure("Windows recusou o mouse. Verifique se há uma janela protegida.")


def absolute_move(pos, bounds):
    import ctypes as c
    from ctypes.wintypes import RECT
    user = c.windll.user32
    x, y = pos
    left, top, right, bottom = bounds
    if not (left <= x < right and top <= y < bottom) or bounds not in monitors():
        raise InputFailure("As telas mudaram. Reconecte o painel.")
    clip = RECT()
    if user.GetClipCursor(c.byref(clip)) and not (
            clip.left <= x < clip.right and clip.top <= y < clip.bottom):
        raise InputFailure("Um aplicativo está limitando a área do mouse. Verifique o PC.")
    vx, vy, width, height = (user.GetSystemMetrics(k) for k in (76,77,78,79))
    if not (vx <= x < vx+width and vy <= y < vy+height):
        raise InputFailure("As telas mudaram. Reconecte o painel.")
    dx = int((x-vx+.5)*65536/width)
    dy = int((y-vy+.5)*65536/height)
    return (dx, dy, 0xC001)


KEYS = {"enter":13, "backspace":8, "tab":9, "esc":27, "left":37, "up":38, "right":39, "down":40}


@physical_pixels()
def apply_action(action, bounds):
    kind = action.get("type")
    if kind == "show_desktop":
        return show_desktop()
    if protected_foreground():
        raise ProtectedWindow()
    import pyautogui as mouse
    if kind in ("click", "right", "move", "double"):
        x, y = float(action["x"]), float(action["y"])
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise ValueError("coordinates")
        left, top, right, bottom = bounds
        w, h = right-left, bottom-top
        # Keep taps on window controls out of PyAutoGUI's emergency corners.
        pos = (left + max(1, min(w-2, round(x*(w-1)))),
               top + max(1, min(h-2, round(y*(h-1)))))
        mouse.failSafeCheck()
        # One SendInput batch prevents other input between positioning and clicking.
        events = [absolute_move(pos, bounds)]
        if kind != "move":
            buttons = (8,16) if kind == "right" else (2,4)
            events.extend([(0,0,flag) for flag in buttons] * (2 if kind == "double" else 1))
        mouse_events(events)
        # Observe the result without sending a second click.
        import win32api
        for delay in (.012, .035, .075):
            time.sleep(delay)
            actual = win32api.GetCursorPos()
            distance = max(abs(a-b) for a,b in zip(actual,pos))
            if distance <= 2:
                return 0
        if protected_foreground():
            raise ProtectedWindow()
        return distance
    elif kind == "key" and action.get("key") in KEYS:
        mouse.failSafeCheck()
        type_text("", vk=KEYS[action["key"]])
    elif kind == "scroll" and action.get("delta") in (-3, 3):
        mouse.failSafeCheck()
        left, top, right, bottom = bounds
        x, y = mouse.position()
        if not (left <= x < right and top <= y < bottom):
            mouse_events([absolute_move(((left+right)//2, (top+bottom)//2), bounds)])
        # MOUSEEVENTF_WHEEL uses signed multiples of WHEEL_DELTA.
        mouse_events([(0,0,0x0800)], wheel=int(action["delta"])*120)
    elif kind == "text":
        text = action["text"]
        if not isinstance(text, str) or len(text)>256 or not text.isprintable():
            raise ValueError("text")
        type_text(text)
    else:
        raise ValueError("command")


def type_text(text, *, vk=0):
    # Unicode keystrokes preserve Portuguese accents without replacing the clipboard.
    import ctypes as c
    class Keyboard(c.Structure):
        _fields_ = [("vk", c.c_ushort), ("scan", c.c_ushort), ("flags", c.c_ulong),
                    ("time", c.c_ulong), ("extra", c.c_size_t)]
    class Input(c.Structure):
        _fields_ = [("kind", c.c_ulong), ("key", Keyboard), ("pad", c.c_byte*8)]
    if vk:
        extended = int(37 <= vk <= 40)
        events = [Input(1, Keyboard(vk, 0, extended | flag)) for flag in (0, 2)]
    else:
        events = [Input(1, Keyboard(0, unit, flag)) for unit in memoryview(text.encode("utf-16-le")).cast("H")
                  for flag in (4, 6)]
    if events and c.windll.user32.SendInput(len(events), (Input*len(events))(*events), c.sizeof(Input)) != len(events):
        raise InputFailure("Windows recusou o teclado. Verifique o campo de destino.")


def install(app, server):
    lock = asyncio.Lock()

    @app.post("/api/desktop-browser")
    async def browser(req: Request):
        auth = req.headers.get("authorization", "")
        if req.url.scheme != "https" or not auth.startswith("Bearer ") or not server._valid_token(auth[7:]):
            return Response(status_code=401)
        response = Response(status_code=204, headers={"Cache-Control":"no-store"})
        if not req.cookies.get(COOKIE):
            response.set_cookie(COOKIE, secrets.token_urlsafe(32), secure=True, httponly=True,
                                samesite="strict", max_age=31536000)
        return response

    @app.get("/desktop.js")
    async def script():
        from fastapi.responses import FileResponse
        return FileResponse(Path(__file__).parent / "static" / "desktop.js", media_type="text/javascript")

    @app.websocket("/ws/desktop")
    async def desktop(ws: WebSocket):
        await ws.accept()
        stop, permission = threading.Event(), Future()
        ui = server.camera_ui
        requested = False
        try:
            token = await asyncio.wait_for(ws.receive_text(), 6)
            if ws.url.scheme != "wss" or not server._valid_token(token):
                return await ws.close(code=4001)
            if not ui or lock.locked() or ui.sentinel_active():
                return await ws.close(code=4009)
            async with lock:
                cookie = ws.cookies.get(COOKIE, "")
                digest = hashlib.sha256(cookie.encode()).hexdigest() if cookie else ""
                saved = registered()
                permission.trusted = bool(digest and saved == digest)
                permission.code = None
                if digest and not saved:
                    permission.code = f"{secrets.randbelow(1000000):06d}"
                    await ws.send_json({"pair":permission.code})
                requested = True
                ui.desktop_permission(stop, permission)
                deadline = time.monotonic()+30
                while not permission.done() and not stop.is_set() and time.monotonic()<deadline:
                    await asyncio.sleep(.15)
                if stop.is_set() or not permission.done():
                    return await ws.close(code=4003)
                mode = permission.result()
                if (mode == "register" and permission.code and not registered()
                        and server._valid_token(token) and not stop.is_set() and not ui.sentinel_active()):
                    update_config(desktop_browser=digest)
                    permission.trusted = registered() == digest
                    mode = "control"
                if mode not in ("view","control") or (mode == "control" and not permission.trusted):
                    return await ws.close(code=4003)
                screens = monitors()
                if mode == "view":
                    screens = screens[:1]
                selected = 0
                await ws.send_json({"mode":mode, "screens":[f"{r-l} × {b-t}" for l,t,r,b in screens]})
                deadline = time.monotonic()+600
                check_at = 0
                def allowed():
                    nonlocal check_at
                    if mode == "control" and time.monotonic() >= check_at:
                        if registered() != digest:
                            return False
                        check_at = time.monotonic()+1
                    return (not stop.is_set() and time.monotonic()<deadline
                            and server._valid_token(token) and not ui.sentinel_active())
                ready = asyncio.Event()
                ready.set()
                compact = False

                async def video():
                    failures = 0
                    previous = None
                    refresh = 0
                    while allowed():
                        await asyncio.wait_for(ready.wait(), 12)
                        index = selected
                        try:
                            frame = await asyncio.wait_for(asyncio.to_thread(screenshot, screens[index]), 5)
                            failures = 0
                        except (OSError, RuntimeError):
                            failures += 1
                            if failures >= 12:
                                return 4010
                            await asyncio.sleep(.25)
                            continue
                        if not allowed():
                            return 1000
                        if index != selected:
                            continue
                        ready.clear()
                        if compact and previous == (index, frame) and time.monotonic() < refresh:
                            await asyncio.wait_for(ws.send_json({"still":True}), 5)
                        else:
                            await asyncio.wait_for(ws.send_bytes(frame), 5)
                            previous = (index, frame)
                            refresh = time.monotonic()+3
                        await asyncio.sleep(.18 if compact else .09)
                    return 1000

                inputs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop-input")
                async def commands():
                    nonlocal deadline, selected, compact
                    while allowed():
                        raw = await asyncio.wait_for(ws.receive_text(), 12)
                        if raw in ("next", "next:lite"):
                            compact = raw == "next:lite"
                            ready.set()
                            continue
                        if len(raw)>2048 or mode != "control" or not allowed():
                            return 4003
                        try:
                            action = json.loads(raw)
                            if action.get("type") == "monitor":
                                index = action["index"]
                                if type(index) is not int or not 0 <= index < len(screens):
                                    return 4003
                                selected = index
                                await ws.send_json({"monitor":index})
                            else:
                                if action.get("monitor", 0) != selected:
                                    raise ValueError("Tela alterada")
                                result = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(
                                    inputs, apply_action, action, screens[selected]), 4)
                                if type(result) is int and result > 2:
                                    print(f"[Desktop] monitor={selected+1} cursor_offset={result}px", flush=True)
                                    await ws.send_json({"uncertain":result})
                                    continue
                            if type(action.get("id")) is int:
                                ack = {"ack":action["id"]}
                                if action.get("type") == "show_desktop":
                                    ack["desktop"] = True
                                await ws.send_json(ack)
                        except Exception as exc:
                            reason = type(exc).__name__
                            message = ("Mouse no canto de segurança. Afaste-o no PC."
                                       if reason == "FailSafeException" else f"Comando recusado ({reason}).")
                            if isinstance(exc, InputFailure):
                                message = str(exc)
                            print(f"[Desktop] input: {reason} monitor={selected+1} {message}", flush=True)
                            await ws.send_json({"error":message, "protected":isinstance(exc, ProtectedWindow)})
                        if permission.trusted:
                            deadline = time.monotonic()+600
                        await asyncio.sleep(.035)
                    return 1000

                tasks = [asyncio.create_task(commands()), asyncio.create_task(video())]
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    code = next(iter(done)).result()
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    inputs.shutdown(wait=False, cancel_futures=True)
                print(f"[Desktop] closed code={code}", flush=True)
                await ws.close(code=code)
        except (WebSocketDisconnect, OSError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError) as exc:
            if requested:
                print(f"[Desktop] disconnected {type(exc).__name__} code={getattr(exc,'code',0)}", flush=True)
            try:
                await ws.close(code=4008)
            except (RuntimeError, OSError, WebSocketDisconnect):
                pass
        finally:
            stop.set()
            if requested:
                ui.desktop_permission(stop, None)
