from plugins._whatsapp_core import operate

PLUGIN = {
    "name": "whatsapp_web",
    "description": "Use a aba já aberta do WhatsApp Web no Chrome para focar, buscar contato pelo nome salvo ou preparar rascunho. Para enviar use send_message.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "contato": {"type": "STRING", "description": "Nome exato como salvo na agenda"},
            "numero": {"type": "STRING", "description": "Número se o contato não tiver nome"},
            "mensagem": {"type": "STRING", "description": "Texto para revisão"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    receiver = (parameters.get("contato") or parameters.get("numero") or "").strip()
    message = (parameters.get("mensagem") or "").strip()
    if message and not receiver:
        return "Qual o nome do contato salvo?"
    return operate(receiver, message)
