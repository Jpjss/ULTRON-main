import sys
import unittest
from unittest.mock import patch

from core import notepad
from providers.engine_pipeline import PipelineEngine


class TestEditing(unittest.TestCase):
    def test_large_tool_result(self):
        engine = object.__new__(PipelineEngine)
        engine._history_chars = 1024
        engine._history = [{"role": "user", "content": "verifique"},
                           {"role": "assistant", "tool_calls": [{"id": "1"}]},
                           {"role": "tool", "tool_call_id": "1", "content": "x" * 30000}]
        tail = engine._trimmed()
        self.assertEqual(tail[:2], engine._history[:2])
        self.assertLess(len(tail[2]["content"]), 1024)
        self.assertEqual(len(engine._history[2]["content"]), 30000)

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_edit(self):
        import win32gui
        import win32con
        h = win32gui.CreateWindowEx(0, "EDIT", "5. Git", win32con.WS_POPUP |
                                    win32con.ES_MULTILINE, 0, 0, 300, 200, 0, 0, 0, None)
        try:
            with patch.object(notepad, "_editor", return_value=h):
                for _ in range(2):
                    result = notepad.edit("6. Migração\n7. Testes", True)
                    self.assertIn("3 itens", result)
                self.assertEqual(notepad._read(h), "5. Git\n6. Migração\n7. Testes")
                with patch.object(notepad, "_send", return_value=0):
                    self.assertIn("unverified", notepad.edit("8. Logs", True))
        finally:
            win32gui.DestroyWindow(h)

    def test_commands(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        command = "abra uma nova pasta no bloco de notas com titulo de migração erp e faça toda a listagem novamente por favor ultron"
        action = notepad.intent(command)
        self.assertEqual(action, "create_erp")
        self.assertEqual(notepad.intent("entao verifique o bloco de notas veja a listagem e se falta algo"), "review")
        follow = "verifique a listagem e valide comigo aqui tudo que adicionou la"
        self.assertEqual(notepad.intent(follow, True), "review")
        self.assertIsNone(notepad.intent(follow))
        with TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)), patch("subprocess.Popen") as launch:
            self.assertIn("16 itens", notepad.local_request(action))
            doc = (Path(folder) / "Migração ERP.txt").read_text(encoding="utf-8-sig")
            self.assertIn("intacto", notepad.local_request(action))
            launch.assert_called_once()
            with patch.object(notepad, "_editor", return_value=12), patch.object(notepad, "_read", return_value=doc):
                self.assertIn("16 itens", notepad.local_request("review"))
            with patch.object(notepad, "_editor", return_value=None):
                self.assertIn("selecione", notepad.local_request("review"))
