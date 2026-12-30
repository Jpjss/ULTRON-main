import unittest
from unittest.mock import Mock, patch

from plugins import _whatsapp_core as wa


class ChromeTests(unittest.TestCase):
    def setUp(self):
        self.profile = self.enterContext(patch.object(wa, "_profile_names", return_value=None))
        self.window = Mock()
        self.window.is_minimized.return_value = False
        self.window.element_info.element.CurrentName = "Google Chrome"
        self.desktop = Mock()
        self.desktop.windows.return_value = [self.window]
        self.enterContext(patch("psutil.Process")).return_value.name.return_value = "chrome.exe"

    def document(self, url="https://web.whatsapp.com/"):
        doc = Mock()
        doc.iface_value.CurrentValue = url
        doc.parent.return_value = self.window
        doc.element_info.control_type = "Document"
        return doc

    def test_titles(self):
        for name in ("WhatsApp", "(12) WhatsApp Web", "\u200e(99+) WhatsApp",
                     "Amor — WhatsApp", "WhatsApp (2)", "WhatsApp - Google Chrome"):
            self.assertTrue(wa._tab_title(name), name)
        self.assertFalse(wa._tab_title("WhatsAppFake"))

    def test_other_and_stale_documents(self):
        stale = Mock()
        stale.is_visible.side_effect = RuntimeError()
        target = self.document()
        self.window.descendants.return_value = [self.document("https://example.org"), stale, target]
        self.assertIs(wa._document(self.window), target)

    def test_wrong_origin_hidden_and_embedded(self):
        hidden = self.document()
        hidden.is_visible.return_value = False
        embedded = self.document()
        embedded.parent.return_value = self.document("https://example.org")
        self.window.descendants.return_value = [
            self.document("https://web.whatsapp.com.example.org"),
            self.document("http://web.whatsapp.com"), embedded, hidden]
        self.assertIsNone(wa._document(self.window))

    def test_pinned_document(self):
        self.window.descendants.side_effect = [[], [self.document()]]
        self.assertIs(wa._tab(self.desktop), self.window)

    def test_minimized(self):
        self.window.is_minimized.return_value = True
        tab = Mock()
        tab.element_info.element.CurrentName = "(3) WhatsApp"
        self.window.descendants.return_value = [tab]
        self.assertIs(wa._tab(self.desktop), self.window)
        self.window.restore.assert_not_called()
        self.window.set_focus.assert_not_called()
        tab.select.assert_not_called()
        tab.click_input.assert_not_called()

    def test_draft_stays_local(self):
        from plugins import whatsapp_web
        player = Mock()
        with patch.object(whatsapp_web, "operate") as op:
            whatsapp_web.run({"contato":"Ana", "mensagem":"Olá"}, player)
            op.assert_not_called()
        body = player.show_content.call_args.args[1]
        self.assertIn("Ana", body)
        self.assertIn("Olá", body)

    def test_no_keyboard_fallback(self):
        editor = Mock()
        editor.iface_value.SetValue.side_effect = RuntimeError()
        with self.assertRaises(wa.NotReady):
            wa._background_text(editor, "Olá")
        editor.click_input.assert_not_called()
        editor.set_focus.assert_not_called()

    def test_send_panel(self):
        from actions.send_message import send_message
        from core import confirm
        player = Mock()
        with patch.object(wa, "send", return_value='status=failed reason="indisponível"') as send, patch.object(confirm,"request") as gate:
            send_message(dict(platform="WhatsApp", receiver="Ana", message_text="Teste"), player=player)
            send.assert_not_called()
            self.assertIn("Ana",gate.call_args.args[2])
            self.assertIn("Teste",gate.call_args.args[2])
            gate.call_args.args[-1]()
        self.assertEqual(player.show_content.call_count, 2)
        body = player.show_content.call_args.args[1]
        for expected in ("Ana", "Teste", "Não enviei"):
            self.assertIn(expected, body)

    def test_multiple_tabs(self):
        tab = Mock()
        tab.element_info.element.CurrentName = "WhatsApp"
        self.window.descendants.return_value = [tab, tab]
        with self.assertRaises(wa.NotReady):
            wa._tab(self.desktop)
        tab.select.assert_not_called()

    def test_personal_window_only(self):
        self.profile.return_value = {"pessoal"}
        company = Mock()
        self.desktop.windows.return_value = [company, self.window]
        for win, label in ((company, "empresa"), (self.window, "Perfil: Pessoal")):
            bar, button, tab = Mock(), Mock(), Mock()
            bar.parent.return_value = win
            button.element_info.element.CurrentName = label
            tab.element_info.element.CurrentName = "(3) WhatsApp"
            bar.descendants.return_value = [button]
            win.descendants.side_effect = lambda control_type, b=bar, t=tab: [b if control_type == "ToolBar" else t]
        self.assertIs(wa._tab(self.desktop), self.window)
        company.set_focus.assert_not_called()
        self.desktop.windows.return_value = [company]
        with self.assertRaises(wa.NotReady):
            wa._tab(self.desktop)
        company.set_focus.assert_not_called()

    def test_page_cannot_impersonate_profile(self):
        bar = Mock()
        bar.parent.return_value = self.document()
        bar.descendants.return_value = [Mock()]
        self.window.descendants.return_value = [bar]
        self.assertFalse(wa._profile_matches(self.window, {"pessoal"}))
        bar.descendants.assert_not_called()

