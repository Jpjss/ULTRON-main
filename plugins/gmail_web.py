import re
import threading
import unicodedata
from datetime import date, datetime, time, timedelta
from email.utils import parseaddr
from pathlib import Path
from urllib.parse import quote, urlencode

from plugins._servicos import abrir

PLUGIN = {
    "name": "gmail_web",
    "description": "Consulte e-mails recebidos por dia e informe o total e os não lidos por voz. Só abra o Gmail quando solicitado explicitamente.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "acao": {"type": "STRING", "description": "consultar (padrão), conectar, abrir ou preparar"},
            "data": {"type": "STRING", "description": "Dia local AAAA-MM-DD. Padrão hoje."},
            "detalhes": {"type": "BOOLEAN", "description": "Ler remetentes e assuntos se solicitado"},
            "nao_lidos": {"type": "BOOLEAN", "description": "Restringir aos não lidos"},
            "busca": {"type": "STRING", "description": "Pesquisa do Gmail"},
            "para": {"type": "STRING", "description": "Endereço de e-mail"},
            "assunto": {"type": "STRING", "description": "Assunto"},
            "texto": {"type": "STRING", "description": "Corpo do e-mail"},
        },
    },
}


CONFIG = Path(__file__).resolve().parents[1] / "config"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
MESSAGES = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
_lock = threading.Lock()


def local_request(text):
    phrase = "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                     if not unicodedata.combining(c))
    phrase = re.sub(r"^ultron[, ]+", "", phrase.strip(" .?!"))
    phrase = re.sub(r",? por favor$", "", phrase).replace("e-mail", "email")
    if re.fullmatch(r"(?:conecte|conectar|vincule|vincular) (?:o |meu )?gmail", phrase):
        return {"acao": "conectar"}
    if re.fullmatch(r"(?:abra|abrir|abre) (?:o )?(?:meu )?gmail", phrase):
        return {"acao": "abrir"}
    if not re.fullmatch(
        r"(?:(?:me diga|me fale|verifique|confira|veja)(?: se)? )?"
        r"(?:(?:quais|quantos)(?: sao os)? )?"
        r"(?:(?:eu )?(?:temos|tenho|tem|ha|chegou|chegaram|recebi|recebemos) )?"
        r"(?:(?:algum|alguns|novos?|meus|os|meus novos) )?emails?"
        r"(?: (?:novos?|nao lidos?|recebidos?|pendentes|chegaram|recebi|recebemos|eu recebi|"
        r"no gmail|de hoje|do dia|no dia|hoje|ontem|de ontem))*", phrase
    ):
        return None
    day = date.today() - timedelta(days=int("ontem" in phrase))
    return {"acao": "consultar", "data": day.isoformat(),
            "detalhes": "quais" in phrase, "nao_lidos": "nao lido" in phrase or "pendente" in phrase}


def _save(creds):
    temp = CONFIG / "token_gmail.json.tmp"
    temp.write_text(creds.to_json(), encoding="utf-8")
    temp.replace(CONFIG / "token_gmail.json")


def _connect():
    from google_auth_oauthlib.flow import InstalledAppFlow

    client = CONFIG / "credentials.json"
    if not client.is_file():
        return "Falta o arquivo de credenciais do Google em config/credentials.json."
    flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
    creds = flow.run_local_server(port=0, timeout_seconds=150, prompt="consent",
                                  authorization_prompt_message=None)
    _save(creds)
    return "Gmail conectado para leitura."


def _ids(session, query, unread):
    labels = ["INBOX", "UNREAD"] if unread else ["INBOX"]
    params = {"q": query, "labelIds": labels, "maxResults": 500,
              "fields": "messages(id),nextPageToken"}
    while True:
        response = session.get(MESSAGES, params=params, timeout=15)
        response.raise_for_status()
        page = response.json()
        for item in page.get("messages", []):
            yield item["id"]
        if not page.get("nextPageToken"):
            break
        params["pageToken"] = page["nextPageToken"]


