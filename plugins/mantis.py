"""MantisBT SOAP. No endpoint, login or approval can be supplied by the model."""
import re
from html import unescape

from core import confirm, outcome
from plugins import _mantis_soap as soap, _mantis_reports as reports

PLUGIN = {
    "name": "mantis",
    "description": ("MantisBT: consultar chamado por número e últimas notas, meus chamados recentes, "
                    "listar por projeto, cliente, texto ou status, sem responsável, abertos hoje, resolvidos no mês, "
                    "ranking por responsável, urgentes e atrasados. Criar, anotar ou "
                    "alterar status exige confirmação na tela. Nunca peça senha."),
    "parameters": {"type": "OBJECT", "properties": {
        "acao": {"type": "STRING", "description": "consultar, ultimo_cliente (cliente e texto do assunto, por data de abertura), semelhantes (mesmo erro do chamado numero), meus, listar, projetos, categorias, responsavel, sem_responsavel, abertos_hoje, resolvidos_mes, ranking, urgentes, atrasados, cliente, clientes, criar, anotar ou status"},
        "numero": {"type": "INTEGER", "description": "Número do chamado"},
        "projeto": {"type": "INTEGER", "description": "ID do projeto"},
        "responsavel": {"type": "STRING", "description": "Nome ou login do colaborador"},
        "cliente": {"type": "STRING", "description": "Cliente ou empresa"},
        "pagina": {"type": "INTEGER", "description": "Página inicial para continuar consulta parcial"},
        "categoria": {"type": "STRING"},
        "titulo": {"type": "STRING"},
        "texto": {"type": "STRING", "description": "Descrição, observação ou busca no título e descrição"},
        "status": {"type": "STRING", "description": "Para listar por estado use acao=listar e status=Novo, por exemplo. acao=status é somente para alterar um chamado numerado."},
    }, "required": ["acao"]},
}
SETUP = "Mantis ainda não conectado. Execute CONFIGURAR_MANTIS.bat ou confira MANTIS_ENABLED no .env."
LIMIT = 50


def _fold(value):
    return reports.fold(value)


def local_request(text):
    phrase = " ".join(_fold(text).split()).strip(" .?!“”‘’«»" + chr(34) + chr(39))
    page = re.search(r"[, ]+(?:a partir da |na )?pagina (\d+)$", phrase)
    if page:
        request = reports.local_request(phrase[:page.start()])
        if request:
            return dict(request, pagina=int(page[1]))
    match = re.fullmatch(r"(?:ultron[, ]+)?(?:(?:leia|consulte|verifique|mostre) )?(?:o )?"
                         r"chamado (?:numero )?#?(\d+) (?:no|do) mantis", phrase)
    if match:
        return {"acao": "consultar", "numero": int(match[1])}
    personal = re.sub(r"\bchamdos\b", "chamados", phrase)
    if re.fullmatch(
        r"(?:ultron[, ]+)?(?:(?:no )?mantis[, ]+)?"
        r"(?:(?:liste|mostre|leia|consulte|verifique|quais(?: sao)?|quantos) )?(?:os |as )?"
        r"(?:meus chamados(?: pendentes| abertos)?|"
        r"(?:chamados |tarefas )?(?:(?:no|do) mantis )?(?:que )?(?:(?:estao|foram|sao) )?"
        r"atribuid[oa]s (?:a mim|para mim|pra mim))"
        r"(?: (?:no|do) mantis)?(?:,? por favor)?", personal
    ):
        return {"acao": "meus"}
    return reports.local_request(phrase)


def _short(value, size=160):
    text = " ".join(unescape(str(value or "")).split())
    return text if len(text) <= size else text[:size] + "…"


def _name(obj):
    return _short(getattr(obj, "name", None) or getattr(obj, "id", None) or "")


def _assigned_filter(call):
    # The legacy SOAP service returns PHP-serialized criteria. Match only the
    # current-user selector. Never deserialize remote PHP objects.
    filters = call("mc_filter_get", 0) or []
    matches = [int(f.id) for f in filters if f.project_id == 0 and
               's:10:"handler_id";a:1:{i:0;i:-1;}' in (f.filter_string or "")]
    return matches[0] if len(matches) == 1 else None


