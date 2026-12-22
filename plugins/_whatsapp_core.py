"""Operate the existing Chrome tab via Windows accessibility, without a second login."""
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from urllib.parse import urlsplit

import regex

from core import outcome

_lock = threading.Lock()
_last_attempt = {}


class NotReady(Exception):
    pass


def _wait(read, error, timeout=6):
    deadline = time.monotonic() + timeout
    while True:
        result = read()
        if result:
            return result
        if time.monotonic() >= deadline:
            raise NotReady(error)
        time.sleep(0.2)


def _one(items, description):
    if len(items) > 1:
        raise NotReady(f"Encontrei mais de um resultado para {description}. Escolha um nome único.")
    return items[0] if items else None


def _label(control):
    return (control.element_info.element.CurrentName or "").strip().casefold()


def _description(control):
    return (control.element_info.element.CurrentHelpText or "").strip()


def _compact(name):
    return regex.sub(r"[\s\p{Cf}\uFE0F]", "", name).casefold()


_EMOJI = regex.compile(r"[\p{Extended_Pictographic}\p{Regional_Indicator}\p{Emoji_Modifier}\u20e3]")


def _plain_name(name):
    # Drop whole emoji clusters, including joined families, flags and skin tones.
    clusters = regex.findall(r"\X", unicodedata.normalize("NFC", name))
    text = "".join(c for c in clusters if not _EMOJI.search(c))
    return " ".join(text.split())


def _matches(value, receiver):
    if re.fullmatch(r"[+() 0-9-]+", receiver):
        digits = re.sub(r"\D", "", receiver)
        return bool(digits) and re.fullmatch(r"[+() 0-9-]+", value) is not None and re.sub(r"\D", "", value) == digits
    if _EMOJI.search(receiver):
        return _compact(value) == _compact(receiver)
    name = _plain_name(receiver).casefold()
    return bool(name) and _plain_name(value).casefold() == name


@contextmanager
def _windows():
    import pythoncom
    pythoncom.CoInitialize()
    try:
        from pywinauto import Desktop
        yield Desktop(backend="uia")
    finally:
        pythoncom.CoUninitialize()


def _tab_title(title):
    title = regex.sub(r"\p{Cf}", "", title).casefold().strip()
    return bool(re.search(r"(?:^|[-–—|]\s*)(?:[\[(]\s*[\d.,+]+\s*[\])]\s*)?"
                          r"whatsapp(?:\s+web)?(?=$|[\s,(\[–—|-])", title))


def _profile_names():
    import json
    import os
    from pathlib import Path
    from memory.config_manager import get_plugin_setting
    key = get_plugin_setting("whatsapp_web", "chrome_profile")
    if not key:
        return None
    try:
        state = Path(os.environ["LOCALAPPDATA"]) / "Google/Chrome/User Data/Local State"
        profiles = json.loads(state.read_text(encoding="utf-8"))["profile"]["info_cache"]
        def names(entry):
            return {entry[k].strip().casefold() for k in
                    ("name", "gaia_name", "gaia_given_name", "user_name")
                    if entry.get(k) and entry[k].strip()}
        unique = names(profiles[key])
        for other, entry in profiles.items():
            if other != key:
                unique -= names(entry)
        if unique:
            return unique
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    raise NotReady("Não consegui identificar o perfil configurado do Chrome. Não usei outra conta.")


def _profile_matches(window, names):
    # Only Chrome's toolbar outside the page can identify a browser profile.
    for bar in window.descendants(control_type="ToolBar"):
        try:
            parent = bar.parent()
            for _ in range(32):
                if parent is None or parent == window or parent.element_info.control_type == "Document":
                    break
                parent = parent.parent()
            if parent != window:
                continue
            for button in bar.descendants(control_type="Button"):
                label = _label(button)
                label = re.sub(r"^(?:perfil|profile|conta do google)\s*[:,-]\s*", "", label)
                if label in names or any(label.startswith(name + " (") for name in names):
                    return True
        except Exception:
            continue
    return False


def _window_title(window):
    try:
        import win32gui
        title = win32gui.GetWindowText(window.handle)
        if title:
            return title
    except Exception:
        pass
    return _label(window)


