import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

from core import vscode
from providers.engine_pipeline import PipelineEngine


class EditorTests(unittest.IsolatedAsyncioTestCase):
    async def test_voice_with_notepad_history(self):
        engine = PipelineEngine(SimpleNamespace())
        engine._declarations = [{"name":"open_app"}, {"name":"computer_control"}]
        engine._notepad_recent = True
        engine._history = [{"role":"user","content":"abra o bloco de notas"}]
        engine.speak_briefing_text = AsyncMock()
        with patch("sys.platform","win32"), patch.object(vscode,"open_editor",return_value="ok") as launch:
            for command in ("Abra o VS Code", "Ultron, abre o Visual Studio Code, por favor.",
                            "pode abrir o vscode?", "abra o V S Code", "abra o Visual Estúdio Code"):
                engine._queued_inputs.append({"role":"user","content":command})
                await engine._generate(new_turn=True)
                self.assertFalse(engine._notepad_recent)
                launch.assert_called_once_with()
                launch.reset_mock()

    def test_no_unrelated_launch(self):
        for text in ("abra o Notepad","não abra o VS Code","abra o Visual Studio",
                     "abra o VS Code e exclua algo","como abrir o VS Code?"):
            self.assertFalse(vscode.requested(text))

    def test_launch_closed_editor(self):
        path = vscode.Path("Microsoft VS Code") / "Code.exe"
        with patch.object(vscode,"windows",side_effect=[[],[object()]]), patch.object(
                vscode,"executable",return_value=path), patch.object(vscode.time,"sleep"), patch.object(
                vscode.subprocess,"Popen") as launch, patch.object(vscode.appidentity,"focus",return_value=False):
            self.assertIn("não confirmou",vscode.open_editor())
            launch.assert_called_once_with([str(path),"--reuse-window"],cwd=str(path.parent))

    def test_reuse_only_exact_executable(self):
        wrong = SimpleNamespace(name="notepad.exe",titles=["Visual Studio Code"])
        correct = SimpleNamespace(name="Code.exe",titles=["Projeto"])
        with patch.object(vscode.appidentity,"running",return_value=[wrong,correct]), patch.object(
                vscode.appidentity,"focus",return_value=True) as focus, patch.object(vscode.subprocess,"Popen") as launch:
            self.assertIn("primeiro plano",vscode.open_editor())
            focus.assert_called_once_with(correct)
            launch.assert_not_called()
