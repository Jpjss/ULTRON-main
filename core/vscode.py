"""Route explicit Windows VS Code requests without fuzzy editor matching."""
import os
from pathlib import Path
import re
import subprocess
import time

from core import appidentity


def requested(text):
    return bool(re.fullmatch(
        r"(?:ultron[, ]+)?(?:por favor[, ]+)?"
        r"(?:(?:voc[eê] )?(?:pode|consegue) |(?:quero|preciso) que (?:voc[eê] )?)?"
        r"(?:abra|abre|abrir|inicie|iniciar|traga|mostre|restaure|foque)"
        r" (?:para mim |pra mim )?(?:(?:a )?(?:aba|janela) (?:já aberta |aberta )?do )?"
        r"(?:o |no )?(?:microsoft )?(?:v[. ]*s[. ]*|v[êe] esse |visual e?st[uú]dio )"
        r"c[oó]d[ei]?"
        r"(?:,? (?:por favor|para mim|pra mim|novamente|de novo|para a frente|pra frente))*[.?! ]*",
        " ".join(text.casefold().split())))


def executable():
    folders = [Path.home() / "AppData/Local/Programs"]
    for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(key):
            root = Path(os.environ[key])
            folders.append(root / "Programs" if key == "LOCALAPPDATA" else root)
    for folder in folders:
        path = folder / "Microsoft VS Code" / "Code.exe"
        if path.is_file():
            return path


def windows():
    return [match for match in appidentity.running("Visual Studio Code", include_self=True)
            if match.name.casefold() == "code.exe" and match.titles]


def open_editor():
    try:
        matches = windows()
        if not matches:
            path = executable()
            if not path:
                return "Não encontrei o executável do Visual Studio Code."
            subprocess.Popen([str(path), "--reuse-window"], cwd=str(path.parent))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                time.sleep(0.4)
                matches = windows()
                if matches:
                    break
        for match in matches:
            if appidentity.focus(match):
                return "Visual Studio Code em primeiro plano."
        if matches:
            return "O Visual Studio Code está aberto, mas o Windows não confirmou o foco."
        return "Solicitei a abertura do Visual Studio Code, mas não consegui confirmar a janela."
    except Exception as exc:
        return f"Não consegui confirmar a abertura do Visual Studio Code ({type(exc).__name__})."
