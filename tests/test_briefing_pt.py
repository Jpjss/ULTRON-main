import io
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from actions import web_search as web


def feed():
    return io.BytesIO(b"<rss><channel><item><title>Manchete do dia - Jornal</title><source>Jornal</source></item></channel></rss>")


class BriefingPT(unittest.TestCase):
    def test_legacy_topic(self):
        with patch.object(web, "urlopen", return_value=feed()) as get:
            titles, panel = web.briefing_news("top world news today")
        url = urlsplit(get.call_args.args[0])
        self.assertTrue(url.path.endswith("/WORLD"))
        self.assertEqual(parse_qs(url.query), {"gl": ["BR"], "hl": ["pt-BR"], "ceid": ["BR:pt-419"]})
        self.assertEqual(titles, ["Manchete do dia"])
        self.assertIn("Últimas notícias", panel)

    def test_world_fallback(self):
        with patch.object(web, "urlopen", side_effect=[OSError("429"), feed()]) as get:
            self.assertEqual(web.briefing_news(web.DEFAULT_BRIEF_TOPIC)[0], ["Manchete do dia"])
        self.assertIn("g1.globo.com", get.call_args.args[0])

    def test_custom_topic(self):
        with patch.object(web, "urlopen", side_effect=OSError("429")) as get, patch.object(
                web, "_ddg_news", return_value=[{"title": "Novo aplicativo"}]) as search:
            self.assertEqual(web.briefing_news("tecnologia")[0], ["Novo aplicativo"])
        self.assertEqual(get.call_count, 1)
        search.assert_called_once_with("tecnologia", max_results=8, region="br-pt")
