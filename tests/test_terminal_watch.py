import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

import psutil

from core.terminal_watch import Watch, intent


class TerminalTests(unittest.TestCase):
    def test_sfc_dialog(self):
        from core.sfc_probe import percentage
        self.assertEqual(percentage(["Verificação 100% concluída."]), 100)
        self.assertEqual(percentage(["Verification 29% complete.", ""]), 29)
        self.assertIsNone(percentage(["Verification 29% complete.", "C:>"]))
        self.assertIsNone(percentage(["CPU 99%"]))
        w = Watch()
        action = w.interpret("Acompanhe a janela do cmd rodando o scannow e me avise quando aca", "")
        self.assertEqual(action, "sfc")
        with patch("psutil.process_iter", return_value=[]):
            self.assertIn("Não encontrei", w.request(action, None))
        self.assertEqual(w.interpret("e va me avisando em quantos % esta de tempo em tempo", ""), "updates")
        self.assertIsNone(w.interpret("quanto é 10% de 200?", ""))

    @patch("core.terminal_watch.time.sleep")
    @patch("core.terminal_watch.sfc_progress", return_value=29)
    def test_sfc_exit(self, probe, sleep):
        from unittest.mock import Mock
        w = Watch()
        w.running = w.sfc = w.updates = True
        process = Mock(pid=123)
        process.is_running.side_effect = [True, True, True, True, False]
        messages = []
        w._watch_sfc(process, messages.append)
        self.assertEqual(len(messages), 2)
        self.assertIn("29%", messages[0])
        self.assertIn("terminou", messages[1])
        self.assertFalse(w.running)

    def test_delegated_monitor(self):
        from core.terminal_watch import background_monitor
        task = "Monitor the PowerShell process and notify the user when it finishes"
        self.assertEqual(background_monitor(task), "start")
        self.assertEqual(background_monitor(task + " PID 30060"), 30060)
        self.assertIsNone(background_monitor("Summarize the PowerShell documentation"))

    def test_task_uses_pipeline_gemini(self):
        from core import gemini
        from core.tasks import brain
        from memory import config_manager as config
        pid = "openai_compat@gemini"
        with (patch.object(gemini, "api_key", return_value=""),
              patch.object(gemini, "_provider_rungs", return_value=()),
              patch.object(config, "get_provider_mode", return_value=config.PROVIDER_MODE_PIPELINE),
              patch.object(config, "get_pipeline", return_value={"llm": pid}),
              patch.object(config, "get_provider_config", return_value={"api_key": "fake"}),
              patch.object(brain, "_ask_provider") as ask):
            brain.ask("test", [], None)
            self.assertEqual(ask.call_args.args[0], gemini.PROVIDER_PREFIX + pid)

    def test_confirmation(self):
        w = Watch()
        offer = "Gostaria que eu iniciasse uma rotina de monitoramento para o PowerShell agora?"
        self.assertEqual(w.confirm_offer(offer), "start")
        w.running = True
        self.assertEqual(w.confirm_offer(offer), "status")
        self.assertIsNone(w.confirm_offer("Quer iniciar o projeto?"))

    def test_dialog(self):
        self.assertEqual(intent("30060 pid do powershell que quero que acompanhe", "", False), 30060)
        for question in ("o processo ainda esta rodadno?", "já terminou?",
                         "me refiro ao poershell que te pedi para monitorar cara",
                         "o combinado nao era avisar quando fosse finalizado no powershell?"):
            self.assertEqual(intent(question, "", True), "status")

    def test_followup(self):
        self.assertEqual(intent("acompanhe e me avise quando acaba", "meu PowerShell", False), "start")
        self.assertEqual(intent("monitore o PID 123", "", False), 123)
        self.assertEqual(intent("o processo que pedi nao finalizou?", "", True), "status")
        self.assertIsNone(intent("não acompanhe o PowerShell", "", False))

    @patch("core.terminal_watch.candidates")
    def test_no_guess(self, candidates):
        w = Watch()
        candidates.return_value = []
        self.assertIn("Não iniciei", w.request("start", None))
        candidates.return_value = [(psutil.Process(), "a"), (psutil.Process(), "b")]
        self.assertIn("vários", w.request("start", None))
        self.assertEqual(w.interpret("powershell so tem 1", ""), "choices")
        self.assertEqual(w.interpret(str(psutil.Process().pid), ""), psutil.Process().pid)
        self.assertIsNone(w.interpret("chamado 30060", ""))
        w.deadline = 0
        self.assertIsNone(w.interpret("30060", ""))
        self.assertFalse(w.running)

    @patch("core.terminal_watch.candidates")
    def test_exit(self, candidates):
        event = threading.Event()
        messages = []
        def notify(text):
            messages.append(text)
            event.set()
        w = Watch()
        with subprocess.Popen([sys.executable, "-c", "import sys, time; time.sleep(.6); sys.exit(7)"]) as child:
            candidates.return_value = [(psutil.Process(child.pid), "python.exe")]
            self.assertIn("Monitorando", w.request(child.pid, notify))
            self.assertIn("Monitorando", w.request(w.interpret("o processo ainda esta rodadno?", ""), notify))
            self.assertTrue(event.wait(5))
            self.assertIn("saída 7", messages[0])
            self.assertEqual(w.request("status", notify), messages[0])
