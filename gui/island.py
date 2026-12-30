"""Floating HUD. All widget updates run on the Qt thread."""
import math
import re
import sys
import time
from collections import deque

from PyQt6.QtCore import Qt, QRectF, QRect, QTimer, QPropertyAnimation, QEasingCurve, QEvent
from PyQt6.QtGui import QColor, QPainter, QPen, QFont, QLinearGradient, QRadialGradient
from PyQt6.QtWidgets import QApplication, QWidget, QPushButton, QPlainTextEdit


STATES = {
    "SLEEPING": ("Em repouso", "#98a8cd"),
    "LISTENING": ("Ouvindo", "#38edbd"),
    "SPEAKING": ("Falando", "#ff975b"),
    "THINKING": ("Pensando", "#bdabff"),
    "MUTED": ("Microfone off", "#ffbd70"),
}


def notice(line):
    """Whitelist summaries. Never mirror raw conversation text in the overlay."""
    prefix, _, body = line.partition(":")
    body = body.strip()
    if prefix == "SYS" and body.startswith("WhatsApp •"):
        if "Nova prévia" in body or "mensagem nova" in body:
            return "WhatsApp", "Nova mensagem"
        if "Atividade na conversa" in body:
            return "WhatsApp", "Atividade detectada"
    if prefix.casefold() in ("you", "você") or not body:
        return
    if body.startswith("Awaiting confirmation"):
        return "ULTRON", "Confirmação pendente"
    if body.startswith(("Agenda de ", "Na agenda de ")):
        count = re.search(r"(um|\d+) compromissos?\b", body)
        first = re.search(r"\. (\d{1,2}) de ([a-zç]+), às (\d\d:\d\d),",body)
        detail = count[0] if count else "Sem compromissos"
        if first:
            detail += f" · {first[1]} {first[2][:3]} {first[3]}"
        return "Agenda", detail
    if body.startswith(("Você recebeu ", "Nenhum e-mail")):
        count = re.search(r"(um|\d+) e-mails?\b", body)
        if count or body.startswith("Nenhum e-mail"):
            return "Gmail", count[0] if count else "Nenhum e-mail"
    if body.startswith("Mantis."):
        count = re.search(r"(um|\d+) chamados?\b", body)
        return "Mantis", count[0] if count else "Consulta concluída"


def spotify_title():
    """Read only Spotify desktop window captions. No network or media permissions."""
    if sys.platform != "win32":
        return ""
    try:
        import win32gui
        import win32process
        import psutil
        found = []

        def visit(hwnd, _):
            if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd).startswith("Chrome_WidgetWin_"):
                try:
                    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                    if psutil.Process(pid).name().lower() == "spotify.exe":
                        title = win32gui.GetWindowText(hwnd)
                        if " - " in title:
                            found.append(title[:150])
                except (OSError, psutil.Error):
                    pass
            return True

        win32gui.EnumWindows(visit, None)
        return found[0] if found else ""
    except (ImportError, OSError, RuntimeError):
        return ""


