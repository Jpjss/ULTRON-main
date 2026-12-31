import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dashboard import desktop


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.foreground = self.enterContext(patch.object(desktop, "protected_foreground", return_value=False))
        self.displays = [(0,0,1366,768),(1366,0,3286,1080)]
        self.enterContext(patch.object(desktop, "monitors", return_value=self.displays))
        self.saved = ""
        self.enterContext(patch.object(desktop, "registered", side_effect=lambda: self.saved))
        self.enterContext(patch.object(desktop, "update_config", side_effect=lambda desktop_browser: setattr(self, "saved", desktop_browser)))
        app = FastAPI()
        server = Mock()
        server._valid_token = lambda token: token == "valid"
        self.ui = server.camera_ui
        self.ui.sentinel_active.return_value = False
        self.mode = "view"
        def grant(stop, future):
            if future:
                self.stop = stop
                future.set_result(self.mode)
        self.ui.desktop_permission.side_effect = grant
        desktop.install(app, server)
        self.client = TestClient(app)

    def connect(self):
        return self.client.websocket_connect("wss://testserver/ws/desktop")

    @patch.object(desktop, "screenshot", side_effect=[b"first", OSError(), b"second"])
    @patch.object(desktop, "apply_action")
    def test_frame_recovery_and_ack(self, action, capture):
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.saved = desktop.hashlib.sha256(b"phone").hexdigest()
        with self.connect() as ws:
            ws.send_text("valid")
            ws.receive_json()
            self.assertEqual(ws.receive_bytes(), b"first")
            ws.send_text("next")
            self.assertEqual(ws.receive_bytes(), b"second")
            ws.send_json({"type":"click","x":0.5,"y":0.5,"id":7})
            self.assertEqual(ws.receive_json(), {"ack":7})
            action.assert_called_once()

    @patch.object(desktop, "apply_action")
    def test_control_during_slow_frame(self, action):
        import threading
        release = threading.Event()
        started = threading.Event()
        def slow(bounds):
            started.set()
            release.wait(3)
            return b"jpeg"
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.saved = desktop.hashlib.sha256(b"phone").hexdigest()
        with patch.object(desktop, "screenshot", side_effect=slow), self.connect() as ws:
            ws.send_text("valid")
            self.assertEqual(len(ws.receive_json()["screens"]), 2)
            self.assertTrue(started.wait(1))
            try:
                ws.send_json({"type":"monitor","index":1})
                self.assertEqual(ws.receive_json(), {"monitor":1})
                for i in range(1, 16):
                    cmd = {"type":"click", "x":0.5, "y":0.5, "monitor":1, "id":i}
                    ws.send_json(cmd)
                    self.assertEqual(ws.receive_json(), {"ack":i})
                    action.assert_called_with(cmd, self.displays[1])
            finally:
                release.set()
            self.assertEqual(ws.receive_bytes(), b"jpeg")

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_atomic_click_and_refusal(self):
        import ctypes
        user = ctypes.windll.user32
        with patch("pyautogui.failSafeCheck"), \
             patch.object(user, "GetClipCursor", return_value=0) as clip, \
             patch.object(user, "GetSystemMetrics", side_effect={76:0,77:0,78:3286,79:1080}.get), \
             patch.object(desktop, "mouse_events") as events:
            command = dict(type="click", x=.5, y=.5)
            desktop.apply_action(command, self.displays[1])
            events.assert_called_once_with([(int(2326.5*65536/3286),int(540.5*65536/1080),0xC001),
                                            (0,0,2),(0,0,4)])
            events.reset_mock()
            clip.return_value = 1
            with self.assertRaises(desktop.InputFailure):
                desktop.apply_action(command, self.displays[1])
            with self.assertRaises(desktop.InputFailure):
                desktop.absolute_move((20,20), self.displays[1])
            events.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_scroll_target_and_units(self):
        with patch("pyautogui.failSafeCheck"), patch("pyautogui.position", return_value=(400,300)), \
             patch.object(desktop, "absolute_move") as move, patch.object(desktop, "mouse_events") as wheel:
            desktop.apply_action({"type":"scroll","delta":3}, self.displays[0])
            move.assert_not_called()
            wheel.assert_called_once_with([(0,0,0x0800)], wheel=360)
            desktop.apply_action({"type":"scroll","delta":-3}, self.displays[1])
            move.assert_called_once_with((2326,540), self.displays[1])
            wheel.assert_called_with([(0,0,0x0800)], wheel=-360)

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    @patch.object(desktop, "mouse_events")
    @patch.object(desktop, "show_desktop")
    @patch.object(desktop, "screenshot", return_value=b"jpeg")
    def test_protected_window_recovery(self, capture, restore, mouse):
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.saved = desktop.hashlib.sha256(b"phone").hexdigest()
        self.foreground.return_value = True
        with self.connect() as ws:
            ws.send_text("valid")
            ws.receive_json()
            ws.receive_bytes()
            ws.send_json({"type":"click","x":.2,"y":.3,"id":1})
            self.assertTrue(ws.receive_json()["protected"])
            mouse.assert_not_called()
            ws.send_json({"type":"show_desktop","id":2})
            self.assertEqual(ws.receive_json(), {"ack":2, "desktop":True})
            restore.assert_called_once()
            mouse.assert_not_called()
            self.stop.set()
            ws.send_text("next")
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_bytes()

    def test_auth(self):
        with self.connect() as ws:
            ws.send_text("invalid")
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_bytes()
            self.ui.desktop_permission.assert_not_called()

    @patch.object(desktop, "screenshot", return_value=b"jpeg")
    def test_single_browser(self, capture):
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.mode = "register"
        with self.connect() as ws:
            ws.send_text("valid")
            self.assertEqual(len(ws.receive_json()["pair"]), 6)
            self.assertEqual(ws.receive_json()["mode"], "control")
            ws.receive_bytes()
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "different")
        with self.connect() as ws:
            ws.send_text("valid")
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()
        desktop.revoke()
        self.client.cookies.set(desktop.COOKIE, "phone")
        with self.connect() as ws:
            ws.send_text("valid")
            self.assertIn("pair", ws.receive_json())
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_json()

    @patch.object(desktop, "screenshot", return_value=b"jpeg")
    @patch.object(desktop, "apply_action", side_effect=[OSError(), None])
    def test_input_recovers(self, action, capture):
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.saved = desktop.hashlib.sha256(b"phone").hexdigest()
        with self.connect() as ws:
            ws.send_text("valid")
            ws.receive_json()
            ws.receive_bytes()
            ws.send_json({"type":"key","key":"enter"})
            self.assertIn("error", ws.receive_json())
            ws.send_json({"type":"key","key":"esc"})
            ws.send_text("next")
            self.assertEqual(ws.receive_bytes(), b"jpeg")
            self.assertEqual(action.call_count, 2)
            self.stop.set()
            ws.send_text("next")
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.receive_bytes()
            self.assertEqual(closed.exception.code, 1000)

    @patch.object(desktop, "screenshot", return_value=b"jpeg")
    @patch.object(desktop, "apply_action")
    def test_readonly(self, action, capture):
        with self.connect() as ws:
            ws.send_text("valid")
            self.assertEqual(ws.receive_json()["mode"], "view")
            self.assertEqual(ws.receive_bytes(), b"jpeg")
            ws.send_json({"type":"click"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_bytes()
            action.assert_not_called()

    @patch.object(desktop, "screenshot", return_value=b"jpeg")
    @patch.object(desktop, "apply_action")
    def test_revoke(self, action, capture):
        self.mode = "control"
        self.client.cookies.set(desktop.COOKIE, "phone")
        self.saved = desktop.hashlib.sha256(b"phone").hexdigest()
        with self.connect() as ws:
            ws.send_text("valid")
            ws.receive_json()
            ws.receive_bytes()
            command = {"type":"key", "key":"enter"}
            ws.send_json(command)
            ws.send_text("next")
            ws.receive_bytes()
            self.ui.sentinel_active.return_value = True
            ws.send_json(command)
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_bytes()
        action.assert_called_once_with(command, self.displays[0])


class Personalization(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "DPAPI")
    def test_profile(self):
        import numpy as np
        from core import owner_face as face
        a, b = np.eye(2, dtype=np.float32)
        with tempfile.TemporaryDirectory() as root, patch.object(face, "PROFILE", Path(root)/"ref"), patch.object(face, "features") as features:
            features.return_value = [a]
            face.store(b"")
            self.assertNotEqual(face.PROFILE.read_bytes(), a.tobytes())
            for vectors, label in [([a],"owner"), ([b],"unknown"), ([a,b],"multiple"), ([],"unverified")]:
                features.return_value = vectors
                self.assertEqual(face.classify(b""), label)

    def test_context(self):
        from memory.memory_manager import contextualize
        data = contextualize({"notes":{"a":"consulta amanhã", "b":"prefiro café", "c":"projeto novo"}})
        self.assertIn("a", data["appointments"])
        self.assertIn("b", data["preferences"])
        self.assertIn("c", data["projects"])

    def test_idle(self):
        from gui.sentinel_settings import Automations
        rules = Mock(idle=True, battery=False, armed=False)
        rules.host.sentinel.session = rules.host.desktop_access.stop = rules.host._guard_settings = None
        rules.host.sentinel.toggle.return_value = "ok"
        with patch("gui.sentinel_settings.idle_ms", return_value=610000):
            Automations.check(rules)
            Automations.check(rules)
        rules.host.sentinel.toggle.assert_called_once_with(True)
