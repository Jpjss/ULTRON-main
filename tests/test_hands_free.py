import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from providers.engine_pipeline import PipelineEngine


class HandsFreeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = PipelineEngine(SimpleNamespace(), SimpleNamespace(headset_mode=True))
        self.engine.flush_microphone = AsyncMock()

    async def feed(self, levels):
        for level in levels:
            frame = level.to_bytes(2, "little", signed=True) * 1024
            await self.engine.send_realtime_input(audio={"data":frame})

    async def test_toggle_without_restart(self):
        from main import UltronLive
        app = SimpleNamespace(_engine=self.engine, _loop=asyncio.get_running_loop(),
                              _ptt=Mock(), ui=Mock())
        await self.feed([250]*6+[0]*12)
        self.engine.flush_microphone.assert_not_awaited()
        UltronLive.set_push_to_talk(app,False)
        await asyncio.sleep(0)
        self.assertTrue(self.engine.auto_turn)
        self.assertEqual(self.engine._mic_bytes,0)
        await self.feed([180,180,0,180,180]+[0]*12)
        self.engine.flush_microphone.assert_awaited_once()
        app._ptt=Mock()
        UltronLive.set_push_to_talk(app,True)
        await asyncio.sleep(0)
        self.assertFalse(self.engine.auto_turn)
        await self.feed([250]*8+[0]*12)
        self.engine.flush_microphone.assert_awaited_once()

    async def test_quiet_and_clicks(self):
        self.engine.set_auto_turn(True)
        await self.feed([20]*30+[600]+[20]*20)
        self.engine.flush_microphone.assert_not_awaited()
