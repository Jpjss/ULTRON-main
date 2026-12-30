import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from core import confirm

from plugins._servicos import abrir

PLUGIN = {
    "name": "google_agenda",
    "description": "Consulte e leia compromissos da agenda principal. Abra o site só por pedido explícito. Para agendar use criar com título, início e fim locais. O ULTRON pede confirmação na tela e salva após o clique. Não use o navegador para criar eventos.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "acao": {"type": "STRING", "description": "consultar (padrão), abrir, conectar ou criar"},
            "periodo": {"type": "STRING", "description": "dia, semana ou mes"},
            "data": {"type": "STRING", "description": "Data local AAAA-MM-DD dentro do período. Padrão hoje."},
            "titulo": {"type": "STRING", "description": "Nome do evento"},
            "inicio": {"type": "STRING", "description": "AAAA-MM-DD HH:MM"},
            "fim": {"type": "STRING", "description": "AAAA-MM-DD HH:MM"},
            "local": {"type": "STRING", "description": "Local do evento"},
        },
    },
}


CONFIG = Path(__file__).resolve().parents[1] / "config"
SCOPES = ["https://www.googleapis.com/auth/calendar.events.readonly"]
WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
_lock = threading.Lock()
_months = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c))


def local_request(text):
    """Recognize simple read-only questions even when the model is offline."""
    phrase = " ".join(_fold(text).split()).strip(" .?!")
    if re.fullmatch(r"(?:ultron,? )?(?:conectar|conecte|vincular|vincule) (?:o )?google agenda", phrase):
        return {"acao": "conectar"}
    if re.fullmatch(r"(?:ultron,? )?(?:abra|abrir) (?:(?:a |o )?(?:minha )?)(?:google )?agenda(?: do google)?", phrase):
        return {"acao": "abrir"}
    if not re.fullmatch(
        r"(?:ultron,? )?(?:por favor,? )?"
        r"(?:o que (?:eu )?(?:tenho|temos|tem)(?: agendado| marcado| na agenda| de compromissos)?"
        r"|(?:tem|temos|tenho|ha|existe) (?:algo|alguma coisa|algum compromisso) (?:na (?:minha )?agenda|agendado|marcado)"
        r"|(?:quais(?: sao)? |leia |diga |fale )?(?:(?:os )?meus compromissos|os compromissos|a minha agenda|minha agenda|a agenda))"
        r"(?: (?:para |pra |do |da |no |na |de |para o |para a |pro )?"
        r"(?:hoje|amanha|dia|mes|semana|este mes|esse mes|(?:esta |essa |nesta |nessa )semana|proximo mes|mes que vem|proxima semana|semana que vem))?"
        r"(?:,? por favor)?", phrase
    ) or not re.search(r"agenda|compromissos|marcado", phrase):
        return None
    day = date.today()
    period = "dia"
    if "semana" in phrase:
        period = "semana"
        if "proxima" in phrase or "semana que vem" in phrase:
            day += timedelta(days=7)
    elif re.search(r"\bmes\b", phrase):
        period = "mes"
        if "proximo" in phrase or "que vem" in phrase:
            day = day.replace(day=1) + timedelta(days=32)
    elif "amanha" in phrase:
        day += timedelta(days=1)
    return {"acao": "consultar", "periodo": period, "data": day.isoformat()}


def _bounds(day, period):
    if period == "mes":
        start = day.replace(day=1)
        return start, (start + timedelta(days=32)).replace(day=1)
    if period == "semana":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7)
    if period != "dia":
        raise ValueError("periodo")
    return day, day + timedelta(days=1)


def _save(creds):
    token = CONFIG / "token_agenda.json"
    temp = token.with_suffix(".json.tmp")
    temp.write_text(creds.to_json(), encoding="utf-8")
    temp.replace(token)


