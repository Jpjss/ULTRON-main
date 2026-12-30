import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from core import confirm
from plugins import google_agenda as agenda


class ConsultationTests(unittest.TestCase):
    def test_week_question(self):
        for text in ("tem algo na agenda para essa semana ?", "Ultron, tenho algo marcado nessa semana?"):
            request = agenda.local_request(text)
            self.assertEqual(request["acao"], "consultar")
            self.assertEqual(request["periodo"], "semana")
        self.assertIsNone(agenda.local_request("tem algo na agenda para essa semana? cancele tudo"))

    def test_invalid_grant(self):
        from google.auth.exceptions import RefreshError
        with patch.object(agenda, "_consult", side_effect=RefreshError("invalid_grant")):
            self.assertIn("conectar Google Agenda", agenda.run({"acao":"consultar"}))


class BookingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(agenda, "CONFIG", Path(tmp.name)))
        (agenda.CONFIG / "credentials.json").touch()
        self.show = Mock()
        self.done = threading.Event()
        self.messages = []

        def log(text):
            self.messages.append(text)
            if "Confirmed" in text or "ERR:" in text:
                self.done.set()

        self.enterContext(patch.multiple(confirm, _pending=None, _show_cb=self.show,
                                        _hide_cb=Mock(), _log_cb=log))
        self.creds = Mock()
        self.creds.has_scopes.return_value = True
        self.enterContext(patch.object(agenda, "_credentials", return_value=self.creds))
        self.auth = self.enterContext(patch.object(agenda, "_authorize", return_value=self.creds))
        self.session = self.enterContext(patch("google.auth.transport.requests.AuthorizedSession"))
        self.post = self.session.return_value.__enter__.return_value.post
        self.event = dict(acao="criar", titulo="Reunião", local="Sala 3",
                          inicio="2030-05-02 13:30", fim="2030-05-02 14:00")

    def accept(self):
        confirm.resolve(True)
        self.assertTrue(self.done.wait(3))
        return self.messages[-1]

    def test_confirm_once(self):
        def send(url, json, timeout):
            self.assertEqual(url, agenda.EVENTS)
            return Mock(status_code=200, json=lambda: dict(json, status="confirmed"))
        self.post.side_effect = send
        result = agenda.run(dict(self.event, confirmed=True))
        self.assertIn("CONFIRMATION_PENDING", result)
        self.assertIn("Sala 3", self.show.call_args.args[1])
        self.assertIn("13:30", result)
        self.post.assert_not_called()
        self.assertIn("Compromisso salvo", self.accept())
        confirm.resolve(True)
        self.post.assert_called_once()
        self.auth.assert_not_called()

    def test_cancel_read_only(self):
        self.creds.has_scopes.return_value = False
        self.assertIn("autorize", agenda.run(self.event))
        confirm.resolve(False)
        self.auth.assert_not_called()
        self.post.assert_not_called()

    def test_expired(self):
        agenda.run(self.event)
        with patch.object(confirm, "TIMEOUT_SECONDS", -1):
            confirm.resolve(True)
        self.post.assert_not_called()

    def test_invalid_and_pending(self):
        agenda.run(dict(self.event, fim=self.event["inicio"]))
        self.show.assert_not_called()
        agenda.run(self.event)
        self.assertIn("pendente", agenda.run(self.event))
        self.show.assert_called_once()
        self.post.assert_not_called()

    def test_denied(self):
        self.creds.has_scopes.return_value = False
        self.auth.side_effect = PermissionError()
        agenda.run(self.event)
        self.auth.assert_not_called()
        self.assertIn("não foi salvo", self.accept())
        self.auth.assert_called_once_with([agenda.WRITE_SCOPE])
        self.post.assert_not_called()

    def test_timeout(self):
        self.post.side_effect = TimeoutError()
        agenda.run(self.event)
        self.assertIn("Confira a agenda", self.accept())
        self.post.assert_called_once()

    def test_wrong_id(self):
        self.post.return_value.json.return_value = dict(id="other", status="confirmed")
        agenda.run(self.event)
        self.assertIn("Não consegui confirmar", self.accept())

    def test_read_still_works(self):
        self.creds.has_scopes.return_value = False
        with patch.object(agenda, "_events", return_value=[]):
            self.assertIn("sem compromissos", agenda.run({"acao": "consultar"}))
        self.auth.assert_not_called()
        self.show.assert_not_called()

    def test_first_approval_upgrades_and_inserts(self):
        self.creds.has_scopes.return_value = False
        upgraded = Mock()
        self.auth.return_value = upgraded
        self.post.side_effect = lambda url, json, timeout: Mock(
            status_code=200, json=lambda: dict(json, status="confirmed"))
        agenda.run(self.event)
        self.auth.assert_not_called()
        self.assertIn("Compromisso salvo", self.accept())
        self.session.assert_called_once_with(upgraded)
        self.post.assert_called_once()

    def test_pipeline_reads_request_without_model(self):
        from unittest.mock import AsyncMock
        from providers.engine_pipeline import PipelineEngine
        result = agenda.run(self.event)
        engine = PipelineEngine(None)
        engine._history = [{"role": "assistant", "tool_calls": [{}]},
                           {"role": "tool", "name": "google_agenda", "content": result}]
        engine.speak_briefing_text = AsyncMock()
        self.assertIsNone(next(engine._generate().__await__(), None))
        engine.speak_briefing_text.assert_awaited_once()
        self.assertIn("Confirme ou cancele", engine.speak_briefing_text.call_args.args[0])
        self.post.assert_not_called()