_MINIMIZED = ("O WhatsApp está aberto em uma janela minimizada do Chrome. "
              "Não consegui acessar a conversa. Mantive a janela minimizada. "
              "Deixe a aba selecionada atrás do ULTRON.")


def _tab(desktop):
    import psutil
    names = _profile_names()
    tabs = []
    chrome = []
    minimized = False
    for window in desktop.windows(class_name="Chrome_WidgetWin_1"):
        try:
            if psutil.Process(window.process_id()).name().lower() != "chrome.exe":
                continue
            if window.is_minimized() and _tab_title(_window_title(window)):
                minimized = True
            if names and not _profile_matches(window, names):
                continue
            chrome.append(window)
            controls = window.descendants(control_type="TabItem")
        except Exception:
            continue
        for tab in controls:
            try:
                if _tab_title(_label(tab)):
                    tabs.append((window, tab))
            except Exception:
                continue  # Chrome may discard a background tab during enumeration.
    if not chrome:
        if minimized:
            raise NotReady(_MINIMIZED)
        if names:
            raise NotReady("Não confirmei o perfil escolhido do Chrome. Deixe a janela pessoal visível, fora da tela cheia, com o WhatsApp Web aberto. Não usei outro perfil.")
        raise NotReady("Não consegui acessar nenhuma janela do Google Chrome nesta sessão do Windows.")
    if not tabs:
        # A pinned tab, a Chrome app window or a collapsed tab strip may
        # expose only the active document. Never trust the title for sending.
        for window in chrome:
            try:
                if _tab_title(_window_title(window)) or _document(window) is not None:
                    tabs.append((window, None))
            except Exception:
                continue
    if len(tabs) > 1:
        raise NotReady("Encontrei várias abas do WhatsApp. Deixe aberta apenas a que deseja usar.")
    if not tabs:
        if minimized:
            raise NotReady(_MINIMIZED)
        raise NotReady("O Chrome está aberto, mas não localizei a aba do WhatsApp Web. Deixe a aba visível e tente novamente.")
    window, _ = tabs[0]
    # Never restore the browser, change tabs or take keyboard focus.
    if names and not _profile_matches(window, names):
        raise NotReady("Não consegui reconfirmar o perfil do Chrome.")
    return window


def _document(window):
    for doc in window.descendants(control_type="Document"):
        try:
            if not doc.is_visible():
                continue
            url = urlsplit(doc.iface_value.CurrentValue)
            if url.scheme != "https" or url.netloc.lower() != "web.whatsapp.com":
                continue
            # Reject an embedded frame inside another site.
            parent = doc.parent()
            for _ in range(48):
                if parent is None or parent == window:
                    break
                if parent.element_info.control_type == "Document":
                    break
                parent = parent.parent()
            if parent == window:
                return doc
        except Exception:
            continue
    return None


def _recipient(edit):
    match = re.match(r"^(?:digite uma mensagem para|type a message to)\s+(.+)$", _label(edit))
    return match.group(1) if match else ""


def _field(doc, *, search=False):
    bounds = doc.rectangle()
    named, unnamed = [], []
    for edit in doc.descendants(control_type="Edit"):
        if not edit.is_visible():
            continue
        label = _label(edit)
        description = _description(edit).casefold()
        rect = edit.rectangle()
        if search:
            if rect.top >= bounds.top + 200 or rect.left > (bounds.left + bounds.right) / 2:
                continue
            if re.search("pesquisar|procurar|buscar|search", label or description):
                named.append(edit)
            elif not label and not description:
                unnamed.append(edit)
        elif (_recipient(edit) or re.fullmatch("digite uma mensagem|type a message|mensagem|message",
                                               description or label)):
            named.append(edit)
    return _one(named or unnamed, "a busca" if search else "o campo de mensagem")


def _normalized(text):
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\xa0", " ")).strip()


def _value(edit):
    value = edit.iface_value.CurrentValue
    if not value:
        try:
            value = edit.iface_text.DocumentRange.GetText(-1)
        except Exception:
            if value is None:
                raise NotReady("Não consegui ler o campo de texto.")
    return _normalized(value or "")


