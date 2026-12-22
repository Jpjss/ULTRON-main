from plugins._whatsapp_core import operate, preview

PLUGIN = {
    "name": "whatsapp_web",
    "description": "WhatsApp em segundo plano. Verifica a aba pessoal ou localiza contato. Com mensagem, mostra o rascunho apenas no ULTRON. Para enviar use send_message. Nunca abra o Chrome para enviar.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "contato": {"type": "STRING", "description": "Nome exato como salvo na agenda"},
            "grupo": {"type": "STRING", "description": "Nome exato do grupo do WhatsApp"},
            "numero": {"type": "STRING", "description": "Número se o contato não tiver nome"},
            "mensagem": {"type": "STRING", "description": "Texto para revisão"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    receiver = (parameters.get("contato") or parameters.get("numero") or "").strip()
    if parameters.get("grupo"):
        receiver = "grupo: " + parameters["grupo"].strip()
    message = (parameters.get("mensagem") or "").strip()
    if message and not receiver:
        return "Qual o nome do contato salvo?"
    if message:
        preview(player, receiver, message, "Rascunho local • contato ainda não verificado")
        return "Rascunho preparado no ULTRON. Nenhuma mensagem enviada."
    result = operate(receiver)
    if receiver:
        preview(player, receiver, "", result)
    return result
