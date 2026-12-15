"""Target a single visible Windows Notepad editor without using the clipboard."""
import ctypes as ct
import re
import sys
from threading import Lock

_lock = Lock()


def _editor():
    import psutil
    import win32gui as gui
    import win32process

    windows = []
    gui.EnumWindows(lambda h, _: windows.append(h) if gui.IsWindowVisible(h)
                    and gui.GetClassName(h).lower() == "notepad" else None, None)
    if len(windows) != 1:
        return None
    window = windows[0]
    pid = win32process.GetWindowThreadProcessId(window)[1]
    if psutil.Process(pid).name().lower() != "notepad.exe":
        return None
    editors = []
    gui.EnumChildWindows(window, lambda h, _: editors.append(h)
                         if gui.IsWindowVisible(h) and gui.GetClassName(h).lower()
                         in ("edit", "richeditd2dpt", "richedit50w") else None, None)
    return editors[0] if len(editors) == 1 else None


def _send(hwnd, msg, w=0, l=0):
    result = ct.c_size_t()
    if not ct.windll.user32.SendMessageTimeoutW(
            ct.c_void_p(hwnd), msg, ct.c_size_t(w), ct.c_void_p(l),
            2, 2000, ct.byref(result)):
        raise OSError("Notepad timeout")
    return result.value