def _subject(session, message_id):
    response = session.get(f"{MESSAGES}/{message_id}", timeout=15, params={
        "format": "metadata", "metadataHeaders": ["From", "Subject"], "fields": "payload(headers)"})
    response.raise_for_status()
    headers = {h["name"].lower(): h["value"] for h in response.json()["payload"]["headers"]}
    name, address = parseaddr(headers.get("from", ""))
    sender = name or address or "Remetente desconhecido"
    return f"{sender[:80]}, {headers.get('subject') or 'sem assunto'}."[:240]


def _report(session, day, params):
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    # Gmail's textual dates use Pacific time. Epoch boundaries follow this PC.
    query = f"after:{int(start.timestamp()) - 1} before:{int(end.timestamp())}"
    if params.get("busca"):
        query += " " + params["busca"]
    unread_only = params.get("nao_lidos") is True
    ids = list(dict.fromkeys(_ids(session, query, unread_only)))
    when = "hoje" if day == date.today() else f"em {day:%d/%m/%Y}"
    qualifier = " não lido" if unread_only else ""
    if not ids:
        return f"Nenhum e-mail{qualifier} na caixa de entrada para essa consulta {when}."
    count = len(ids)
    noun = "um e-mail" + qualifier if count == 1 else f"{count} e-mails" + (" não lidos" if unread_only else "")
    lines = [f"Você recebeu {noun} {when} na caixa de entrada."]
    if not unread_only:
        unread = len(set(ids).intersection(_ids(session, query, True)))
        lines.append(f"Não lidos: {unread}.")
    if params.get("detalhes") is True:
        if count > 5:
            lines.append("Vou ler cinco remetentes e assuntos.")
        lines.extend(_subject(session, key) for key in ids[:5])
    return " ".join(lines)


def _consult(params):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials

    token = CONFIG / "token_gmail.json"
    if not token.exists():
        return "Para autorizar a leitura dos e-mails, diga Conectar Gmail."
    try:
        day = date.fromisoformat(params["data"]) if params.get("data") else date.today()
    except (ValueError, TypeError):
        return "Informe uma data válida para consultar o Gmail."
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    previous = creds.token
    with AuthorizedSession(creds) as session:
        result = _report(session, day, params)
    if creds.token != previous:
        _save(creds)
    return result


def run(parameters, player=None, session_memory=None):
    composing = any(parameters.get(k) for k in ("para", "assunto", "texto"))
    action = parameters.get("acao") or ("preparar" if composing else "consultar")
    if action in ("abrir", "preparar"):
        return _open(parameters)
    if action not in ("consultar", "conectar"):
        return "Escolha consultar, conectar, abrir ou preparar."
    if not _lock.acquire(blocking=False):
        return "Já existe uma consulta ou conexão do Gmail em andamento."
    try:
        return _connect() if action == "conectar" else _consult(parameters)
    except Exception as exc:
        print(f"[Gmail] {type(exc).__name__}")
        code = getattr(getattr(exc, "response", None), "status_code", None)
        if code == 403:
            return "O Google recusou a consulta. Confira se a Gmail API está ativada e autorizada."
        if code == 401 or type(exc).__name__ == "RefreshError":
            return "A autorização expirou. Diga Conectar Gmail para renovar."
        return "Não consegui acessar o Gmail. Confira a conexão e a autorização."
    finally:
        _lock.release()


def _open(parameters):
    url = "https://mail.google.com/mail/u/0/"
    if parameters.get("busca"):
        url += "#search/" + quote(parameters["busca"], safe="")
    elif any(parameters.get(k) for k in ("para", "assunto", "texto")):
        url += "?" + urlencode({"view": "cm", "fs": "1", "to": parameters.get("para", ""),
                               "su": parameters.get("assunto", ""), "body": parameters.get("texto", "")})
        return abrir(url, "Confira o e-mail no Gmail antes de enviar.")
    return abrir(url, "Solicitei a abertura do Gmail.")