def _background_text(editor, text):
    try:
        editor.iface_value.SetValue(text)
    except Exception as exc:
        raise NotReady("O Chrome não permitiu preencher o campo em segundo plano.") from exc


def _compose(window, doc, editor, receiver, message):
    if not _document(window) or not _header(doc, receiver, editor) or _value(editor):
        raise NotReady("A conversa ou o rascunho mudou. Confira o WhatsApp.")
    _background_text(editor, message)

    def verified():
        current = _field(doc)
        if current and _header(doc, receiver, current) and _value(current) == message:
            return current
        return None

    return _wait(verified, "O texto do rascunho não foi confirmado. Confira a conversa.", 4)


_CHAT_TIME = re.compile(
    r"\s+(?:\d{1,2}:\d{2}(?: [ap]m)?|ontem|hoje|yesterday|today|"
    r"\d{1,2}/\d{1,2}/\d{2,4}|(?:segunda|terça|quarta|quinta|sexta)(?:-feira)?|sábado|domingo)$",
    re.I,
)


def _result(doc, receiver, search):
    area = search.rectangle()
    matches = []
    for kind in ("DataItem", "Group", "Text"):
        for item in doc.descendants(control_type=kind):
            rect = item.rectangle()
            if not (area.left - 80 <= rect.left <= area.right and rect.top >= area.bottom):
                continue
            if not item.is_visible():
                continue
            # Chrome exposes the contact title as HelpText when emojis are images.
            title = _label(item)
            if kind == "DataItem":
                # Only the contact title has a trailing timestamp. A full row
                # can also contain the latest message or a group description.
                title = _CHAT_TIME.sub("", title)
            elif kind == "Group":
                title = _description(item) or title
            if not _matches(title, receiver):
                continue
            if any(abs(other.rectangle().top - rect.top) < 10 for other, _ in matches):
                continue
            matches.append((item, title))
        if matches and kind == "DataItem":
            break
    return _one(matches, receiver)


def _header(doc, receiver, editor):
    recipient = _recipient(editor)
    if recipient:
        return _matches(recipient, receiver)
    area = editor.rectangle()
    for kind in ("Text", "Button"):
        for item in doc.descendants(control_type=kind):
            rect = item.rectangle()
            title = re.sub(r"^(?:informações de contato|contact info)\s+", "", _label(item))
            if (item.is_visible() and rect.left >= area.left - 100
                    and rect.top < doc.rectangle().top + 90 and _matches(title, receiver)):
                return True
    return False


def _receipts(doc, message):
    found = set()
    for row in doc.descendants(control_type="DataItem") + doc.descendants(control_type="ListItem"):
        children = row.descendants()
        if not any(t.window_text().strip() == message or _description(t) == message for t in children):
            continue
        if any(_label(t) in {"enviada", "enviado", "entregue", "lida", "sent", "delivered", "read"}
               for t in children):
            found.add(tuple(row.element_info.element.GetRuntimeId()))
    return found


