import re
import threading
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from plugins._servicos import abrir

PLUGIN = {
    "name": "google_agenda",
    "description": "Consulte e leia compromissos da agenda principal. Abra o site só por pedido explícito. Para criar um evento, prepare o formulário para revisão.",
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
_lock = threading.Lock()
_months = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


def _fold(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold())
                   if not unicodedata.combining(c))


def local_request(text):
    """Recognize simple read-only questions even when the model is offline."""
    phrase = _fold(text).strip(" .?!")
    if re.fullmatch(r"(?:ultron,? )?(?:conectar|conecte|vincular|vincule) (?:o )?google agenda", phrase):
        return {"acao": "conectar"}
    if re.fullmatch(r"(?:ultron,? )?(?:abra|abrir) (?:(?:a |o )?(?:minha )?)(?:google )?agenda(?: do google)?", phrase):
        return {"acao": "abrir"}
    if not re.fullmatch(
        r"(?:ultron,? )?(?:por favor,? )?"
        r"(?:o que (?:eu )?(?:tenho|temos|tem)(?: agendado| marcado| na agenda| de compromissos)?"
        r"|(?:quais(?: sao)? |leia |diga |fale )?(?:(?:os )?meus compromissos|os compromissos|a minha agenda|minha agenda|a agenda))"
        r"(?: (?:para |pra |do |da |no |na |de |para o |para a |pro )?"
        r"(?:hoje|amanha|dia|mes|semana|este mes|esse mes|esta semana|proximo mes|mes que vem|proxima semana))?"
        r"(?:,? por favor)?", phrase
    ) or not re.search(r"agenda|compromissos|marcado", phrase):
        return None
    day = date.today()
    period = "dia"
    if "semana" in phrase:
        period = "semana"
        if "proxima" in phrase:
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


def _connect():
    from google_auth_oauthlib.flow import InstalledAppFlow

    client = CONFIG / "credentials.json"
    if not client.is_file():
        return "Falta o arquivo OAuth de aplicativo para computador em config/credentials.json."
    flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
    creds = flow.run_local_server(port=0, timeout_seconds=150, prompt="consent",
                                  authorization_prompt_message=None)
    _save(creds)
    return "Google Agenda conectado para leitura."


def _events(creds, start, end):
    from google.auth.transport.requests import AuthorizedSession

    params = {
        "timeMin": datetime.combine(start, datetime.min.time()).astimezone().isoformat(),
        "timeMax": datetime.combine(end, datetime.min.time()).astimezone().isoformat(),
        "singleEvents": "true", "orderBy": "startTime", "maxResults": 250,
        "fields": "nextPageToken,items(summary,start,end,status,attendees(self,responseStatus))",
    }
    url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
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
    from google.oauth2.credentials import Credentials

    try:
        day = date.fromisoformat(parameters["data"]) if parameters.get("data") else date.today()
        start, end = _bounds(day, _fold(parameters.get("periodo") or "dia"))
    except (TypeError, ValueError, OverflowError):
        return "Informe uma data válida e escolha dia, semana ou mês."
    token = CONFIG / "token_agenda.json"
    if not token.exists():
        return "A agenda ainda não está conectada. Diga conectar Google Agenda para autorizar a leitura."
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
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
    if action == "criar":
        return _prepare(parameters)
    if action not in ("conectar", "consultar"):
        return "Escolha consultar, abrir, conectar ou criar."
    if not _lock.acquire(blocking=False):
        return "Já existe uma operação em andamento na agenda."
    try:
        if action == "conectar":
            return _connect()
        return _consult(parameters)
    except Exception as exc:
        print(f"[Google Agenda] {type(exc).__name__}")
        return "Não consegui acessar a agenda. Verifique a conexão e a autorização do Google."
    finally:
        _lock.release()


def _prepare(parameters):
    dados = {"action": "TEMPLATE", "text": parameters.get("titulo", ""),
             "location": parameters.get("local", "")}
    if parameters.get("inicio") or parameters.get("fim"):
        try:
            inicio = datetime.strptime(parameters.get("inicio", ""), "%Y-%m-%d %H:%M")
            fim = datetime.strptime(parameters.get("fim", ""), "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return "Informe as datas e horários de início e fim."
        if fim <= inicio:
            return "O fim precisa ser depois do início."
        dados["dates"] = f"{inicio:%Y%m%dT%H%M%S}/{fim:%Y%m%dT%H%M%S}"
    return abrir("https://calendar.google.com/calendar/render?" + urlencode(dados),
                 "Confira os detalhes e salve o evento no Google Agenda.")