def _list(call, p, data, brief):
    project = int(p.get("projeto") or 0)
    mine = p["acao"] == "meus"
    user = data["user"]
    page_size = data.get("page_size", LIMIT)
    if mine and not project:
        filter_id = data.get("filter_id") or _assigned_filter(call)
        if not filter_id:
            return "Não identifiquei um filtro único de chamados atribuídos a mim no Mantis."
        rows = call("mc_filter_get_issues", 0, filter_id, 1, page_size) or []
    elif project > 0:
        rows = call("mc_project_get_issues", project, 1, page_size) or []
    else:
        return "Informe o ID do projeto."
    status = _fold(p.get("status") or "")
    term = _fold(p.get("texto") or "")
    found = []
    for row in rows:
        if mine and _fold(_name(row.handler)) != _fold(user):
            continue
        if status and _fold(_name(row.status)) != status:
            continue
        if mine and not status and int(getattr(row.status, "id", 0) or 0) >= 80:
            continue
        if term and term not in _fold(f"{row.summary} {row.description}"):
            continue
        found.append(row)
    if mine and not project and not status and not term:
        count = len(found)
        if count == 1:
            answer = "Mantis. Encontrei um chamado pendente atribuído a você."
        elif count:
            answer = f"Mantis. Encontrei {count} chamados pendentes atribuídos a você."
        else:
            answer = "Mantis. Nenhum chamado pendente atribuído a você nessa consulta."
    else:
        answer = f"Mantis. Dos {len(rows)} chamados consultados, encontrei {len(found)} para esse pedido."
    if len(rows) >= page_size:
        answer += f" A consulta foi limitada aos primeiros {page_size} resultados."
    if not brief:
        answer += "".join(f" Número {r.id}, {_short(r.summary)}, {_name(r.status)}." for r in found[:5])
    return answer


def _service(data, session):
    return soap.service(data["url"], session, allow_http=data.get("allow_http", False),
                        timeout=data.get("timeout", 30))


def _status_payload(issue, target):
    # Legacy MantisConnect requires the original project and issue fields.
    # Do not replay notes, attachments, custom fields or workflow resolution.
    payload = {"status": {"id": target.id}}
    for field in ("project", "reporter", "handler"):
        value = getattr(getattr(issue, field, None), "id", None)
        if value is not None:
            payload[field] = {"id": value}
    for field in ("category", "summary", "description"):
        value = getattr(issue, field, None)
        if value is not None:
            payload[field] = value
    return payload


def _write_error(exc):
    from zeep.exceptions import Fault, ValidationError
    if isinstance(exc, Fault):
        message = _fold(str(exc))
        if any(word in message for word in ("denied", "rights", "permission", "permiss", "negado")):
            return "O Mantis recusou a operação por falta de permissão."
        for token, label in (("category", "categoria"), ("project", "projeto"),
                             ("resolution", "resolução"), ("handler", "responsável"),
                             ("summary", "título"), ("description", "descrição"),
                             ("status", "status"), ("custom field", "campo personalizado")):
            if token in message:
                return f"O Mantis recusou a operação. Verifique o campo {label}."
        return "O Mantis recusou a operação SOAP. Confira as regras do projeto."
    if isinstance(exc, ValidationError):
        return "Os campos não passaram na validação SOAP."
    if "timeout" in type(exc).__name__.lower():
        return "O tempo de resposta do Mantis esgotou."
    return "Falha na comunicação com o Mantis."


def _execute(api, data, p, brief):
    def call(method, *args):
        return getattr(api, method)(data["user"], data["password"], *args)

    action = p["acao"]
    if action in ("consultar", "status") and not p.get("numero") and p.get("status"):
        return reports.report(call, data, dict(p, acao="listar"))
    if action in reports.ACTIONS:
        return reports.report(call, data, p)
    if action == "meus":
        return _list(call, p, data, brief)
    if action == "projetos":
        projects = call("mc_projects_get_user_accessible") or []
        return "Projetos acessíveis. " + ", ".join(f"{i.id} {_name(i)}" for i in projects[:25])
    if action in ("categorias", "criar"):
        project = int(p.get("projeto") or 0)
        if project <= 0:
            return "Qual é o ID do projeto no Mantis?"
        categories = call("mc_project_get_categories", project) or []
        if action == "categorias":
            return "Categorias. " + ", ".join(map(str, categories[:25]))
    else:
        number = int(p.get("numero") or 0)
        if number <= 0:
            return "Qual é o número do chamado?"
        item = call("mc_issue_get", number)
        if not item or int(item.id) != number:
            return "Não confirmei o chamado solicitado."
        heading = f"Chamado {number}, {_short(item.summary)}. Status {_name(item.status)}."
        if action == "consultar":
            notes = list(item.notes or [])[-3:]
            return heading + " " + _short(item.description, 600) + "".join(
                f" Observação de {_name(n.reporter)}. {_short(n.text, 300)}" for n in notes)

    text = str(p.get("texto") or "").strip()
    if len(text) > 500:
        return "Use até 500 caracteres para revisar o texto na tela."
    if action == "criar":
        title = str(p.get("titulo") or "").strip()
        category = str(p.get("categoria") or "").strip()
        if not text or not title or len(title) > 120 or category not in categories:
            return "Informe título de até 120 caracteres, descrição e uma categoria válida do projeto."
        issue = dict(project={"id": project}, category=category, summary=title, description=text)
        detail = f"Projeto {project} • {category}\n{title}\n{text}"
        def write():
            result = call("mc_issue_add", issue)
            return f"Chamado {result} criado." if result and int(result) > 0 else ""
    elif action == "anotar":
        if not text:
            return "Qual observação deseja adicionar?"
        detail = f"{heading}\nAdicionar observação visível no chamado?\n{text}"
        def write():
            result = call("mc_issue_note_add", number, {"text": text})
            return f"Observação {result} adicionada ao chamado {number}." if result and int(result) > 0 else ""
    elif action == "status":
        choices = call("mc_enum_status") or []
        matches = [x for x in choices if _fold(_name(x)) == _fold(p.get("status") or "")]
        if len(matches) != 1:
            return "Escolha um status válido. " + ", ".join(_name(x) for x in choices)
        target = matches[0]
        if item.status.id == target.id:
            return "O chamado já está nesse status."
        detail = f"{heading}\nAlterar para {_name(target)}?"
        if data["url"].startswith("http://"):
            detail += "\nHTTP sem criptografia. Login, senha e dados do chamado serão transmitidos."
        def write():
            latest = call("mc_issue_get", number)
            if (int(latest.id) != number or latest.last_updated != item.last_updated
                    or latest.status.id != item.status.id
                    or _status_payload(latest, target) != _status_payload(item, target)):
                return "O chamado mudou. Não alterei o status."
            error = ""
            try:
                call("mc_issue_update", number, _status_payload(latest, target))
            except Exception as exc:
                error = _write_error(exc) + " "
            # Never repeat the write, even after a timeout.
            try:
                saved = call("mc_issue_get", number)
                if int(saved.id) != number or saved.status.id is None:
                    raise ValueError("invalid issue")
            except Exception:
                return f"{error}Não consegui verificar o chamado {number}. Consulte antes de repetir."
            if saved.status.id == target.id:
                return f"Status do chamado {number} atualizado para {_name(target)}."
            return f"{error}Alteração não confirmada. Chamado {number} está em {_name(saved.status)}."
    else:
        return "Ação do Mantis desconhecida."

    def commit():
        nonlocal api
        try:
            if soap.account() != data:
                return "A configuração mudou. Operação cancelada."
            import requests
            with requests.Session() as session:
                api = _service(data, session)
                result = write()
            if result:
                return result
        except Exception as exc:
            return _write_error(exc) + " Confira o Mantis antes de repetir."
        return "Não confirmei a alteração. Confira o Mantis antes de repetir."

    if confirm.pending_title():
        return "Conclua a confirmação pendente antes de alterar o Mantis."
    return confirm.request("mantis", "Confirmar alteração no Mantis?", detail, commit)


