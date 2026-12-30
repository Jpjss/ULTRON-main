import unittest
import numpy as np
from types import SimpleNamespace
from unittest.mock import patch, Mock
from actions import screen_processor as vision


@unittest.skipUnless(vision.sys.platform == "win32", "Windows camera selection")
class CameraTests(unittest.TestCase):
    def setUp(self):
        self.devices = [SimpleNamespace(index=0, name="Integrated Camera", vid=1),
                        SimpleNamespace(index=1, name="i-Look 317", vid=2)]
        self.enterContext(patch("cv2_enumerate_cameras.enumerate_cameras", return_value=self.devices))
        self.enterContext(patch("memory.config_manager.load_api_keys", return_value={}))
        self.enterContext(patch.object(vision, "_get_os", return_value="windows"))

    def test_selection(self):
        for source, index in [("usb", 1), ("notebook", 0), ("i-Look 317", 1)]:
            self.assertEqual([i for i, _ in vision.camera_options(source)], [index, index])

    def test_missing(self):
        self.devices.pop()
        with self.assertRaises(RuntimeError):
            vision.camera_options("usb")

    def test_retry_same_device(self):
        first, second = Mock(), Mock()
        first.isOpened.return_value = False
        dark = np.zeros((32, 32, 3), dtype=np.uint8)
        second.read.side_effect = [(True, dark), (True, dark + 100)]
        with patch.object(vision.cv2, "VideoCapture", side_effect=[first, second]), patch.object(
                vision, "_encode_camera", return_value=(b"img", "image/jpeg")):
            self.assertEqual(vision._capture_camera("usb", with_device=True)[2:], (1, vision.cv2.CAP_MSMF))
        first.release.assert_called_once()
        self.assertEqual(second.read.call_count, 2)
        second.release.assert_called_once()
