import subprocess
import sys
import unittest

from core import wake_word


class WakeStartupTests(unittest.TestCase):
    @unittest.skipUnless(wake_word.is_ready(), "Requires local Hey Jarvis ONNX models")
    def test_cold_start_during_ui_checks(self):
        # A fresh interpreter ensures earlier tests cannot mask an import race.
        subprocess.run([sys.executable, "-c", """
from concurrent.futures import ThreadPoolExecutor
import sys
from core.wake_word import is_ready, WakeWordDetector

assert is_ready()
assert "openwakeword" not in sys.modules
detector = WakeWordDetector(on_detect=lambda: None)
with ThreadPoolExecutor(max_workers=4) as pool:
    startup = pool.submit(detector.start)
    assert all(pool.map(lambda _: is_ready(), range(100)))
    assert startup.result() and detector.ready
try:
    import numpy as np
    scores = detector._model.predict(np.zeros(16000, dtype=np.int16))
    assert any("hey_jarvis" in name for name in scores), scores
    print(scores)
finally:
    detector.stop()
"""], check=True, timeout=60)
