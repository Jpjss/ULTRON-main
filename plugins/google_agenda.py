from datetime import datetime
from urllib.parse import urlencode

from plugins._servicos import abrir

PLUGIN = {
    "name": "google_agenda",
    "description": "Abra o Google Agenda ou prepare evento para revisão. Use horários locais.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "titulo": {"type": "STRING", "description": "Nome do evento"},
            "inicio": {"type": "STRING", "description": "AAAA-MM-DD HH:MM"},
            "fim": {"type": "STRING", "description": "AAAA-MM-DD HH:MM"},
            "local": {"type": "STRING", "description": "Local do evento"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    if not any(parameters.values()):
        return abrir("https://calendar.google.com/calendar/u/0/r", "Solicitei a abertura da agenda.")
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
