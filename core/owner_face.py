"""One local reference, protected by the current Windows account. Not authentication."""
import hashlib
from pathlib import Path
import threading

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / ".venv" / "ultron-face"
PROFILE = ROOT / "memory" / "sentinela" / "owner.dpapi"
FILES = {
    "face_detection_yunet/face_detection_yunet_2023mar.onnx":
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    "face_recognition_sface/face_recognition_sface_2021dec.onnx":
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}
_lock = threading.Lock()
_models = None


def prepare():
    import requests
    MODELS.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        dest = MODELS / Path(name).name
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == digest:
            continue
        response = requests.get("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/" + name,
                                timeout=(10, 90))
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != digest:
            raise ValueError("Não foi possível verificar o modelo de reconhecimento.")
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(response.content)
        tmp.replace(dest)
    models()


def models():
    global _models
    if _models is None:
        detector, recognizer = [str(MODELS / Path(name).name) for name in FILES]
        _models = (cv2.FaceDetectorYN.create(detector, "", (320, 320), 0.85),
                   cv2.FaceRecognizerSF.create(recognizer, ""))
    return _models


def features(jpeg):
    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        return []
    with _lock:
        detector, recognizer = models()
        detector.setInputSize((frame.shape[1], frame.shape[0]))
        _, faces = detector.detect(frame)
        if faces is None:
            return []
        return [recognizer.feature(recognizer.alignCrop(frame, face)).flatten().copy()
                for face in faces]


def store(jpeg):
    import win32crypt
    faces = features(jpeg)
    if len(faces) != 1:
        raise ValueError("Mantenha apenas o seu rosto no centro e tente novamente.")
    encrypted = win32crypt.CryptProtectData(faces[0].tobytes(), "ULTRON", None, None, None, 1)
    PROFILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROFILE.with_suffix(".tmp")
    tmp.write_bytes(encrypted)
    tmp.replace(PROFILE)


def classify(jpeg):
    if not PROFILE.exists():
        return "unverified"
    try:
        import win32crypt
        raw = win32crypt.CryptUnprotectData(PROFILE.read_bytes(), None, None, None, 1)[1]
        reference = np.frombuffer(raw, np.float32)
        faces = features(jpeg)
        if not faces:
            return "unverified"
        if len(faces) > 1:
            return "multiple"
        face = faces[0]
        score = np.dot(reference, face) / (np.linalg.norm(reference) * np.linalg.norm(face))
        return "owner" if score >= 0.50 else "unknown"
    except Exception as exc:
        print(f"[Sentinela] Identificação indisponível: {type(exc).__name__}")
        return "unverified"
