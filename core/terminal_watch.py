"""Read-only PowerShell process watcher, independent of voice sessions."""
import re
import subprocess
import sys
from pathlib import Path
import threading
import time
import unicodedata

import psutil


def intent(text, recent, registered):
    def fold(s):
        return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    line = re.sub(r"\b(?:poershell|powersehell)\b", "powershell", fold(text))
    line = line.replace("rodadno", "rodando")
    if re.search(r"\b(?:sfc|scan\s*now)\b", line):
        if re.search(r"\b(?:acompanhe|monitore|me avise|acompanhar|monitorar)\b", line) and not re.search(r"\b(?:nao|pare de)\b", line):
            return "sfc"
        if re.search(r"terminou|acabou|andamento|progresso|porcentagem|rodando|%", line):
            return "sfc_status"
    target = r"\b(?:power\s*shell|pwsh|terminal|pid)\b"
    pid = re.search(r"\bpid\s*[:#]?\s*(\d+)\b|\b(\d+)\s*pid\b", line)
    if registered and not pid and re.search(r"\b(?:processo|terminal|powershell|pid)\b", line):
        if re.search(r"\b(?:ainda|rodando|finalizado|continua|status|combinado|pedi para monitorar|avisar quando)\b", line):
            return "status"
    if registered and re.fullmatch(r"\s*(?:ja )?(?:terminou|finalizou|acabou|ainda esta rodando)[?.! ]*", line):
        return "status"
    if registered and re.search(r"\b(?:finalizou|acabou|terminou|aguardando|aguardadno|monitoramento|ainda esta rodando)\b", line):
        if re.search(target, line) or "processo" in line or "aguard" in line or "monitoramento" in line:
            return "status"
    if not re.search(target, line) and not (
            re.search(target, fold(recent)) and
            re.search(r"\b(?:acompanhe e|ate a finalizacao|processo|me avise quando acaba|me avise quando termina)\b", line)):
        return None
    if re.search(r"\b(?:acompanhe|monitore|acompanhar|monitorar|me avise quando)\b", line):
        if re.search(r"\b(?:nao|pare de|deixe de)\b", line):
            return None
        if re.search(r"\b(?:consegue|possivel)\b.*\b(?:monitorar|acompanhar)\b", line):
            return "capability"
        return int(pid[1] or pid[2]) if pid else "start"
    return None


def background_monitor(task):
    """Recognize delegated monitoring requests even when translated by the LLM."""
    text = task.lower()
    if re.search(r"\b(?:sfc|scannow)\b", text) and re.search(r"\b(?:monitor\w*|watch|track|acompanhe)\b", text):
        return "sfc"
    if not re.search(r"\b(?:powershell|pwsh)\b", text):
        return None
    if not re.search(r"\b(?:monitor\w*|watch|track|acompanhe|acompanhar)\b", text):
        return None
    pid = re.search(r"\bpid\s*[:#]?\s*(\d+)\b|\b(\d+)\s*pid\b", text)
    return int(pid[1] or pid[2]) if pid else "start"


def candidates():
    own = psutil.Process()
    excluded = {p.pid for p in [own, *own.parents()]}
    result = []
    for shell in psutil.process_iter():
        try:
            if shell.name().lower() not in ("powershell.exe", "pwsh.exe"):
                continue
            for child in shell.children():
                name = child.name()
                if child.pid not in excluded and name.lower() not in (
                        "conhost.exe", "openconsole.exe", "windowsterminal.exe"):
                    result.append((child, name))
        except psutil.Error:
            continue
    return result


def sfc_progress(pid):
    if sys.platform != "win32":
        return None
    try:
        code = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("sfc_probe.py")), str(pid)],
                              creationflags=subprocess.CREATE_NO_WINDOW, timeout=4).returncode
        return code if 0 <= code <= 100 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


