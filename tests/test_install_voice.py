from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from core import install_voice as iv
from memory import config_manager as config


class VoiceInstallerTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        paths = patch.multiple(config, CONFIG_DIR=self.folder,
                               CONFIG_FILE=self.folder / "api_keys.json")
        paths.start()
        self.addCleanup(paths.stop)

    def test_new_install_and_repeat(self):
        iv.configure(self.folder)
        saved = config.load_api_keys()
        self.assertEqual(config.get_provider_mode(), "pipeline")
        self.assertEqual(config.get_pipeline(), dict(stt=iv.STT, llm=iv.GEMINI, tts="kokoro"))
        self.assertTrue(config.get_wake_word_enabled())
        self.assertIn("googleapis.com", config.get_provider_config(iv.GEMINI)["base_url"])
        voice = config.get_provider_config(iv.STT)
        self.assertEqual(voice["model"], "small")
        self.assertEqual(voice["language"], "pt")
        self.assertTrue(voice["headset_mode"])
        self.assertIn("Sysapp", voice["hotwords"])
        iv.configure(self.folder)
        self.assertEqual(config.load_api_keys(), saved)

    def test_upgrade(self):
        config.save_wake_word_enabled(False)
        config.save_providers(mode="pipeline", pipeline=dict(stt=iv.STT, llm=iv.GEMINI, tts="system"),
                              creds={iv.GEMINI: dict(model="custom", api_key="fake"),
                                     iv.STT: dict(model="base", hotwords="custom")})
        iv.configure(self.folder)
        self.assertEqual(config.get_provider_config(iv.STT)["model"], "small")
        self.assertEqual(config.get_provider_config(iv.STT)["hotwords"], "custom")
        self.assertEqual(config.get_provider_config(iv.GEMINI)["api_key"], "fake")
        self.assertEqual(config.get_provider_config(iv.GEMINI)["model"], "custom")
        self.assertEqual(config.get_pipeline()["tts"], "system")
        self.assertFalse(config.get_wake_word_enabled())

    def test_existing_live(self):
        config.save_providers(mode=config.PROVIDER_MODE_GEMINI)
        iv.configure(self.folder)
        self.assertEqual(config.get_provider_mode(), config.PROVIDER_MODE_GEMINI)

    def test_load_failure_does_not_write(self):
        with patch.object(iv, "model_path", return_value=self.folder), patch(
                "faster_whisper.WhisperModel", side_effect=RuntimeError("invalid")):
            with self.assertRaises(RuntimeError):
                iv.main("apply")
        self.assertFalse(config.config_exists())