def _authorize(scopes):
    from google_auth_oauthlib.flow import InstalledAppFlow

    client = CONFIG / "credentials.json"
    if not client.is_file():
        raise FileNotFoundError(client)
    flow = InstalledAppFlow.from_client_secrets_file(str(client), scopes)
    creds = flow.run_local_server(port=0, timeout_seconds=150, prompt="consent",
                                  authorization_prompt_message=None)
    granted = creds.granted_scopes if creds.granted_scopes is not None else creds.scopes
    if not set(scopes).issubset(granted or ()):
        raise PermissionError("OAuth")
    _save(creds)
    return creds


def _credentials():
    from google.oauth2.credentials import Credentials

    token = CONFIG / "token_agenda.json"
    if token.is_file():
        return Credentials.from_authorized_user_file(str(token))
    return None


def _connect():
    if not (CONFIG / "credentials.json").is_file():
        return "Falta o arquivo OAuth de aplicativo para computador em config/credentials.json."
    current = _credentials()
    if current and current.has_scopes([WRITE_SCOPE]):
        _authorize([WRITE_SCOPE])
        return "Google Agenda conectado para leitura e agendamento."
    _authorize(SCOPES)
    return "Google Agenda conectado para leitura."


def _events(creds, start, end):
    from google.auth.transport.requests import AuthorizedSession

    params = {
        "timeMin": datetime.combine(start, datetime.min.time()).astimezone().isoformat(),
        "timeMax": datetime.combine(end, datetime.min.time()).astimezone().isoformat(),
        "singleEvents": "true", "orderBy": "startTime", "maxResults": 250,
        "fields": "nextPageToken,items(summary,start,end,status,attendees(self,responseStatus))",
    }
    url = EVENTS
    with AuthorizedSession(creds) as session:
        while True:
            response = session.get(url, params=params, timeout=15)
            response.raise_for_status()
            page = response.json()
            for event in page.get("items", []):
                declined = any(a.get("self") and a.get("responseStatus") == "declined"
                               for a in event.get("attendees", []))
                if not declined and event.get("status") != "cancelled":
                    yield event
            if not page.get("nextPageToken"):
                break
            params["pageToken"] = page["nextPageToken"]


def _day(d):
    return f"{d.day} de {_months[d.month - 1]}"


def _describe(event):
    title = " ".join(event.get("summary", "").split()) or "Compromisso sem título"
    start = event["start"]
    if "date" in start:
        first = date.fromisoformat(start["date"])
        last = date.fromisoformat(event["end"]["date"]) - timedelta(days=1)
        when = "dia inteiro" if last == first else f"até {_day(last)}"
        return f"{_day(first)}, {when}, {title}."
    instant = datetime.fromisoformat(start["dateTime"]).astimezone()
    return f"{_day(instant)}, às {instant:%H:%M}, {title}."


def _consult(parameters):

    try:
        day = date.fromisoformat(parameters["data"]) if parameters.get("data") else date.today()
        start, end = _bounds(day, _fold(parameters.get("periodo") or "dia"))
    except (TypeError, ValueError, OverflowError):
        return "Informe uma data válida e escolha dia, semana ou mês."
    creds = _credentials()
    if creds is None:
        return "A agenda ainda não está conectada. Diga conectar Google Agenda para autorizar a leitura."
    old_token = creds.token
    entries = [_describe(event) for event in _events(creds, start, end)]
    if creds.token != old_token:
        _save(creds)
    period = _day(start) if end - start == timedelta(days=1) else f"{_day(start)} a {_day(end - timedelta(days=1))}"
    if not entries:
        return f"Agenda de {period} sem compromissos."
    count = "um compromisso" if len(entries) == 1 else f"{len(entries)} compromissos"
    return f"Na agenda de {period}, você tem {count}. " + " ".join(entries)