def _normalize(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read(hwnd):
    length = _send(hwnd, 14)  # WM_GETTEXTLENGTH
    if length > 1000000:
        raise ValueError("Document too large")
    buf = ct.create_unicode_buffer(length + 2)
    copied = _send(hwnd, 13, len(buf), ct.addressof(buf))  # WM_GETTEXT
    if copied > length or (length and not copied):
        raise ValueError("Unstable editor")
    return _normalize(buf.value)


def edit(text, append):
    if sys.platform != "win32":
        return "unverified: recurso disponível apenas no Windows."
    with _lock:
        try:
            hwnd = _editor()
            if not hwnd:
                return "ask: deixe uma única janela do Bloco de Notas com a aba desejada ativa."
            before = _read(hwnd)
            text = _normalize(text)
            if append and (not text.strip() or "\x00" in text):
                return "unverified: texto inválido."
            if append and not before.endswith(text):
                addition = ("\n" if before and not before.endswith("\n") else "") + text
                buf = ct.create_unicode_buffer(addition.replace("\n", "\r\n"))
                if _editor() != hwnd or _read(hwnd) != before:
                    return "unverified: o documento mudou antes da edição."
                _send(hwnd, 0xB1, 0x7fffffff, 0x7fffffff)  # EM_SETSEL at end
                _send(hwnd, 0xC2, 1, ct.addressof(buf))  # EM_REPLACESEL, undoable
                after = _read(hwnd)
                if after != before + addition or _editor() != hwnd:
                    return "unverified: não confirmei a edição completa. Confira antes de repetir."
                before = after
            count = len(re.findall(r"(?m)^[ \t]*\d+[.)\-:]", before))
            status = "Texto confirmado." if text in before else "Texto não encontrado."
            return f"done: Bloco de Notas com {count} itens numerados. " + (status if text else "")
        except Exception as exc:
            return f"unverified: não consegui verificar o Bloco de Notas ({type(exc).__name__})."

# A starter checklist, not a claim about the user's specific ERP systems.
_ERP = [
    ("Origem e destino, versões dos ERPs e escopo da migração", r"origem|escopo"),
    ("Python para extração e transformação", r"python"),
    ("SQL para consultas e validação", r"\bsql\b"),
    ("APIs, drivers e formatos de exportação disponíveis", r"api|driver|exporta"),
    ("Git para controle de versão", r"\bgit\b"),
    ("Ambiente isolado de homologação e dependências", r"homologa|docker|ambiente"),
    ("Permissões mínimas, proteção de dados pessoais e segredos", r"permiss|lgpd|segred"),
    ("Mapeamento de campos, tipos, chaves e dependências", r"mapeamento|chaves"),
    ("Limpeza, deduplicação e padronização de dados", r"limpeza|deduplica"),
    ("Carga por lotes, retomada e prevenção de duplicatas", r"lotes|retomada|idempot"),
    ("Logs, auditoria e tratamento de erros", r"logs|auditoria"),
    ("Testes automatizados e migração piloto", r"testes|piloto"),
    ("Reconciliação de quantidades, saldos e totais", r"reconcilia|saldos"),
    ("Backup e ensaio de restauração e reversão", r"backup|reversão"),
    ("Janela de migração, responsáveis e aprovação dos usuários", r"janela|aprovação"),
    ("Monitoramento pós-migração e documentação", r"monitoramento|documentação"),
]


def intent(command, recent=False):
    cmd = command.casefold()
    named = re.search(r"\b(?:bloco de notas|notepad)\b", cmd)
    listing = re.search(r"\b(?:lista|listagem|itens)\b", cmd)
    if not named and not (recent and listing):
        return None
    if (named and listing and "erp" in cmd and "migra" in cmd
            and re.search(r"\b(?:nova aba|nova pasta|novo arquivo|novo documento)\b", cmd)
            and re.search(r"\b(?:crie|abra|faça|faca|monte)\b", cmd)
            and not re.search(r"\b(?:não|nao|sem)\b", cmd)):
        return "create_erp"
    if re.search(r"\b(?:verifique|confira|valide|leia|veja|mostre|revis[eã]|quantos)\b", cmd):
        return "review"
    return None


def local_request(action, erp=False):
    if action == "create_erp":
        import subprocess
        from pathlib import Path
        path = Path.home() / "Migração ERP.txt"
        lines = [f"{i}. {item}" for i, (item, _) in enumerate(_ERP, 1)]
        data = "Migração ERP\n\n" + "\n".join(lines)
        try:
            with path.open("x", encoding="utf-8-sig") as f:
                f.write(data)
            if path.read_text(encoding="utf-8-sig") != data:
                return "Não confirmei o conteúdo do arquivo Migração ERP.txt."
        except FileExistsError:
            return "Migração ERP.txt já existe na sua pasta de usuário. Mantive o arquivo intacto."
        except OSError:
            return "Não consegui concluir a gravação de Migração ERP.txt."
        try:
            subprocess.Popen(["notepad.exe", str(path)])
        except OSError:
            return "Gravei e conferi Migração ERP.txt na sua pasta de usuário, mas não consegui abrir o editor."
        return f"Gravei e conferi {len(lines)} itens em Migração ERP.txt na sua pasta de usuário. Solicitei a abertura no Bloco de Notas."
    with _lock:
        try:
            h = _editor()
            if not h:
                return "Deixe uma única janela do Bloco de Notas aberta e selecione a aba da lista."
            doc = _read(h)
            if h != _editor():
                return "A aba mudou. Peça a verificação novamente."
        except Exception:
            return "Não consegui ler a aba ativa do Bloco de Notas. Não alterei o texto."
    lines = re.findall(r"(?m)^[ \t]*\d+[.)\-:][^\n]*", doc)
    if not lines:
        return "Não encontrei itens numerados na aba ativa do Bloco de Notas."
    answer = f"Encontrei {len(lines)} itens numerados. " + "\n".join(lines)
    if len(answer) > 3500:
        return answer[:3500] + "… Leitura parcial por limite de tamanho."
    if erp or ("erp" in doc.lower() and "migra" in doc.lower()):
        missing = [item for item, pattern in _ERP if not re.search(pattern, doc, re.I)]
        answer += ("\nPela busca por palavras-chave, vale conferir estes pontos. " + ". ".join(missing)
                   if missing else "\nEncontrei referências aos temas básicos da migração. Isso não garante que o plano esteja completo.")
    return answer
