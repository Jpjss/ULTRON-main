import asyncio
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from core import confirm
from providers.engine_pipeline import PipelineEngine


class ApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.multiple(confirm, _pending=None, _show_cb=Mock(), _hide_cb=Mock(), _log_cb=Mock()))
        self.engine = PipelineEngine(SimpleNamespace(), SimpleNamespace(transcribe=AsyncMock()))
        self.engine.send_client_content = AsyncMock()
        self.sent = threading.Event()
        self.action = Mock(side_effect=self.sent.set)
        confirm.request("wa_send","WhatsApp","Ana\nTeste",self.action)
        self.pending = confirm.current()

    async def hear(self, text, remote=False):
        self.engine._stt.transcribe.return_value = text
        await self.engine.send_realtime_input(audio={"data":bytes(2048)},local_at=None if remote else time.monotonic())
        await self.engine.flush_microphone()

    async def test_prompt_and_yes_once(self):
        from main import UltronLive
        app = SimpleNamespace(_engine=self.engine, _awake=True, _wake_enabled=True,
                              _phone_active=False, _startup_brief_active=False, _is_speaking=False,
                              _turn_done_event=asyncio.Event(), _playback_done=asyncio.Event(),
                              ui=SimpleNamespace(muted=False, write_log=Mock()))
        async def prompt(line):
            self.assertIn("Posso enviar",line)
            app._playback_end=0
            app._playback_done.set()
            async def finish():
                await asyncio.sleep(0.01)
                app._playback_end=time.time()
                app._playback_done.set()
            asyncio.create_task(finish())
            return True
        self.engine.speak_briefing_text=prompt
        await UltronLive._ask_whatsapp(app,self.pending)
        await self.engine.send_realtime_input(audio={"data":bytes(2048)},local_at=0)
        await self.hear("Sim.")
        self.assertTrue(self.sent.wait(1))
        self.engine.send_client_content.assert_not_awaited()
        confirm.resolve(True,expected=self.pending)
        self.action.assert_called_once()

    async def test_cancel(self):
        self.engine.arm_whatsapp(self.pending)
        await self.hear("Não!")
        self.assertIsNone(confirm.current())
        self.action.assert_not_called()

    async def test_stale_cannot_accept_other_action(self):
        self.engine.arm_whatsapp(self.pending)
        confirm.resolve(False)
        confirm.request("shutdown","Desligar","",self.action)
        await self.hear("sim")
        confirm.resolve(True,expected=self.pending)
        self.assertEqual(confirm.current().key,"shutdown")
        self.action.assert_not_called()

    async def test_ambiguous_expired_remote(self):
        self.engine.arm_whatsapp(self.pending)
        await self.hear("sim, mas espere")
        self.engine.arm_whatsapp(self.pending)
        self.engine._wa_window=(self.pending,time.monotonic()-16)
        await self.hear("sim")
        self.engine.arm_whatsapp(self.pending)
        await self.hear("sim",remote=True)
        self.action.assert_not_called()
        self.assertIs(confirm.current(),self.pending)
