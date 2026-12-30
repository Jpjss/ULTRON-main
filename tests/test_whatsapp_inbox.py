import unittest
from unittest.mock import Mock, patch

from plugins._whatsapp_inbox import Inbox, parse
from plugins._whatsapp_watch import Monitor


class InboxTests(unittest.TestCase):
    def test_draft_retries_generic_and_filters_media(self):
        from plugins._whatsapp_watch import draft
        with patch("memory.config_manager.get_provider_config",return_value={
            "model":"gemini-test","api_key":"fake","base_url":"https://generativelanguage.googleapis.com/v1beta/openai"
        }), patch("httpx.post") as post:
            context = [{"contato":"Figurinha"}]
            self.assertEqual(draft(context),"")
            post.assert_not_called()
            context.append({"contato":"ainda tenho muitos relatórios"})
            post.return_value.json.side_effect = [
                {"choices":[{"message":{"content":value}}]} for value in
                ["Entendido. Como posso ajudar você hoje?", "Nossa, ainda tem muito relatório pela frente!"]]
            self.assertIn("relatório", draft(context))
            self.assertEqual(post.call_count,2)
            self.assertNotIn("Figurinha",post.call_args.kwargs["json"]["messages"][1]["content"])

    def setUp(self):
        self.owner = Monitor()
        self.ui = Mock()
        self.inbox = Inbox(self.owner,self.ui,["Ana","Beto"],"supervisionado")
        self.owner.session = self.inbox

    def test_commands(self):
        self.assertEqual(parse("acompanhe as conversas com Ana e Beto"),(["Ana","Beto"],"supervisionado"))
        self.assertEqual(parse("acompanhe a conversa com Ana no WhatsApp em segundo plano em modo observador"),(["Ana"],"observador"))
        self.assertIsNone(parse("acompanhe a conversa com Ana no WhatsApp"))
        self.owner.command("Pare de acompanhar o Beto",self.ui)
        self.assertEqual(list(self.inbox.chats),["Ana"])

    def test_context_and_stale_confirmation(self):
        with patch("plugins._whatsapp_inbox.threading.Thread") as thread:
            self.inbox.update([dict(name="Ana",state="new",body="A",ticket="a"),
                               dict(name="Beto",state="new",body="B",ticket="b")])
            self.assertEqual(thread.call_count,2)
            self.assertEqual(thread.call_args.kwargs["args"][2],[{"contato":"B"}])
        with patch("plugins._whatsapp_inbox.confirm.pending_title",return_value=""), patch(
                "plugins._whatsapp_inbox.confirm.request") as confirm, patch.object(self.inbox,"request") as request:
            self.inbox.review("Ana","a","Olá")
            request.assert_not_called()
            self.inbox.update([dict(name="Ana",state="absent")])
            self.assertIn("Não enviei",confirm.call_args.args[-1]())
            request.assert_not_called()
            self.assertEqual(self.inbox.chats["Beto"]["ticket"],"b")

    def test_observer(self):
        self.inbox.mode="observador"
        with patch("plugins._whatsapp_inbox.threading.Thread") as thread:
            self.inbox.update([dict(name="Ana",state="new",body="A",ticket="a")])
            thread.assert_not_called()
            self.assertIsNone(self.inbox.chats["Ana"]["ticket"])

    def test_activity_without_unread_marker(self):
        self.owner.voice = Mock()
        with patch("plugins._whatsapp_inbox.threading.Thread") as thread:
            self.inbox.update([dict(name="Ana",state="activity")])
            self.inbox.update([dict(name="Ana",state="ready")])
            self.owner.voice.enqueue.assert_called_once_with(self.inbox,"Ana",True)
            self.assertIn("prévia mudou",self.inbox.report())
            self.assertIsNone(self.inbox.chats["Ana"]["ticket"])
            thread.assert_not_called()

    def test_confirmed_target(self):
        self.inbox.chats["Ana"].update(ticket="a",suggestion="Olá")
        with patch("plugins._whatsapp_inbox.confirm.pending_title",return_value=""), patch(
                "plugins._whatsapp_inbox.confirm.request") as confirm, patch.object(self.inbox,"request",return_value="sent") as request:
            self.owner.command("Responda à última mensagem de Ana",self.ui)
            request.assert_not_called()
            confirm.call_args.args[-1]()
            request.assert_called_once_with("reply",name="Ana",ticket="a",reply="ULTRON: Olá")
