import threading
import time

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget

from core.sentinel import Session, command, LABELS
from gui.hud import HudCanvas
from gui.style import hud_font
from gui.theme import C


class Cover(QWidget):
    def __init__(self, controller, screen):
        flags = Qt.WindowType
        super().__init__(None, flags.FramelessWindowHint | flags.WindowStaysOnTopHint)
        self.controller = controller
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.setStyleSheet(f"background:{C.BG};color:{C.PRI}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 30, 24, 30)
        for title, size in [("S E N T I N E L A", 22),
                            ("Câmera sob demanda  •  Interações podem gerar fotos locais", 11)]:
            label = QLabel(title)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setFont(hud_font(size))
            layout.addWidget(label)
        hud = HudCanvas("face.png")
        hud.state = "LISTENING"
        layout.addWidget(hud, 1)
        self.entry = QLineEdit()
        self.entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.entry.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.entry.setFont(hud_font(12))
        self.entry.setPlaceholderText("Diga ou digite o comando de voz")
        self.entry.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.entry.setMaxLength(80)
        self.entry.returnPressed.connect(self.submit)
        layout.addWidget(self.entry)
        for widget in (self, *self.findChildren(QWidget)):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

    def submit(self):
        text = self.entry.text()
        self.entry.clear()
        if command(text) is False:
            self.controller.toggle(False)
            self.controller.host._island.restore(conversations=False)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseMove,
                            QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self.controller.activity()
        return False

    def closeEvent(self, event):
        if self.controller.session:
            event.ignore()
        else:
            event.accept()


class Sentinel:
    def __init__(self, host):
        self.host = host
        self.session = None
        self.covers = []
        self.worker = None
        self.notify = None
        QApplication.instance().screenAdded.connect(self.add_screen)

    def add_screen(self, screen):
        if self.session:
            cover = Cover(self, screen)
            self.covers.append(cover)
            cover.showFullScreen()
            cover.activateWindow()
            cover.entry.setFocus()

    def activity(self):
        if not self.session or time.monotonic() < self.next_check:
            return
        if self.worker and self.worker.is_alive():
            return
        self.next_check = time.monotonic() + 15
        self.session.attempts += 1
        self.worker = threading.Thread(target=self.check_activity, args=(self.session,), daemon=True)
        self.worker.start()

    def check_activity(self, session):
        photos, errors = session.photos, session.errors
        session.check(self.host.current_camera_frame())
        if self.notify and session.active:
            detail = (LABELS[session.last_match] + ". Foto salva no PC." if session.photos > photos else
                      "Falha na câmera ou na gravação." if session.errors > errors else
                      "Nenhum rosto detectado.")
            self.notify("Atividade no PC. " + detail)

    def toggle(self, enabled):
        if enabled and not self.session:
            self.host.desktop_access.cancel()
            self.host.stop_camera_stream()
            self.next_check = time.monotonic() + 3
            self.session = Session()
            self.was_visible = self.host.isVisible()
            self.island_visible = self.host._island.isVisible()
            for screen in QApplication.screens():
                self.add_screen(screen)
            self.host._island.hide()
            self.host.hide()
        if enabled:
            return "Modo sentinela ativado."
        if not self.session:
            return "Modo sentinela já está desligado."
        report = "Modo sentinela desativado. " + self.session.finish()
        if self.worker and self.worker.is_alive():
            report += " Verificação em andamento cancelada."
        self.session = None
        self.host.setVisible(self.was_visible)
        self.host._island.setVisible(self.island_visible)
        for cover in self.covers:
            cover.hide()
            cover.deleteLater()
        self.covers.clear()
        self.host._log_sig.emit("SYS: " + report)
        self.host._content_sig.emit("Sentinela", report)
        return report
