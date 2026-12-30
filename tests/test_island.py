import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRect
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from gui.island import notice
from gui.window import MainWindow


class IslandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        with patch.object(MainWindow, "_check_config", return_value=True), patch.object(
                MainWindow, "_check_autostart", return_value=False):
            self.window = MainWindow("")
        self.window.show()
        self.addCleanup(self.window.close)
        self.island = self.window._island
        self.island.show()

    def test_minimize_and_close(self):
        self.window.showMinimized()
        self.window._state_sig.emit("SPEAKING")
        QTest.qWait(50)
        self.assertEqual(self.island.state, "SPEAKING")
        self.assertTrue(self.island.isVisible())
        self.window.close()
        self.assertFalse(self.island.isVisible())
        self.assertFalse(self.island.frames.isActive())

    def test_sizes_and_controls(self):
        island = self.island
        with patch.object(QApplication, "primaryScreen") as screen:
            for width in (360,1366,1920,3840):
                area = QRect(-width,30,width,720)
                screen.return_value.availableGeometry.return_value = area
                island.expanded = True
                island.place()
                self.assertTrue(area.contains(island.geometry()))
                self.assertLessEqual(abs(island.geometry().center().x()-area.center().x()),1)
                self.assertTrue(all(island.rect().contains(b.geometry()) for b in island.buttons))
        island.buttons[0].click()
        self.assertTrue(self.window._muted)
        with patch("memory.config_manager.update_config") as save:
            self.window._island_enabled = True
            island.buttons[3].click()
            save.assert_called_once_with(dynamic_island=False)
            self.assertFalse(island.isVisible())

    def test_privacy(self):
        self.window._content_sig.emit("WhatsApp","mensagem privada")
        self.window._log_sig.emit("SYS: WhatsApp • Nova prévia no painel.")
        self.assertEqual(self.island.events[0][:2],("WhatsApp","Nova mensagem"))
        self.assertNotIn("privada",str(self.island.events))
        self.assertEqual(notice("ULTRON: Você recebeu 3 e-mails hoje."),("Gmail","3 e-mails"))
        self.assertEqual(notice("ULTRON: Na agenda de hoje, você tem um compromisso. 20 de maio, às 10:30, privado."),
                         ("Agenda","um compromisso · 20 mai 10:30"))
        self.assertIsNone(notice("YOU: Mantis. Solicitação"))
