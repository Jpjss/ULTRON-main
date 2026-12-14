from urllib.parse import quote, urlencode

from plugins._servicos import abrir

PLUGIN = {
    "name": "gmail_web",
    "description": "Abra a caixa de entrada do Gmail, pesquise e-mails ou prepare um e-mail para revisão.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "busca": {"type": "STRING", "description": "Pesquisa do Gmail"},
            "para": {"type": "STRING", "description": "Endereço de e-mail"},
            "assunto": {"type": "STRING", "description": "Assunto"},
            "texto": {"type": "STRING", "description": "Corpo do e-mail"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    url = "https://mail.google.com/mail/u/0/"
    if parameters.get("busca"):
        url += "#search/" + quote(parameters["busca"], safe="")
    elif any(parameters.get(k) for k in ("para", "assunto", "texto")):
        url += "?" + urlencode({"view": "cm", "fs": "1", "to": parameters.get("para", ""),
                               "su": parameters.get("assunto", ""), "body": parameters.get("texto", "")})
        return abrir(url, "Confira o e-mail no Gmail antes de enviar.")
    return abrir(url, "Solicitei a abertura do Gmail.")
