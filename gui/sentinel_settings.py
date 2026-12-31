import ctypes
import sys
import threading

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton, QCheckBox
from gui.style import hud_font
from gui.theme import C
from memory.config_manager import load_api_keys, update_config


def idle_ms():
    data = (ctypes.c_uint32 * 2)(8, 0)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(data)):
        return (ctypes.windll.kernel32.GetTickCount() - data[1]) & 0xffffffff
    return 0


class Automations:
    def __init__(self, host):
        self.host = host
        config = load_api_keys()
        self.idle = config.get("sentinel_idle") is True
        self.battery = config.get("battery_warning") is True
        self.armed = self.warned = False
        self.timer = QTimer(host)
        self.timer.timeout.connect(self.check)
        if sys.platform == "win32":
            self.timer.start(10000)

    def check(self):
        host = self.host
        settings = getattr(host, "_guard_settings", None)
        if self.idle:
            if idle_ms() < 600000:
                self.armed = False
            elif not (self.armed or host.sentinel.session or host.desktop_access.stop
                      or (settings and settings.isVisible())):
                host._log_sig.emit("SYS: " + host.sentinel.toggle(True))
                self.armed = True
        if self.battery:
            import psutil
            try:
                power = psutil.sensors_battery()
            except OSError:
                return
            low = bool(power and not power.power_plugged and power.percent <= 20)
            if low and not self.warned:
                message = f"Bateria em {power.percent:.0f}%. Conecte o carregador."
                host._log_sig.emit("SYS: " + message)
                host._content_sig.emit("Bateria", message)
            self.warned = low


class Settings(QDialog):
    result = pyqtSignal(str)

    def __init__(self, host):
        super().__init__(host)
        from core.owner_face import PROFILE
        self.setWindowTitle("ULTRON • Sentinela e rotinas")
        self.setFont(hud_font(11))
        self.setStyleSheet(f"QDialog,QLabel,QCheckBox,QPushButton {{background:{C.BG};color:{C.TEXT}}}"
                           f"QPushButton {{border:1px solid {C.PRI};padding:10px}}")
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(QLabel("Olhe sozinho para a webcam. O perfil fica neste PC.\n"
                                "O reconhecimento identifica fotos e não desbloqueia a tela."))
        self.status = QLabel("Perfil cadastrado" if PROFILE.exists() else "Sem perfil")
        layout.addWidget(self.status)
        self.capture = QPushButton("Cadastrar ou substituir meu rosto")
        self.remove = QPushButton("Apagar perfil facial")
        layout.addWidget(self.capture)
        layout.addWidget(self.remove)
        self.capture.clicked.connect(self.enroll)
        self.remove.clicked.connect(self.erase)
        self.result.connect(self.finish)
        forget = QPushButton("Revogar controle remoto do celular cadastrado")
        forget.clicked.connect(self.forget)
        layout.addWidget(forget)
        layout.addWidget(QLabel("Rotinas autorizadas neste PC"))
        rules = host.automations
        for field, key, label in [
            ("idle", "sentinel_idle", "Ativar Sentinela após 10 minutos sem mouse ou teclado"),
            ("battery", "battery_warning", "Avisar no painel com bateria em 20% ou menos fora da tomada"),
        ]:
            option = QCheckBox(label)
            option.setChecked(getattr(rules, field))
            option.toggled.connect(lambda on, f=field, k=key: self.save(f, k, on))
            layout.addWidget(option)

    def forget(self):
        from dashboard.desktop import revoke, registered
        revoke()
        self.status.setText("Falha ao revogar." if registered() else "Controle remoto revogado.")

    def save(self, field, key, enabled):
        try:
            update_config(**{key: enabled})
            setattr(self.parent().automations, field, enabled)
        except Exception:
            self.status.setText("Erro ao salvar a rotina.")

    def erase(self):
        from core.owner_face import PROFILE
        try:
            PROFILE.unlink(missing_ok=True)
            self.status.setText("Sem perfil")
        except OSError:
            self.status.setText("Falha ao apagar o perfil.")

    def enroll(self):
        self.capture.setEnabled(False)
        self.remove.setEnabled(False)
        self.status.setText("Preparando câmera e modelos…")
        frame = self.parent().current_camera_frame()
        def work():
            try:
                from core.owner_face import prepare, store
                prepare()
                if not frame:
                    from actions.screen_processor import _capture_camera
                store(frame or _capture_camera()[0])
                message = "Perfil cadastrado."
            except ValueError as exc:
                message = str(exc)
            except Exception as exc:
                message = f"Falha no cadastro ({type(exc).__name__}). Verifique câmera e modelos."
            self.result.emit(message)
        threading.Thread(target=work, daemon=True).start()

    def finish(self, message):
        self.status.setText(message)
        self.capture.setEnabled(True)
        self.remove.setEnabled(True)
