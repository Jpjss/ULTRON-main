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


def _tab(desktop):
    import psutil
    tabs = []
    for window in desktop.windows(class_name="Chrome_WidgetWin_1"):
        try:
            if psutil.Process(window.process_id()).name().lower() != "chrome.exe":
                continue
        except psutil.Error:
            continue
        for tab in window.descendants(control_type="TabItem"):
            if re.match(r"^(?:\(\d+\)\s*)?whatsapp(?: web)?(?:$|\s*[-,–])", _label(tab)):
                tabs.append((window, tab))
    selected = _one(tabs, "a aba do WhatsApp Web")
    if not selected:
        raise NotReady("Não encontrei o WhatsApp Web nas abas abertas do Google Chrome.")
    window, tab = selected
    if window.is_minimized():
        window.restore()
    window.set_focus()
    tab.select()
    return window


def _document(window):
    for doc in window.descendants(control_type="Document"):
        if not doc.is_visible():
            continue
        url = urlsplit(doc.iface_value.CurrentValue)
        if url.scheme == "https" and url.netloc == "web.whatsapp.com":
            return doc
        return None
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


def _type_text(window, editor, message):
    from pywinauto.keyboard import KeyAction, send_keys
    import win32gui

    # Literal UTF-16 input keeps braces, accents and emoji out of the shortcut parser.
    for char in message:
        if win32gui.GetForegroundWindow() != window.handle or not editor.has_keyboard_focus():
            raise NotReady("O campo de texto perdeu o foco. Confira o WhatsApp.")
        if char == "\n":
            send_keys("+{ENTER}", turn_off_numlock=False)
        else:
            data = char.encode("utf-16-le")
            for offset in range(0, len(data), 2):
                unit = int.from_bytes(data[offset:offset + 2], "little")
                KeyAction(chr(unit)).run()


def _compose(window, doc, editor, receiver, message):
    editor.click_input()
    _wait(editor.has_keyboard_focus, "O campo de mensagem não recebeu o foco.", 2)
    if not _document(window) or not _header(doc, receiver, editor) or _value(editor):
        raise NotReady("A conversa ou o rascunho mudou. Confira o WhatsApp.")
    _type_text(window, editor, message)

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
    doc = _wait(lambda: _document(window), "Não confirmei o endereço web.whatsapp.com no Chrome.")
    if not receiver:
        return "WhatsApp Web em primeiro plano."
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
            from pywinauto.keyboard import send_keys
            if not query.isprintable():
                raise NotReady("Confira os caracteres do nome do contato.")
            search.click_input()
            _wait(search.has_keyboard_focus, "O campo de busca não recebeu o foco.", 2)
            if not _document(window) or not search.has_keyboard_focus():
                raise NotReady("A aba mudou durante a busca.")
            send_keys("^a", turn_off_numlock=False)
            _type_text(window, search, query)
            _wait(lambda: _value(search).casefold() == query.casefold(),
                  "O Chrome não confirmou o nome na busca.", 2)
        time.sleep(0.5)
        result, selected_name = _wait(lambda: _result(doc, receiver, search),
                                      "Não encontrei esse contato pelo nome exato.")
        if not _document(window):
            raise NotReady("A aba mudou durante a pesquisa.")
        result.click_input()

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
        return "Conversa aberta."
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
    button.invoke()
    _wait(lambda: not _value(editor) and _receipts(doc, message) - before,
          "Não encontrei o recibo da nova mensagem.", 8)
    return outcome.done("send_message", verified=True, delivery="not_verified", platform="WhatsApp", to=receiver)


def operate(receiver="", message="", *, submit=False):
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
