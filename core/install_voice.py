"""Prepare local recognition and apply its settings after installer checks."""
from pathlib import Path
import sys

from memory import config_manager as config

STT = "whisper@local"
GEMINI = "openai_compat@gemini"
HOTWORDS = ("Ultron, Jarvis, Sysapp, ERP, migração de dados, SQL, Python, "
            "WhatsApp, Google Agenda, Bloco de Notas")


def model_path(offline):
    from huggingface_hub import snapshot_download

    previous = config.get_provider_config(STT).get("small_path")
    if previous:
        folder = Path(previous)
        if all((folder / name).is_file() for name in
               ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")):
            return folder.resolve()
    return Path(snapshot_download(
        "Systran/faster-whisper-small", local_files_only=offline,
        max_workers=1, allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary*"],
    )).resolve()


def configure(folder):
    from providers.llm_openai import CATALOG

    settings = config.load_api_keys()
    if config.config_exists() and not settings:
        import json
        if json.loads(config.CONFIG_FILE.read_text(encoding="utf-8")) != {}:
            raise ValueError("Configuração inválida. Nenhuma alteração aplicada.")
    providers = config.get_providers()
    previous = config.get_provider_config(STT)
    voice = dict(backend="local", model="small", language="pt", headset_mode=True,
                 small_path=str(folder), hotwords=previous.get("hotwords") or HOTWORDS,
                 device=previous.get("device") or "cpu")
    creds = {STT: voice}
    pipeline = None
    mode = None
    if not providers.get("mode") and not settings.get("local_only"):
        mode = config.PROVIDER_MODE_PIPELINE
    if mode or providers.get("mode") == config.PROVIDER_MODE_PIPELINE:
        current = config.get_pipeline()
        pipeline = {"stt": current.get("stt") or STT,
                    "llm": current.get("llm") or GEMINI}
        if "tts" not in current:
            pipeline["tts"] = "kokoro"
        if pipeline["llm"] == GEMINI:
            defaults = next(item["values"] for item in CATALOG if item["id"] == "gemini")
            existing = config.get_provider_config(GEMINI)
            creds[GEMINI] = {k: defaults[k] for k in ("base_url", "model") if not existing.get(k)}
    config.save_providers(mode=mode, pipeline=pipeline, creds=creds)
    if "wake_word_enabled" not in settings:
        config.save_wake_word_enabled(True)
    saved = config.get_provider_config(STT)
    if any(saved.get(k) != v for k, v in voice.items()):
        raise RuntimeError("Não foi possível confirmar as configurações do Whisper.")
    if config.get_provider_mode() == "pipeline" and config.get_pipeline().get("stt") == STT:
        print("Whisper Small ativo: português, ganho automático, filtro e vocabulário.")
    else:
        print("Whisper Small preparado. Modo de conversa anterior preservado.")


def main(stage):
    if stage == "download":
        print("Whisper Small:", model_path(offline=False))
    elif stage == "apply":
        from faster_whisper import WhisperModel
        folder = model_path(offline=True)
        WhisperModel(str(folder), device="cpu", compute_type="int8", local_files_only=True)
        configure(folder)
    else:
        raise ValueError(stage)


if __name__ == "__main__":
    main(sys.argv[1])
