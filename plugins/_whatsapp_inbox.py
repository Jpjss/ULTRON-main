"""One sidebar scan per interval. Only approved names enter the bridge."""
import re
import secrets
import threading
import time
from collections import deque

from core import confirm
from plugins import _whatsapp_bridge as bridge

FAILURES = {
    "target_missing":"Contato ausente ou ambíguo na lista.",
    "changed":"A prévia ou a autorização mudou.",
    "header":"Não confirmei o título da conversa individual.",
    "missing_author":"Não validei o autor da última mensagem.",
    "missing_text":"Não consegui ler o último texto.",
    "mismatch":"A última mensagem difere da prévia aprovada.",
    "no_history":"O histórico não carregou.",
    "editor":"O campo de mensagem não carregou.",
    "quoted":"Há uma citação aberta no WhatsApp.",
    "draft":"Preservei o rascunho no WhatsApp.",
    "focused":"O WhatsApp recebeu foco. Confira o rascunho.",
    "remounted":"A conversa mudou durante a digitação. Confira o rascunho.",
    "expired":"A autorização expirou antes do clique.",
    "text":"Não confirmei o texto digitado. Confira o rascunho.",
    "button":"Não validei o botão Enviar. Confira o rascunho.",
    "compose":"Falha ao preparar a resposta. Confira o rascunho.",
    "occupied":"Confira a última mensagem, o foco do Chrome e os rascunhos.",
}

def parse(line):
    match = re.fullmatch(
        r"(?:ultron[, ]+)?(?:acompanhe|monitore|monitorar) (?:as conversas com |a conversa com |os contatos |o whatsapp com )(.+?)"
        r"(?: no whatsapp)?(?: em segundo plano)?(?: em modo (supervisionado|observador))?", line, re.I)
    if not match or not re.search(r"\bwhatsapp\b|as conversas|em segundo plano", line, re.I):
        return
    if not re.search(r"as conversas|em segundo plano|os contatos", line, re.I):
        return
    names = [n.strip() for n in re.split(r",|\s+e\s+", match[1], flags=re.I)]
    return names, (match[2] or "supervisionado").lower()


