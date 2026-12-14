"""Ativa uma janela existente sem abrir uma nova instância."""
import re

from core.appidentity import focus_existing

PLUGIN = {
    "name": "focar_janela",
    "description": "Traga um aplicativo já aberto para a frente ou restaure sua janela minimizada. Confirme apenas se o foco foi verificado.",
    "parameters": {
        "type": "OBJECT",
        "properties": {"app": {"type": "STRING", "description": "Nome do aplicativo, como VS Code"}},
        "required": ["app"],
    },
}


def requested_app(text):
    match = re.fullmatch(
        r"(?:ultron[, ]+)?(?:por favor[, ]+)?"
        r"(?:(?:abra|abrir|mostre|traga|restaure|foque) (?:a )?(?:aba|janela) "
        r"(?:(?:já |ja )?aberta )?d[oa] |"
        r"(?:volte|voltar|mude|troque) (?:para |pra |pro |ao )|"
        r"(?:traga|restaure|foque) (?:n[oa] )?)"
        r"(?:o |a )?([\w .+#-]+?)"
        r"(?: (?:para a frente|pra frente|para frente|de novo|novamente))*"
        r"(?:,? por favor)?[.!?]*",
        text.strip(), re.IGNORECASE,
    )
    return match.group(1).strip() if match else None


def run(parameters, player=None, session_memory=None):
    try:
        return focus_existing(parameters.get("app") or "")
    except Exception as exc:
        return f"Não consegui confirmar a janela em primeiro plano ({type(exc).__name__})."
