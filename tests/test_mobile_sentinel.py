import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from core import sentinel
from dashboard.server import DashboardServer
from dashboard import sentinel_push


class SentinelTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sentinel, "DIRECTORY", folder))
        self.config = {"dashboard_tailscale_host":"test.example.ts.net"}
        self.enterContext(patch.object(sentinel_push, "load_api_keys", return_value=self.config))
        self.enterContext(patch.object(sentinel_push, "update_config", self.config.update))
        self.server = DashboardServer()
        self.server._tokens["phone"] = time.time()
        self.client = self.enterContext(TestClient(self.server.app, base_url="https://localhost"))
        self.headers = {"Authorization":"Bearer phone"}

    def test_history(self):
        session = sentinel.Session()
        with patch.object(sentinel, "portrait", side_effect=[b"jpeg", None, RuntimeError("fixture")]):
            for _ in range(3):
                session.check()
        base = "/api/sentinel"
        self.assertEqual(self.client.get(base).status_code, 403)
        rows = self.client.get(base, headers=self.headers).json()["items"]
        self.assertEqual({row["kind"] for row in rows}, {"jpg", "activity", "error"})
        url = base + "/photo/" + next(row["id"] for row in rows if row["kind"] == "jpg")
        self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.get(url, headers=self.headers)
        self.assertEqual(response.content, b"jpeg")
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(self.client.get(base+"/photo/secret", headers=self.headers).status_code, 404)

    def test_camera(self):
        ui = self.server.camera_ui = Mock()
        ui.remote_camera_notice.side_effect = lambda stop, ready: ready and ready.set()
        ui.current_camera_frame.return_value = b"jpeg"
        with patch("actions.screen_processor.camera_options", return_value=[(0, 700)]):
            with self.client.websocket_connect("wss://localhost/ws/sentinel") as ws:
                ws.send_text("unknown")
                self.assertEqual(ws.receive()["code"], 4001)
            ui.start_camera_stream.assert_not_called()
            with self.client.websocket_connect("wss://localhost/ws/sentinel") as ws:
                ws.send_text("phone")
                self.assertEqual(ws.receive_bytes(), b"jpeg")
                self.server._tokens.clear()
                ws.send_text("next")
                self.assertEqual(ws.receive()["type"], "websocket.close")
            self.assertTrue(ui.start_camera_stream.call_args.kwargs["owner"].is_set())

    def test_push(self):
        push = self.server.push
        endpoint = "https://web.push.apple.com/test"
        with self.assertRaises(ValueError):
            push.update("https://web.push.apple.com.invalid/test")
        push.update(endpoint)
        with patch.object(sentinel_push.httpx, "post", return_value=Mock(status_code=410)) as send:
            push.notify()
        self.assertEqual(send.call_args.kwargs["content"], b"")
        self.assertTrue(send.call_args.kwargs["headers"]["Authorization"].startswith("vapid t="))
        self.assertEqual(self.config["sentinel_endpoints"], [])