class BridgeTests(unittest.TestCase):
    def setUp(self):
        from plugins import _whatsapp_bridge as bridge
        self.enterContext(patch.object(bridge, "KEY")).exists.return_value = True
        self.request = self.enterContext(patch.object(bridge, "request"))
        self.windows = self.enterContext(patch.object(wa, "_windows"))
        self.enterContext(patch.object(wa, "_last_attempt", {}))

    def test_check_without_send(self):
        self.request.return_value = "ready"
        self.assertIn("conectado", wa.operate())
        self.request.assert_called_once_with("", "", False)
        self.windows.assert_not_called()

    def test_no_fallback(self):
        for status in (None, "missing", "multiple", "reload", "ambiguous", "contact", "draft", "compose"):
            self.request.return_value = status
            self.assertIn("status=failed", wa.send("Ana","Teste"))
        self.windows.assert_not_called()

    def test_uncertain_not_retried(self):
        self.request.return_value = "unknown"
        for _ in range(2):
            self.assertIn("status=unverified", wa.send("Ana","Teste"))
        self.request.assert_called_once()
        self.windows.assert_not_called()

    def test_minimized_title(self):
        self.assertTrue(wa._tab_title("(78) WhatsApp - Google Chrome"))

    def test_draft_result(self):
        from actions.send_message import whatsapp_summary
        for status, expected in [("sent_restored","restaurado"),("sent_recovery","ícone"),
                                 ("compose_restored","restaurado"),("unknown_recovery","ícone")]:
            self.request.return_value = status
            self.assertIn(expected, whatsapp_summary(wa.send("Ana",status)))

class WhatsAppCheckTests(unittest.IsolatedAsyncioTestCase):
    async def test_pasted_command_never_submits(self):
        from unittest.mock import AsyncMock
        from providers.engine_pipeline import PipelineEngine
        engine = object.__new__(PipelineEngine)
        engine.speak_briefing_text = AsyncMock()
        engine.tool_names = lambda: ["send_message"]
        engine._history = []
        with patch("memory.config_manager.get_plugin_enabled",return_value=True), patch.object(
                wa,"operate",return_value="Grupo não confirmado.") as operate:
            for prefix in ("", "05\n\n", "12:27:08\n05\n"):
                entry = {"role":"user","content":prefix+"Ultron, teste o WhatsApp com o grupo Faculdade."}
                self.assertTrue(await engine._whatsapp_check([entry,{"content":"alerta"}]))
                operate.assert_called_once_with("grupo: Faculdade",message="",submit=False)
                operate.reset_mock()
            engine._history.append({"role":"user","content":"Mas envontrou o grupo?"})
            self.assertTrue(await engine._answer_local_app_request())
            engine.speak_briefing_text.assert_awaited_with("Grupo não confirmado.")
            operate.assert_not_called()

    async def test_disabled_blocks_model_fallback(self):
        from unittest.mock import AsyncMock
        from providers.engine_pipeline import PipelineEngine
        engine = object.__new__(PipelineEngine)
        engine.speak_briefing_text = AsyncMock()
        engine._history = []
        with patch("memory.config_manager.get_plugin_enabled",return_value=False), patch.object(wa,"operate") as operate:
            self.assertTrue(await engine._whatsapp_check([{"content":"Teste o WhatsApp no grupo Faculdade"}]))
            operate.assert_not_called()