class Island(QWidget):
    def __init__(self, window):
        flags = Qt.WindowType
        super().__init__(None, flags.Tool | flags.FramelessWindowHint |
                         flags.WindowStaysOnTopHint | flags.WindowDoesNotAcceptFocus)
        self.host = window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("ULTRON • Ilha dinâmica")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.events = deque(maxlen=3)
        self.state = "STARTING"
        self.track = ""
        self.expanded = False
        self.until = 0
        self.monitoring = False
        self.confirmation = None
        self.confirm_text = QPlainTextEdit(self)
        self.confirm_text.setReadOnly(True)
        self.confirm_text.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.confirm_text.setStyleSheet("background:#07141b;color:#e3f7ff;border:1px solid #23515a;"
                                        "border-radius:8px;padding:5px;font:13px 'Segoe UI';")
        self.confirm_text.hide()
        self.decisions = []
        self.animation = QPropertyAnimation(self, b"geometry", self)
        self.animation.setDuration(210)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.finished.connect(self.layout_buttons)
        self.buttons = []
        for label, callback in (("Microfone", window._toggle_mute),
                                ("Acordar", window._tap_wake_manual),
                                ("Abrir", self.restore), ("Ocultar", window._toggle_island)):
            button = QPushButton(label, self)
            button.setStyleSheet("""
                QPushButton {background:#102329; border:1px solid #23515a; border-radius:10px;
                             color:#c1f5fc; font: 600 11px 'Segoe UI';}
                QPushButton:hover {background:#16414b; border-color:#3ee4f8; color:white;}
                QPushButton:pressed {background:#006b79;}
                QPushButton:disabled {color:#80949b; background:#0a191e;}
            """)
            button.clicked.connect(callback)
            button.hide()
            self.buttons.append(button)
        self.collapse = QTimer(self)
        self.collapse.setSingleShot(True)
        self.collapse.timeout.connect(self.fold)
        self.frames = QTimer(self)
        self.frames.timeout.connect(self.update)
        self.media = QTimer(self)
        self.media.timeout.connect(self.refresh_track)
        self.screen_ref = None
        QApplication.instance().primaryScreenChanged.connect(self.bind_screen)
        window.installEventFilter(self)
        window._log_sig.connect(self.on_log)
        window._content_sig.connect(self.content)
        window._wa_active_sig.connect(self.whatsapp)
        self.sync_buttons()

    def eventFilter(self, obj, event):
        if obj is self.host and event.type() == QEvent.Type.Close:
            self.hide()
        return False

    def bind_screen(self, screen):
        if not screen:
            return
        if screen and screen is not self.screen_ref:
            self.screen_ref = screen
            screen.availableGeometryChanged.connect(self.place)
        self.place()

    def target(self):
        area = QApplication.primaryScreen().availableGeometry()
        w, h = (400, 221) if self.expanded else ((310, 40) if self.flash() else (222, 38))
        if self.confirmation:
            w,h = 438,248
        w = min(w, area.width()-12)
        return QRect(area.x()+(area.width()-w)//2, area.y()+5, w, h)

    def place(self):
        self.animation.stop()
        self.setGeometry(self.target())
        self.layout_buttons()

    def animate(self):
        self.animation.stop()
        self.animation.setStartValue(self.geometry())
        self.animation.setEndValue(self.target())
        self.animation.start()

    def showEvent(self, event):
        self.bind_screen(QApplication.primaryScreen())
        self.set_state(self.state)
        super().showEvent(event)

    def hideEvent(self, event):
        self.frames.stop()
        self.media.stop()
        self.collapse.stop()
        self.animation.stop()
        self.expanded = False
        super().hideEvent(event)

    def set_state(self, state):
        self.state = state
        self.sync_buttons()
        if self.isVisible():
            self.frames.start(50 if state in ("LISTENING","THINKING","SPEAKING") else 1000)
        self.update()

    def sync_buttons(self):
        self.buttons[0].setText("Ligar mic" if self.host._muted else "Silenciar")
        wake = self.host._wake_state() if self.host.wake_get_state else {}
        self.buttons[1].setEnabled(bool(wake.get("enabled")))
        self.buttons[1].setToolTip("" if wake.get("enabled") else "Ative o Hey Jarvis em Controles")
        self.buttons[1].setText("Acordar" if not wake.get("awake",True) else "Repouso")
        self.buttons[2].setText("Conversas" if self.monitoring else "Abrir")

    def whatsapp(self, active):
        self.monitoring = active
        self.sync_buttons()

    def layout_buttons(self):
        if self.confirmation:
            self.confirm_text.setGeometry(15,44,self.width()-30,140)
            width = (self.width()-38)//2
            for idx, button in enumerate(self.decisions):
                button.setGeometry(15+idx*(width+8),195,width,38)
            return
        width = (self.width()-50)//4
        for index, button in enumerate(self.buttons):
            button.setGeometry(16+index*(width+6), 173, width, 32)
            button.setVisible(self.expanded)

    def show_confirmation(self, pending):
        from core import confirm
        self.clear_confirmation()
        self.collapse.stop()
        self.media.stop()
        self.confirmation = pending
        for b in self.buttons:
            b.hide()
        self.confirm_text.setPlainText(pending.detail or pending.title)
        self.confirm_text.show()
        for ok in (False,True):
            label = "Enviar" if pending.key in confirm.WHATSAPP_KEYS else "Confirmar"
            b = QPushButton(label if ok else "Cancelar", self)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("QPushButton{font:bold 13px 'Segoe UI';border-radius:10px;"
                            + ("background:#39e7c2;color:#041d21;" if ok else "background:#263640;color:white;")
                            + "} QPushButton:hover{border:2px solid #ecffff;}")
            b.clicked.connect(lambda _, value=ok: confirm.resolve(value,expected=pending))
            self.decisions.append(b)
            b.show()
        self.place()
        self.update()

    def clear_confirmation(self):
        if not self.confirmation:
            return
        self.confirmation = None
        self.confirm_text.clear()
        self.confirm_text.hide()
        for b in self.decisions:
            b.hide()
            b.deleteLater()
        self.decisions.clear()
        self.fold()

    def restore(self, checked=False, *, conversations=True):
        self.fold()
        if self.host.isMinimized():
            self.host.showNormal()
        self.host.show()
        self.host.raise_()
        self.host.activateWindow()
        if self.monitoring and conversations:
            self.host._review_whatsapp()

    def mousePressEvent(self, event):
        if not self.confirmation and event.button()==Qt.MouseButton.LeftButton:
            self.restore(conversations=False)

    def enterEvent(self, event):
        if self.confirmation:
            return
        self.collapse.stop()
        if not self.expanded:
            self.sync_buttons()
            self.expanded = True
            self.animate()
            self.refresh_track()
            self.media.start(4000)

    def refresh_track(self):
        self.track = spotify_title()
        self.update()

    def leaveEvent(self, event):
        self.collapse.start(320)

    def fold(self):
        if self.confirmation:
            return
        self.expanded = False
        self.media.stop()
        self.layout_buttons()
        self.animate()

    def on_log(self, line):
        info = notice(line)
        if info:
            self.push(*info)

    def content(self, title, body):
        if title.upper()=="TERMINAL":
            pid = re.search(r"\bPID\s+\d+", body, re.I)
            progress = re.search(r"\b\d{1,3}%",body)
            status = "Concluído" if "terminou após" in body else "Monitor interrompido" if "Perdi acesso" in body else ""
            parts = [m[0] for m in (pid,progress) if m]
            if status:
                parts.append(status)
            self.push("Terminal", " · ".join(parts) or "Atualização do processo")
        elif title.upper()=="MANTIS":
            self.push("Mantis", "Resultado no painel")

    def push(self, source, description):
        if not self.isVisible():
            return
        now = time.monotonic()
        if self.events and self.events[0][0]==source and now-self.events[0][3]<2:
            self.events.popleft()
        self.events.appendleft((source,description,time.strftime("%H:%M"),now))
        self.until = now+6
        if not self.expanded:
            self.animate()
        QTimer.singleShot(6100, self.finish_notice)
        self.update()

    def flash(self):
        return bool(self.events and time.monotonic()<self.until)

    def finish_notice(self):
        if self.isVisible() and not self.expanded and not self.flash():
            self.animate()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w,h = self.width(),self.height()
        t = time.monotonic()
        label, tint = STATES.get(self.state, ("ULTRON","#42e3fa"))
        ink = QColor(tint)
        bg = QLinearGradient(0,0,w,h)
        bg.setColorAt(0,QColor("#0b2027"))
        bg.setColorAt(.6,QColor("#050c12"))
        bg.setColorAt(1,QColor("#09161e"))
        p.setBrush(bg)
        p.setPen(QPen(QColor("#296473"),1))
        p.drawRoundedRect(QRectF(1,1,w-2,h-2),18,18)
        glow=QRadialGradient(23,19,18)
        glow.setColorAt(0,ink)
        halo = QColor(ink)
        halo.setAlpha(60)
        glow.setColorAt(.36,halo)
        glow.setColorAt(1,QColor(0,0,0,0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QRectF(5,1,36,36))
        p.setPen(QPen(ink,1.5))
        for a in (0,120,240):
            p.drawArc(QRectF(13,9,20,20),int((a+t*48)%360*16),1450)
        p.setBrush(ink)
        p.drawEllipse(QRectF(20,16,6,6))

        def write(x,y,width,value,size,color,bold=False):
            font=QFont("Segoe UI")
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            value=p.fontMetrics().elidedText(value,Qt.TextElideMode.ElideRight,max(0,width))
            p.drawText(QRect(x,y,width,22),Qt.AlignmentFlag.AlignVCenter,value)

        summary = self.events[0][0]+"  ·  "+self.events[0][1] if self.flash() and not self.expanded else label
        if self.confirmation:
            write(43,8,w-55,self.confirmation.title,14,"#eefaff",True)
            p.end()
            return
        write(43,8,w-117,summary,12,"#eefaff",True)
        p.setPen(QPen(ink,2.5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        for i in range(11):
            amp = 1
            if self.state in ("SPEAKING","LISTENING","THINKING"):
                amp += (8 if self.state=="SPEAKING" else 5)*abs(math.sin(3*t+i*.67))*math.sin(math.pi*i/10)
            x=w-60+i*4
            p.drawLine(x,19-int(amp),x,19+int(amp))
        if self.expanded and h>60:
            write(17,42,w-34,"ATIVIDADE RECENTE",10,"#65cdda",True)
            write(w-109,42,96,"MIC OFF" if self.host._muted else "MIC ATIVO",10,"#92abb6",True)
            rows=list(self.events)
            if self.track:
                rows.insert(0,("Spotify",self.track,"",t))
            if not rows:
                write(17,80,w-34,"Nenhuma notificação nesta sessão",13,"#91aab4")
                write(17,105,w-34,"Clique na barra para abrir o ULTRON.",12,"#73949e")
            for i,(source,detail,at,_) in enumerate(rows[:3]):
                y=69+i*32
                write(17,y,83,source,12,"#7ce6f0",True)
                write(104,y,w-173,detail,12,"#e0eef4")
                write(w-54,y,46,at,11,"#89a3b0")
        p.end()