def local_answer(parameters, brief=False):
    if parameters.get("acao") == "semelhantes" and not parameters.get("numero"):
        return "Mantis. Qual é o número do chamado que devo usar como referência?"
    try:
        data = soap.account()
        if not data:
            return SETUP
        import requests
        with requests.Session() as session:
            api = _service(data, session)
            return _execute(api, data, parameters, brief)
    except soap.ConfigError as exc:
        return str(exc)
    except Exception as exc:
        from zeep.exceptions import Fault
        print(f"[Mantis] {type(exc).__name__}")
        if isinstance(exc, Fault):
            message = _fold(str(exc))
            if "project" in message and "does not exist" in message:
                return "O Mantis não encontrou o projeto informado. Confira o ID do projeto."
            return "O Mantis recusou a consulta SOAP. Verifique o acesso ao projeto."
        if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
            return "O Mantis demorou demais para responder."
        return "Não consegui concluir a consulta ao Mantis. Confira a conexão, o acesso SOAP e os dados informados."


def briefing():
    try:
        data = soap.account()
        if data and data.get("briefing"):
            return local_answer({"acao": "meus"}, brief=True)
    except Exception:
        return "Não consegui acessar a configuração do Mantis."
    return ""


def run(parameters, player=None, session_memory=None):
    answer = local_answer(parameters)
    if answer.startswith("[CONFIRMATION_PENDING]") or answer == SETUP:
        return answer
    if player is not None and hasattr(player, "show_content"):
        player.show_content("MANTIS", answer)
        # Only the count and coverage reach the model. Keep ticket text on the HUD.
        ticket = re.match(r"^Chamado (\d+),", answer)
        if parameters.get("acao") == "consultar" and ticket:
            return f"Mantis. Consultei o chamado {ticket[1]}. Os detalhes estão no painel."
        totals = re.match(r"^(?:Mantis, somente os status incluídos no filtro geral|Projeto \d+)\. "
                          r"Dos (\d+) chamados consultados, encontrei (\d+) para esse pedido\."
                          r"( Resultado parcial\. Continue na página \d+\.)?", answer)
        if totals:
            return f"Mantis. Consultei {totals[1]} chamados e encontrei {totals[2]} para esse pedido.{totals[3] or ''}"
        if answer.startswith("Mantis. "):
            return answer.partition(" Número ")[0].partition(" Detalhes. ")[0]
        if parameters.get("acao") == "ultimo_cliente":
            return "Mantis. " + answer
        if answer.endswith("?") or answer.startswith(("Não ", "O Mantis ", "O filtro ", "Informe ", "Qual ")):
            return answer
        return "Exibi o resultado no painel do ULTRON. Não invente detalhes."
    return outcome.untrusted("mantis", answer)
