import unittest
from unittest.mock import patch
import httpx
from providers import llm_openai as api


class GeminiRetry(unittest.IsolatedAsyncioTestCase):
    async def test_overload(self):
        for code in (503, 429, 400):
            with self.subTest(code=code), patch.dict(api._gemini_rest, {}, clear=True):
                llm = api.OpenAICompatLLM(dict(base_url=api.PRESETS["Google Gemini"],
                                              model="gemini-3.5-flash", api_key="test"))
                calls = []

                def respond(req):
                    import json
                    calls.append(json.loads(req.content))
                    if len(calls) == 1:
                        return httpx.Response(code, text="unavailable")
                    return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

                client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
                with patch.object(httpx, "AsyncClient", return_value=client):
                    events = llm.chat([{"role": "user", "content": "teste"}], stream=False)
                    if code == 400:
                        with self.assertRaisesRegex(RuntimeError, "400"):
                            await anext(events)
                        self.assertEqual(len(calls), 1)
                    else:
                        self.assertEqual([e async for e in events], [{"text": "ok"}])
                        self.assertNotEqual(calls[0]["model"], calls[1]["model"])
                        self.assertEqual(calls[0]["messages"], calls[1]["messages"])
                        self.assertNotIn("reasoning_effort", calls[1])
