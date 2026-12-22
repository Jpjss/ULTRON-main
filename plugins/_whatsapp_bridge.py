"""Local, paired Chrome bridge. No incoming messages can start operations."""
import base64
import json
import queue
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "config" / "whatsapp_extension"
KEY = FOLDER / "pair.js"
PORT = 48761
_lock = threading.Lock()
_clients = set()
_pending = {}


def install():
    FOLDER.mkdir(parents=True, exist_ok=True)
    for filename in ("manifest.json", "worker.js", "content.js", "draft.html", "draft.js"):
        shutil.copyfile(ROOT / "integrations" / "whatsapp" / filename, FOLDER / filename)
    if not KEY.exists():
        KEY.write_text('const PAIR = "' + secrets.token_hex(32) + '";', encoding="ascii")
    print(FOLDER)


def _cipher():
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = re.fullmatch(r'const PAIR = "([a-f0-9]{64})";', KEY.read_text(encoding="ascii"))
    return AESGCM(bytes.fromhex(key[1]))


def _seal(cipher, body):
    iv = secrets.token_bytes(12)
    raw = json.dumps(body, ensure_ascii=False).encode()
    return base64.b64encode(iv + cipher.encrypt(iv, raw, b"ultron")).decode()


def _open(cipher, packet):
    raw = base64.b64decode(packet, validate=True)
    return json.loads(cipher.decrypt(raw[:12], raw[12:], b"chrome"))


def _handle(ws):
    try:
        cipher = _cipher()
        hello = _open(cipher, ws.recv(timeout=5))["hello"]
        if not re.fullmatch("[a-f0-9-]{36}", hello):
            return
        nonce = secrets.token_hex(24)
        ws.send(_seal(cipher, {"challenge": nonce, "hello": hello}))
        if _open(cipher, ws.recv(timeout=5)) != {"proof": nonce}:
            return
        with _lock:
            ws.ultron_session = hello
            _clients.add(ws)
        for packet in ws:
            if packet == "ping":
                continue
            data = _open(cipher, packet)
            with _lock:
                slot = _pending.get(data.get("id"))
                if slot and slot[0] is ws and slot[1].empty():
                    slot[1].put_nowait(data.get("status"))
    except Exception:
        pass
    finally:
        with _lock:
            _clients.discard(ws)
            for client, result in _pending.values():
                if client is ws and result.empty():
                    result.put_nowait("unknown")


def start(log):
    if not KEY.exists():
        return

    def run():
        try:
            from websockets.sync.server import serve
            _cipher()
            with serve(_handle, "127.0.0.1", PORT, max_size=32768, compression=None,
                       origins=[re.compile(r"chrome-extension://[a-p]{32}")]) as server:
                server.serve_forever()
        except Exception as exc:
            log(f"SYS: WhatsApp local indisponível ({type(exc).__name__}).")
    threading.Thread(target=run, daemon=True, name="whatsapp-local").start()


def request(receiver, message, submit, *, watch=None):
    with _lock:
        if not _clients:
            return None
        if len(_clients) != 1:
            return "multiple"
        ws = next(iter(_clients))
        token = secrets.token_hex(16)
        result = queue.Queue(maxsize=1)
        _pending[token] = ws, result
    try:
        if watch and (receiver or message or submit):
            raise ValueError("Acompanhamento não aceita envio convencional.")
        inbox_reply = watch and watch.get("action") == "inbox_reply"
        ttl = 12000 if inbox_reply else (5000 if watch else 18000)
        ws.send(_seal(_cipher(), dict(id=token, session=ws.ultron_session, receiver=receiver, message=message,
                                     submit=submit, watch=watch, expires=int(time.time()*1000)+ttl)))
        return result.get(timeout=21 if inbox_reply else (14 if watch else 34)) or "unknown"
    except Exception:
        return "unknown"
    finally:
        with _lock:
            _pending.pop(token, None)


if __name__ == "__main__":
    install()