def run(parameters, player=None, session_memory=None):
    creating = any(parameters.get(k) for k in ("titulo", "inicio", "fim", "local"))
    action = _fold(parameters.get("acao") or ("criar" if creating else "consultar"))
    if action == "abrir":
        return abrir("https://calendar.google.com/calendar/u/0/r", "Solicitei a abertura da agenda.")
    if action not in ("conectar", "consultar", "criar"):
        return "Escolha consultar, abrir, conectar ou criar."
    if not _lock.acquire(blocking=False):
        return "Já existe uma operação em andamento na agenda."
    try:
        if action == "criar":
            return _prepare(parameters)
        if action == "conectar":
            return _connect()
        return _consult(parameters)
    except Exception as exc:
        print(f"[Google Agenda] {type(exc).__name__}")
        if type(exc).__name__ == "RefreshError" and "invalid_grant" in str(exc):
            return "A autorização do Google Agenda expirou ou foi revogada. Diga conectar Google Agenda e autorize o acesso no navegador."
        return "Não consegui acessar a agenda. Verifique a conexão e a autorização do Google."
    finally:
        _lock.release()


def _prepare(parameters):
    title = " ".join(str(parameters.get("titulo") or "").split())
    location = " ".join(str(parameters.get("local") or "").split())
    if not title:
        return "Qual é o título do compromisso? Ainda não salvei nada."
    try:
        start, end = (datetime.strptime(parameters.get(k, ""), "%Y-%m-%d %H:%M").astimezone()
                      for k in ("inicio", "fim"))
    except (TypeError, ValueError, OverflowError):
        return "Informe a data e os horários de início e fim. Ainda não salvei nada."
    if end <= start:
        return "O fim precisa ser depois do início. Ainda não salvei nada."
    if confirm.pending_title():
        return "Já existe uma confirmação pendente. Confirme ou cancele na tela antes de continuar."
    creds = _credentials()
    needs_auth = not creds or not creds.has_scopes([WRITE_SCOPE])
    if needs_auth and not (CONFIG / "credentials.json").is_file():
        return "Falta config/credentials.json para autorizar o agendamento. Não salvei nada."
    event = {"id": uuid4().hex, "summary": title, "location": location,
             "start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
    detail = (f"{title}\n{start:%d/%m/%Y às %H:%M} até {end:%d/%m/%Y às %H:%M}"
              " (horário local)")
    if location:
        detail += f"\nLocal: {location}"
    if needs_auth:
        detail += "\nAo confirmar, autorize o Google na conta em que deseja salvar."
    result = confirm.request("google_agenda", "Salvar na agenda principal do Google?",
                             detail, lambda: _insert(event, creds, needs_auth))
    if not result.startswith("[CONFIRMATION_PENDING]"):
        return "Não consegui mostrar a confirmação na tela. Não salvei o compromisso."
    return "[CONFIRMATION_PENDING] " + detail + "\nConfirme ou cancele na tela do ULTRON. Ainda não salvei o compromisso."


def _insert(event, creds, needs_auth):
    """Only called from the HUD confirmation worker, never by a model argument."""
    from google.auth.transport.requests import AuthorizedSession

    with _lock:
        try:
            if needs_auth:
                creds = _authorize([WRITE_SCOPE])
            else:
                current = _credentials()
                if not current or current.refresh_token != creds.refresh_token:
                    return "A conta mudou. Não salvei. Solicite o agendamento novamente."
                creds = current
        except Exception as exc:
            print(f"[Google Agenda OAuth] {type(exc).__name__}")
            return "Não consegui autorização do Google. O compromisso não foi salvo."
        try:
            old_token = creds.token
            with AuthorizedSession(creds) as session:
                response = session.post(EVENTS, json=event, timeout=15)
                if response.status_code in (401, 403):
                    return "O Google recusou a gravação. Reconecte o Google Agenda e confira a permissão."
                response.raise_for_status()
                saved = response.json()
            if creds.token != old_token:
                _save(creds)
            if saved.get("id") == event["id"] and saved.get("status") == "confirmed":
                return "Compromisso salvo no Google Agenda. " + _describe(saved)
        except Exception as exc:
            print(f"[Google Agenda criação] {type(exc).__name__}")
        return "Não consegui confirmar a gravação. Confira a agenda antes de tentar novamente."