def _operate(window, receiver, message, submit):
    doc = _wait(lambda: _document(window), _MINIMIZED if window.is_minimized() else
                "O Chrome não expôs o WhatsApp em segundo plano. Deixe o WhatsApp como aba selecionada em uma janela pessoal atrás do ULTRON.", 4)
    if not receiver:
        return "WhatsApp Web localizado em segundo plano."
    editor = _field(doc)
    selected_name = _recipient(editor) if editor else ""
    if selected_name and _matches(selected_name, receiver):
        # Still reject ambiguous visible matches before using the open conversation.
        search = _field(doc, search=True)
        if search:
            visible = _result(doc, receiver, search)
            if visible and _compact(visible[1]) != _compact(selected_name):
                raise NotReady("Há outro contato com esse nome. Informe o nome com os emojis.")
    else:
        search = _wait(lambda: _field(doc, search=True), "Não encontrei a busca na lista de conversas.")
        query = _plain_name(receiver) or receiver
        if _value(search).casefold() != query.casefold():
            if not query.isprintable():
                raise NotReady("Confira os caracteres do nome do contato.")
            if not _document(window):
                raise NotReady("A aba mudou durante a busca.")
            _background_text(search, query)
            _wait(lambda: _value(search).casefold() == query.casefold(),
                  "O Chrome não confirmou o nome na busca.", 2)
        time.sleep(0.5)
        result, selected_name = _wait(lambda: _result(doc, receiver, search),
                                      "Não encontrei esse contato pelo nome exato.")
        if not _document(window):
            raise NotReady("A aba mudou durante a pesquisa.")
        try:
            result.iface_invoke.Invoke()
        except Exception as exc:
            raise NotReady("O Chrome não permitiu selecionar o contato em segundo plano.") from exc

        def confirmed_editor():
            current_doc = _document(window)
            current = _field(current_doc) if current_doc else None
            if current and _header(current_doc, selected_name, current):
                return current
            return None

        editor = _wait(confirmed_editor, "Não confirmei o campo de mensagem do contato selecionado.")
    if not _document(window) or not _header(doc, selected_name, editor):
        raise NotReady("Não confirmei o destinatário da conversa aberta.")
    if not message:
        return "Conversa identificada em segundo plano."
    if not message or any(ord(c) < 32 and c != "\n" for c in message):
        raise NotReady("Confira os caracteres de controle na mensagem.")
    draft = _value(editor)
    if draft and draft != message:
        raise NotReady("Há outro rascunho na conversa. Mantive o texto existente.")
    if not draft:
        editor = _compose(window, doc, editor, selected_name, message)
    if not submit:
        return "Rascunho preparado na conversa. Ainda não foi enviado."
    def send_button():
        return _one([b for b in doc.descendants(control_type="Button")
                     if b.is_visible() and _label(b) in ("enviar", "send")
                     and abs(b.rectangle().bottom - editor.rectangle().bottom) < 65], "Enviar")
    button = _wait(send_button, "Não encontrei o botão Enviar. Confira o rascunho.")
    before = _receipts(doc, message)
    if not _document(window) or not _header(doc, selected_name, editor) or _value(editor) != message:
        raise NotReady("A conversa ou o texto mudou antes do envio.")
    _last_attempt[((_plain_name(receiver) or receiver).casefold(), message)] = time.monotonic()
    button.iface_invoke.Invoke()
    _wait(lambda: not _value(editor) and _receipts(doc, message) - before,
          "Não encontrei o recibo da nova mensagem.", 8)
    return outcome.done("send_message", verified=True, delivery="not_verified", platform="WhatsApp", to=receiver)


def _destination(receiver):
    from memory.config_manager import get_plugin_setting
    explicit = re.match(r"^grupo\s*:\s*(.+)$", receiver, re.I)
    if explicit:
        return "grupo: " + explicit[1].strip()
    groups = get_plugin_setting("whatsapp_web", "groups", [])
    if any(_matches(receiver, name) for name in groups):
        return "grupo: " + receiver
    return receiver


def preview(player, receiver, message, status):
    show = getattr(player, "show_content", None)
    if callable(show):
        target = _destination(receiver)
        label = "Grupo: " + target[7:] if target.startswith("grupo: ") else "Contato: " + target
        show("WhatsApp", f"{label}\n{status}\n\n{message}")


