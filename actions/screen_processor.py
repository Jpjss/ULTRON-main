"""
Screen & webcam capture for ULTRON vision.

Provides the two capture entry points main.py uses — `_capture_screen()` and
`_capture_camera()` — plus their helpers (compression, camera auto-detection,
config access). main.py grabs a frame here on demand, then injects it into the
main Gemini Live session; there is no separate vision session here.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np

from core.lazyimport import LazyModule, installed

# OpenCV is 224 ms and is only ever touched by the webcam path — see
# core/lazyimport.py. Screen capture, which is what this action does on almost
# every call, never reaches it. numpy above stays eager: main.py already
# imports it for audio, so it is in memory before this file is read.
_CV2 = installed("cv2")

cv2 = LazyModule("cv2")

try:
    import mss
    import mss.tools
    _MSS = True
except ImportError:
    _MSS = False

try:
    import PIL.Image
    _PIL = True
except ImportError:
    _PIL = False


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE        = _base_dir()
_CONFIG_PATH = _BASE / "config" / "api_keys.json"


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_config_key(key: str, value) -> None:
    try:
        cfg = _load_config()
        cfg[key] = value
        _CONFIG_PATH.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    except Exception as e:
        print(f"[Vision] ⚠️  Could not save config key '{key}': {e}")


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()


_IMG_MAX_W = 1280
_IMG_MAX_H = 720
_JPEG_Q    = 82


def _compress(img_bytes: bytes, source_format: str = "PNG") -> tuple[bytes, str]:
    if not _PIL:
        return img_bytes, f"image/{source_format.lower()}"

    try:
        img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q, optimize=False)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        print(f"[Vision] ⚠️  Image compress failed: {e}")
        return img_bytes, f"image/{source_format.lower()}"


def _capture_screen() -> tuple[bytes, str]:

    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    with mss.mss() as sct:
        monitors = sct.monitors          # [0] = all combined, [1..n] = real screens
        target   = monitors[1] if len(monitors) > 1 else monitors[0]
        shot     = sct.grab(target)
        png      = mss.tools.to_png(shot.rgb, shot.size)

    return _compress(png, "PNG")


def _cv2_backend() -> int:
    """Return the best OpenCV camera backend for the current OS."""
    if not _CV2:
        return 0
    os_name = _get_os()
    if os_name == "windows":
        return cv2.CAP_DSHOW
    if os_name == "mac":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_ANY


def camera_options(source="auto"):
    import re
    from memory.config_manager import load_api_keys
    preferred = int(load_api_keys().get("camera_index") or 0)
    source = source.strip().casefold()
    if _get_os() != "windows":
        return [(int(source) if source.isdigit() else preferred, _cv2_backend())]
    from cv2_enumerate_cameras import enumerate_cameras
    options = []
    for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
        try:
            devices = list(enumerate_cameras(backend))
        except RuntimeError:
            continue
        if source in ("auto", ""):
            matches = sorted(devices, key=lambda d: d.index != preferred)
        elif source.isdigit():
            matches = [d for d in devices if d.index == int(source)]
        elif source in ("usb", "external", "externa", "integrated", "integrada", "notebook"):
            internal = source in ("integrated", "integrada", "notebook")
            matches = []
            for d in devices:
                name = d.name.casefold()
                built_in = re.search(r"integrated|integrada|built.in|internal|front camera|notebook|user facing", name)
                if re.search(r"virtual|infrared|\bir camera\b", name):
                    continue
                if (internal and built_in) or (not internal and not built_in and
                        (d.vid or "usb" in name or "i-look" in name)):
                    matches.append(d)
        else:
            matches = [d for d in devices if source == d.name.casefold()]
        if len(matches) > 1 and source not in ("auto", ""):
            raise RuntimeError("Escolha a webcam pelo nome: " + ", ".join(d.name for d in matches))
        options.extend((d.index, backend) for d in matches)
    if not options:
        raise RuntimeError("Webcam solicitada não encontrada. Confira a conexão ou indique o nome da câmera.")
    return options


def _capture_camera(source="auto", *, with_device=False):
    if not _CV2:
        raise RuntimeError("OpenCV indisponível.")
    for index, backend in camera_options(source):
        cap = cv2.VideoCapture(index, backend)
        try:
            if not cap.isOpened():
                continue
            frame = None
            for _ in range(10):
                ret, candidate = cap.read()
                if not ret or candidate is None:
                    continue
                frame = candidate
                # Some webcams return black frames until auto-exposure settles.
                if frame[::16, ::16].mean() >= 3:
                    break
            if frame is None:
                continue
            image = _encode_camera(frame)
            return (*image, index, backend) if with_device else image
        finally:
            cap.release()
    raise RuntimeError("Não consegui abrir a webcam. Confira a permissão para aplicativos da área de trabalho e se outro app está usando a câmera.")


def _encode_camera(frame):
    if _PIL:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q)
        return buf.getvalue(), "image/jpeg"

    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, _JPEG_Q])
    return buf.tobytes(), "image/jpeg"