class Watch:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.status = ""
        self.pending = {}
        self.deadline = 0
        self.process = None
        self.sfc = False
        self.updates = False

    def interpret(self, text, recent):
        with self.lock:
            if (self.sfc and re.search(r"%|por cento|porcentagem|percentual|progresso|tempo em tempo", text, re.I)
                    and re.search(r"avisando|avise|sfc|scannow|quanto[s]? (?:%|por cento)|qual o progresso", text, re.I)):
                return "updates"
            if time.monotonic() < self.deadline:
                number = re.fullmatch(r"\s*(?:pid\s*)?(\d+)(?:\s*pid)?[.! ]*", text.lower())
                if number:
                    return int(number[1])
                if re.search(r"power\w*shell.*(?:1|um|uma)\b", text.lower()):
                    return "choices"
            return intent(text, recent, bool(self.status))

    def confirm_offer(self, previous):
        if (re.search(r"\b(?:powershell|terminal|pwsh)\b", previous, re.I)
                and re.search(r"\bmonitor\w*", previous, re.I) and "?" in previous):
            return "status" if self.running else "start"
        return None

    def request(self, action, notify):
        with self.lock:
            if action == "updates":
                self.updates = True
                return self.status + (" Vou avisar a cada 30 segundos se houver novo percentual legível." if self.running else "")
            if action == "sfc_status":
                return self.status if self.sfc else "Não tenho acompanhamento registrado do SFC."
            if action == "sfc" and self.running and not self.sfc:
                return "Não iniciei o SFC. " + self.status
            if action == "sfc" and not self.running:
                self.deadline = 0
                self.sfc = True
                self.updates = False
                scans = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == "sfc.exe"]
                if len(scans) != 1:
                    self.status = ("Não encontrei o SFC ativo. Não posso confirmar o resultado." if not scans
                                   else "Há vários processos SFC. Não iniciei o monitoramento.")
                    return self.status
                self.process = scans[0]
                self.status = f"Monitorando o SFC, PID {self.process.pid}. Vou avisar quando terminar."
                self.running = True
                try:
                    threading.Thread(target=self._watch_sfc, args=(self.process, notify), daemon=True).start()
                except RuntimeError:
                    self.running = False
                    self.status = "Não consegui iniciar o monitoramento do SFC."
                return self.status
            if action == "choices":
                return ("Uma janela do PowerShell pode ter vários processos. "
                        "Digite apenas o número do PID desejado. " + self.choices)
            if action == "status" or self.running:
                if self.running and isinstance(action, int) and action != self.process.pid:
                    return f"Não iniciei o PID {action}. " + self.status
                if self.running and not self.process.is_running():
                    return f"O PID {self.process.pid} parou. Estou verificando o código de saída."
                return self.status or "Nenhum monitoramento registrado."
            if action == "capability":
                return ("Posso acompanhar um processo externo do PowerShell e informar duração "
                        "e código de saída. Para iniciar, diga acompanhe o terminal.")
            options = candidates()
            if action != "start":
                options = [(p, n) for p, n in options if p.pid == action]
                if time.monotonic() < self.deadline:
                    options = [(p, n) for p, n in options if p == self.pending.get(action)]
            if not options:
                if isinstance(action, int):
                    return f"Não iniciei o PID {action}. Ele não está entre os processos disponíveis do PowerShell."
                return ("Não iniciei o acompanhamento. Não identifiquei um processo externo "
                        "do PowerShell. Não consigo confirmar se a tarefa terminou.")
            if len(options) > 1:
                self.pending = {p.pid: p for p, n in options}
                self.deadline = time.monotonic() + 300
                self.choices = ", ".join(f"{n} PID {p.pid}" for p, n in options[:8])
                return f"Encontrei vários processos do PowerShell. {self.choices}. Digite o número do PID."
            process, name = options[0]
            self.deadline = 0
            self.pending.clear()
            self.process = process
            self.sfc = False
            label = f"{name} (PID {process.pid})"
            self.running = True
            self.status = f"Monitorando {label}. Vou avisar quando esse processo terminar."
            try:
                threading.Thread(target=self._wait, args=(process, label, notify),
                                 daemon=True).start()
            except RuntimeError:
                self.running = False
                self.status = "Não consegui iniciar o monitoramento."
            return self.status

    def _watch_sfc(self, process, notify):
        start = time.monotonic()
        last, due = None, 0
        try:
            while process.is_running():
                value = sfc_progress(process.pid)
                if not process.is_running():
                    break
                with self.lock:
                    detail = (f"Verificação em {value}%." if value is not None else
                              "Não consegui ler a porcentagem no console.")
                    self.status = f"SFC ativo, PID {process.pid}. {detail}"
                    announce = self.updates and last != detail and time.monotonic() >= due
                if announce:
                    last, due = detail, time.monotonic() + 30
                    notify(detail)
                time.sleep(5)
            elapsed = int(time.monotonic() - start)
            message = (f"O processo SFC terminou após {elapsed} segundos de acompanhamento. "
                       "Confira no CMD o resultado de integridade.")
        except (psutil.Error, OSError):
            message = "Perdi acesso ao SFC. Não confirmei a conclusão."
        with self.lock:
            self.running = False
            self.status = message
        notify(message)

    def _wait(self, process, label, notify):
        start = time.monotonic()
        try:
            code = process.wait()
            elapsed = int(time.monotonic() - start)
            result = "código de saída indisponível" if code is None else f"código de saída {code}"
            message = (f"{label} terminou após {elapsed} segundos de acompanhamento, {result}. "
                       "A saída do terminal não foi capturada.")
        except (psutil.Error, OSError):
            message = f"Perdi acesso a {label}. Não confirmei a conclusão."
        with self.lock:
            self.status = message
            self.running = False
        notify(message)


watch = Watch()
