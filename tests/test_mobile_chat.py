import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from dashboard.server import DashboardServer
from memory import history


class MobileChatTests(unittest.TestCase):
    def test_voice_is_exclusive_and_releases_on_disconnect(self):
        server = DashboardServer()
        server._tokens["phone"] = time.time()
        with TestClient(server.app) as client:
            url = "wss://testserver/ws/phone-audio?token=phone"
            with client.websocket_connect(url) as phone:
                with client.websocket_connect(url) as other:
                    self.assertEqual(other.receive()["code"], 4009)
                self.assertTrue(client.portal.call(server.phone_playback, bytes(480)))
                self.assertEqual(phone.receive_bytes(), bytes(480))
                server._tokens.clear()
                phone.send_bytes(bytes(2048))
                self.assertEqual(phone.receive()["code"], 4001)
            self.assertFalse(client.portal.call(server.phone_playback, bytes(480)))

    def test_pc_actions_are_restricted(self):
        server = DashboardServer()
        server._tokens["phone"] = time.time()
        server.pc_control = lambda action: {"action": action}
        with TestClient(server.app, base_url="https://localhost") as client:
            self.assertEqual(client.post("/api/pc", json={"action":"status"}).status_code, 403)
            client.headers["Authorization"] = "Bearer phone"
            self.assertEqual(client.post("/api/pc", json={"action":"other"}).status_code, 400)
            self.assertEqual(client.post("/api/pc", json={"action":"status"}).json(), {"action":"status"})

    def test_chat_reconnect(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(history, "DATABASE", Path(folder) / "test.db"))
        server = DashboardServer()
        server._tokens["test"] = time.time()
        client = self.enterContext(TestClient(server.app, base_url="https://localhost"))
        self.assertEqual(client.get("/api/chat").status_code, 401)
        client.headers["Authorization"] = "Bearer test"
        self.assertEqual(client.get("http://localhost/api/chat").status_code, 403)
        history.record("User", "PC")
        with client.websocket_connect("/ws?token=test") as ws:
            self.assertEqual(ws.receive_json()["type"], "chat_changed")
            ws.send_json({"type":"ping"})
            self.assertEqual(ws.receive_json(), {"type":"pong"})
            self.assertTrue(server._command_queue.empty())
            self.assertEqual(client.post("/api/command", json={"text":"celular"}).status_code, 200)
            history.record("User", server._command_queue.get_nowait())
            client.portal.call(server.broadcast, {"type":"chat_changed"})
            self.assertEqual(ws.receive_json()["type"], "chat_changed")
        history.record("Ultron", "resposta")
        with client.websocket_connect("/ws?token=test") as ws:
            self.assertEqual(ws.receive_json()["type"], "chat_changed")
            response = client.get("/api/chat")
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual([row["text"] for row in response.json()], ["PC", "celular", "resposta"])
