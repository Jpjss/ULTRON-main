"""Local grants for a single authenticated desktop session."""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton
from gui.style import hud_font
from gui.theme import C


class DesktopAccess:
    def __init__(self, host):
        self.host = host
        self.dialog = self.stop = None

    def cancel(self):
        if self.stop:
            self.stop.set()
        if self.dialog:
            self.dialog.close()
            self.dialog.deleteLater()
        self.stop = self.dialog = None

    def request(self, stop, permission):
        if permission is None:
            if self.stop is stop:
                self.cancel()
            return
        settings = getattr(self.host, "_guard_settings", None)
        if stop.is_set() or self.host.sentinel.session or self.stop or (settings and settings.isVisible()):
            stop.set()
            return
        self.stop = stop
        box = self.dialog = QDialog(self.host, Qt.WindowType.WindowStaysOnTopHint)
        box.setWindowTitle("ULTRON • Acesso remoto")
        box.setFont(hud_font(11))
        box.setStyleSheet(f"background:{C.BG};color:{C.TEXT};")
        layout = QVBoxLayout(box)
        title = QLabel("Um celular pareado solicitou a tela principal.\nAutorizar por até 10 minutos?")
        layout.addWidget(title)
        if permission.code:
            title.setText(f"Código no celular: {permission.code}\nCadastre apenas se o código coincidir.\n"
                          "Este navegador poderá controlar o PC sem nova confirmação.")
        elif not permission.trusted:
            title.setText("Outro navegador pediu para ver a tela por 10 minutos.\nMouse e teclado bloqueados.")
        def button(text, callback):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.setStyleSheet(f"border:1px solid {C.PRI};padding:10px;color:{C.TEXT}")
            b.clicked.connect(callback)
            layout.addWidget(b)
            return b
        def grant(mode):
            if stop.is_set() or permission.done():
                return
            view.hide()
            control.hide()
            title.setText("Compartilhando • " + ("Mouse e teclado" if mode != "view" else "Só visualização"))
            end.setText("Encerrar compartilhamento")
            box.adjustSize()
            box.move(16, 64)
            permission.set_result(mode)
        view = button("Somente visualizar", lambda: grant("view"))
        control = button("Cadastrar celular e permitir controle", lambda: grant("register"))
        control.setVisible(bool(permission.code))
        end = button("Recusar", self.cancel)
        if not permission.trusted:
            end.setFocus()
        box.finished.connect(lambda _: stop.set())
        if permission.trusted:
            box.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
            box.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            grant("control")
            box.show()
        else:
            box.show()
            box.raise_()
        QTimer.singleShot(30000, lambda: self.cancel() if self.stop is stop and not permission.done() else None)