def _extension(receiver, message, submit, key, facts):
    from plugins import _whatsapp_bridge as bridge
    if not bridge.KEY.exists():
        return None
    status = bridge.request(receiver, message, submit)
    if isinstance(status, str) and re.fullmatch(r"(sent|unknown|compose|button|text|changed)_(restored|recovery)", status):
        status, draft = status.split("_")
        facts = dict(facts, draft=draft)
    if status == "ready" and receiver.startswith("grupo: ") and not submit:
        return "O WhatsApp respondeu, mas não confirmou que a conversa é um grupo."
    if status == "ready" and not submit:
        return "WhatsApp Web conectado em segundo plano." if not receiver else "Conversa identificada em segundo plano."
    if status == "group_ready" and not submit:
        return f"Grupo {receiver[7:]} confirmado em segundo plano. Nenhuma mensagem enviada."
    if status == "drafted" and not submit:
        return "Rascunho preparado."
    if submit and status in ("sent", "unknown"):
        _last_attempt[key] = time.monotonic()
        if status == "sent":
            return outcome.done("send_message", verified=True, delivery="not_verified", **facts)
        return outcome.unverified("send_message", "Envio sem confirmação. Confira antes de repetir.", **facts)
    reasons = {
        None: "Extensão pessoal desconectada. Confira se está instalada e aguarde até 30 segundos.",
        "missing": "Não há aba do WhatsApp Web no perfil com a extensão.",
        "multiple": "Há mais de uma aba ou extensão conectada. Mantenha apenas a pessoal.",
        "reload": "Recarregue a aba pessoal do WhatsApp Web para ativar a extensão.",
        "busy": "A operação está ocupada ou expirou.",
        "login": "A conversa ainda não carregou. Confira a conexão do WhatsApp Web.",
        "search": "Não consegui usar a busca. Confira se há outra pesquisa em andamento.",
        "search_missing": "Não identifiquei o campo de pesquisa de conversas do WhatsApp Web.",
        "search_busy": "Preservei outra pesquisa em andamento. Limpe a busca no WhatsApp Web.",
        "search_input": "O WhatsApp Web não confirmou o nome digitado na busca.",
        "contact": "Não confirmei o contato e a conversa pelo nome.",
        "ambiguous": "Encontrei mais de uma conversa com esse nome.",
        "not_found": "Não encontrei uma conversa com esse nome exato na lista de resultados.",
        "header": "O título da conversa aberta não corresponde ao nome selecionado.",
        "unchanged": "O título não mudou após selecionar a conversa. O WhatsApp pode ter mantido a conversa anterior.",
        "selected_mismatch": "O WhatsApp marcou a conversa na lista, mas o cabeçalho continua com outro título.",
        "chat_closed": "Encontrei o nome na lista, mas o WhatsApp não abriu a conversa.",
        "title_missing": "A conversa abriu, mas não consegui ler o título no cabeçalho.",
        "group_unverified": "Encontrei a conversa, mas não confirmei que é um grupo.",
        "draft": "Preservei o rascunho existente na conversa.",
        "backup": "Preservei o rascunho. Confira a cópia pendente no ícone da extensão do ULTRON.",
        "compose": "Não confirmei o texto ou o botão de envio em segundo plano.",
        "editor": "Não encontrei o campo de mensagem na conversa.",
        "text": "O texto no campo de mensagem não corresponde ao solicitado.",
        "button": "Confirmei o texto, mas não identifiquei um único botão Enviar habilitado.",
        "changed": "A conversa ou o campo mudou, ou o tempo de envio esgotou.",
    }
    reason = reasons.get(status, "Não consegui verificar a operação na extensão.")
    return outcome.failed("send_message", reason, **facts) if submit else reason


def operate(receiver="", message="", *, submit=False):
    receiver = _destination(receiver)
    message = _normalized(message)
    facts = {"platform": "WhatsApp", "to": receiver}
    if not _lock.acquire(blocking=False):
        return outcome.failed("send_message", "Outra operação do WhatsApp está em andamento.", **facts)
    try:
        key = ((_plain_name(receiver) or receiver).casefold(), message)
        for old, timestamp in list(_last_attempt.items()):
            if time.monotonic() - timestamp > 120:
                del _last_attempt[old]
        if submit and key in _last_attempt:
            return outcome.unverified("send_message", "Confira a tentativa anterior. Não repeti o envio.", **facts)
        try:
            result = _extension(receiver, message, submit, key, facts)
            if result is not None:
                return result
            if receiver.startswith("grupo: "):
                raise NotReady("Ative a extensão pessoal para verificar grupos.")
            with _windows() as desktop:
                return _operate(_tab(desktop), receiver, message, submit)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, NotReady) else f"Falha ao acessar o Chrome ({type(exc).__name__})."
            if not submit:
                return reason
            status = outcome.unverified if key in _last_attempt else outcome.failed
            return status("send_message", reason, **facts)
    finally:
        _lock.release()


def send(receiver, message, log=print):
    return operate(receiver, message, submit=True)
