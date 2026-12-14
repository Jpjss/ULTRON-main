import re
from urllib.parse import urlencode

from plugins._servicos import abrir

PLUGIN = {
    "name": "whatsapp_web",
    "description": "Abra WhatsApp Web ou prepare mensagem pelo número internacional, sem enviar.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "numero": {"type": "STRING", "description": "Número com DDI e DDD"},
            "mensagem": {"type": "STRING", "description": "Texto para revisão"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    numero = parameters.get("numero") or ""
    texto = parameters.get("mensagem") or ""
    if not numero and not texto:
        return abrir("https://web.whatsapp.com/", "Solicitei a abertura do WhatsApp Web.")
    telefone = re.sub(r"[ ()+.-]", "", numero)
    if not re.fullmatch(r"[1-9][0-9]{6,14}", telefone):
        return "Qual é o número com DDI e DDD?"
    dados = urlencode({"phone": telefone, "text": texto})
    return abrir("https://web.whatsapp.com/send?" + dados, "Confira a conversa e confirme o envio no WhatsApp.")