class Inbox:
    def __init__(self, owner, ui, names, mode):
        self.owner, self.ui, self.mode = owner, ui, mode
        self.key = secrets.token_hex(16)
        self.end = time.monotonic() + 1800
        self.stop = threading.Event()
        self.gate = threading.Lock()
        self.chats = {name:dict(history=deque(maxlen=6), ticket=None, suggestion="", state="Verificando")
                      for name in names}

    def request(self, action, **values):
        if action != "stop" and (self.stop.is_set() or time.monotonic() >= self.end):
            return "expired"
        return bridge.request("", "", False, watch=dict(key=self.key, action="inbox_"+action, **values))

    def report(self):
        lines = [f"Lista • {self.mode} • apenas prévias não lidas"]
        for name, chat in self.chats.items():
            lines.append(f"\n{name} • {chat['state']}")
            lines.extend(next(iter(item.values())) for item in list(chat["history"])[-2:])
            if chat["suggestion"]:
                lines.append("Sugestão: " + chat["suggestion"])
            if chat.get("notice"):
                lines.append(chat["notice"])
        return "\n".join(lines)

    def display(self):
        self.ui.show_content("WhatsApp", self.report())

    def loop(self):
        try:
            action = "start"
            while not self.stop.is_set():
                with self.gate:
                    with self.owner.lock:
                        names = list(self.chats)
                    data = self.request(action, names=names)
                    if not isinstance(data, dict) or not data.get("contacts"):
                        reason = ("30 minutos concluídos." if data == "expired" else
                                  "Lista indisponível. Confira a extensão 1.3.0 e uma única aba do WhatsApp Web.")
                        return self.owner.stop(reason, self)
                    with self.owner.lock:
                        if self.owner.session is not self:
                            return
                        self.update(data["contacts"], action == "start")
                        if action == "start":
                            self.ui.whatsapp_active(True)
                            if len(self.chats)>1:
                                visible = sum(e["state"] in ("ready","new") for e in data["contacts"])
                                self.ui.write_log(f"SYS: WhatsApp • {visible} de {len(self.chats)} contatos disponíveis na lista. Confira o painel.")
                action = "poll"
                if self.stop.wait(4):
                    break
        except Exception:
            self.owner.stop("Falha na leitura da lista do WhatsApp.", self)

    def update(self, events, redraw=False):
        states = {"ready":"Na lista", "absent":"Fora da lista visível", "ambiguous":"Nome ambíguo",
                  "hidden":"Prévia indisponível", "new":"Nova prévia", "activity":"Prévia alterada"}
        for event in events:
            name = event["name"]
            chat = self.chats.get(name)
            if not chat:
                continue
            ticket = event.get("ticket") if self.mode=="supervisionado" else None
            state = states[event["state"]]
            if ticket and (ticket == chat["ticket"] or ticket == chat.get("used")):
                continue
            if state != chat["state"] or ticket != chat["ticket"]:
                redraw = True
            if event["state"] == "hidden" and chat["state"] not in ("Verificando",state):
                self.owner.notify(self, name, activity=True)
                self.ui.write_log("SYS: WhatsApp • Atividade na conversa. Prévia indisponível.")
            if len(self.chats)==1 and state != chat["state"]:
                if event["state"] in ("absent","ambiguous","hidden"):
                    self.ui.write_log("SYS: WhatsApp • " + state + ". Aguardando uma prévia identificável na lista.")
                elif event["state"]=="ready" and chat["state"] in ("Verificando","Fora da lista visível","Nome ambíguo","Prévia indisponível"):
                    self.ui.write_log("SYS: WhatsApp • Contato na lista. Acompanhando novas prévias não lidas.")
            chat.update(ticket=ticket, suggestion="", state=state)
            if event["state"] == "activity":
                chat["notice"] = "A prévia mudou sem marca de não lida. Confira o WhatsApp."
                self.ui.write_log("SYS: WhatsApp • Atividade na conversa. Confira o painel.")
                self.owner.notify(self, name, activity=True)
            if event["state"] == "new":
                chat.pop("notice",None)
                redraw = True
                chat["history"].append({"contato":event["body"]})
                self.ui.write_log("SYS: WhatsApp • Nova prévia no painel.")
                self.owner.notify(self, name)
                if ticket:
                    threading.Thread(target=self.suggest, args=(name,ticket,list(chat["history"])),daemon=True).start()
        if redraw:
            self.display()

    def suggest(self, name, ticket, context):
        from plugins._whatsapp_watch import draft, DraftError
        note = "Responda manualmente"
        try:
            answer = draft(context)
        except Exception as exc:
            note = str(exc) if isinstance(exc,DraftError) else "Falha interna ao gerar a sugestão."
            answer = ""
        with self.owner.lock:
            chat = self.chats.get(name)
            if self.owner.session is self and chat and chat["ticket"] == ticket:
                chat.update(suggestion=answer, state="Revisar" if answer else note)
                self.display()

    def review(self, name, ticket, value):
        with self.owner.lock:
            chat = self.chats.get(name)
            if (self.owner.session is not self or not chat or not ticket or chat["ticket"] != ticket
                    or not value.strip() or len(value)>400 or confirm.pending_title()):
                self.ui.write_log("SYS: Confira a prévia, o texto e as confirmações pendentes.")
                return
            reply = "ULTRON: " + value.strip()
            detail = f"{name}\n{reply}\nPode abrir a conversa em segundo plano e marcar como lida."
            confirm.request("wa_reply", "Enviar resposta no WhatsApp?", detail,
                            lambda:self.send(name,ticket,reply))

    def send(self, name, ticket, reply):
        with self.gate:
            with self.owner.lock:
                chat = self.chats.get(name)
                if self.owner.session is not self or not chat or not ticket or chat["ticket"] != ticket:
                    return "Prévia alterada. Não enviei."
                chat.update(ticket=None,suggestion="",used=ticket)
            result = self.request("reply",name=name,ticket=ticket,reply=reply)
            notice = ("Envio confirmado." if result=="sent" else
                      "Não enviei. " + FAILURES[result] if result in FAILURES else
                      "Envio incerto. Confira antes de repetir.")
            with self.owner.lock:
                chat["notice"] = notice
                if result=="occupied":
                    chat.update(ticket=ticket,used=None,state="Confira o WhatsApp",suggestion=reply.removeprefix("ULTRON: "))
                if result=="sent":
                    chat["history"].append({"ultron":reply})
                    chat["state"]="Envio confirmado"
                if self.owner.session is self:
                    self.display()
            return notice
