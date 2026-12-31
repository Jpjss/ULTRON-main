"""Local, event-triggered camera check. No identity recognition."""
import re
import threading
from datetime import datetime
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parents[1] / "memory" / "sentinela"
LABELS = {"owner": "Perfil cadastrado provável", "unknown": "Rosto não reconhecido",
          "multiple": "Vários rostos", "unverified": "Rosto sem comparação"}


def command(text):
    match = re.fullmatch(
        r"(?:(?:hey )?(?:ultron|jarvis)[, ]+)?(?:por favor[, ]+)?"
        r"(desativar|desative|desativa|ativar|ative|ativa) (?:o )?modo (?:sentinela|sentila)"
        r"(?:[, ]+(?:ultron|jarvis|por favor))?[.!?]*",
        " ".join(text.casefold().split()))
    return None if not match else match[1].startswith("a")


def portrait(live=None):
    import cv2
    from actions.screen_processor import camera_options
    detector = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if live:
        import numpy as np
        frame = cv2.imdecode(np.frombuffer(live, np.uint8), cv2.IMREAD_GRAYSCALE)
        return live if len(detector.detectMultiScale(frame, 1.15, 5, minSize=(55, 55))) else None
    for index, backend in camera_options():
        cap = cv2.VideoCapture(index, backend)
        try:
            if not cap.isOpened():
                continue
            seen = False
            for _ in range(12):
                ok, frame = cap.read()
                if not ok or frame is None:
                    continue
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                if gray.mean() < 3:
                    continue
                seen = True
                if len(detector.detectMultiScale(gray, 1.15, 5, minSize=(55, 55))):
                    ok, data = cv2.imencode(".jpg", frame)
                    if not ok:
                        raise RuntimeError("JPEG")
                    return data.tobytes()
            if seen:
                return None
        finally:
            cap.release()
    raise RuntimeError("Webcam indisponível")


class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = True
        self.attempts = self.photos = self.errors = 0
        self.last_match = "unverified"
        self.owner_count = 0

    def check(self, live=None):
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_%f")
        try:
            data = portrait(live) if live else portrait()
            if data:
                from core.owner_face import classify
                match = classify(data)
            with self.lock:
                if self.active:
                    DIRECTORY.mkdir(parents=True, exist_ok=True)
                    if data:
                        temp = DIRECTORY / (stamp + ".tmp")
                        temp.write_bytes(data)
                        temp.replace(DIRECTORY / (stamp + ".jpg"))
                        self.photos += 1
                        self.last_match = match
                        self.owner_count += int(match == "owner")
                        (DIRECTORY / (stamp + ".match")).write_text(match, encoding="ascii")
                    else:
                        (DIRECTORY / (stamp + ".activity")).touch()
        except Exception as exc:
            print(f"[Sentinela] {type(exc).__name__}: {exc}")
            with self.lock:
                self.errors += 1
                if self.active:
                    try:
                        DIRECTORY.mkdir(parents=True, exist_ok=True)
                        (DIRECTORY / (stamp + ".error")).touch()
                    except OSError:
                        print("[Sentinela] Histórico indisponível")

    def finish(self):
        with self.lock:
            self.active = False
            if not self.attempts:
                return "Nenhuma interação detectada."
            result = "Houve atividade no computador. "
            if self.photos:
                result += f"Fotos com rosto: {self.photos}. Compatíveis com o perfil: {self.owner_count}."
            else:
                result += "Nenhuma foto salva."
            if self.errors:
                result += " Houve falha na captura ou gravação."
            return result
