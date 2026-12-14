"""Memória dos aplicativos com janelas abertas no Windows."""
from collections import defaultdict

import psutil

PLUGIN = {
    "name": "memoria_apps",
    "description": "Lista aplicativos abertos no Windows por uso de RAM e identifica o maior consumidor.",
    "parameters": {"type": "OBJECT", "properties": {}},
}


def _visible_apps():
    import win32gui
    import win32process

    pids = set()

    def collect(window, _):
        if win32gui.IsWindowVisible(window) and win32gui.GetWindowTextLength(window):
            pids.add(win32process.GetWindowThreadProcessId(window)[1])

    win32gui.EnumWindows(collect, None)
    return pids


def run(parameters, player=None, session_memory=None):
    try:
        visible = _visible_apps()
        names = set()
        totals = defaultdict(int)
        for proc in psutil.process_iter(["name", "memory_info"]):
            name = proc.info["name"]
            memory = proc.info["memory_info"]
            if name and memory:
                totals[name] += memory.rss
                if proc.pid in visible:
                    names.add(name)
        if not names:
            return "Não encontrei janelas de aplicativos nesta sessão."
        ranking = sorted(names, key=totals.get, reverse=True)
        rows = [f"{name}: {totals[name] / 2**20:.1f} MiB" for name in ranking]
        return "RAM aproximada por executável, do maior para o menor: " + "; ".join(rows)
    except Exception as exc:
        return f"Não consegui consultar os aplicativos nesta sessão ({type(exc).__name__})."
