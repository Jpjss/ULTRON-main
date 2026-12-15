"""Read-only, paged Mantis reports. Keep the personal briefing independent."""
from collections import Counter
from datetime import date, datetime
from html import unescape
import re
import time
import unicodedata

ACTIONS = {"ultimo_cliente", "semelhantes", "listar", "responsavel", "sem_responsavel", "abertos_hoje", "resolvidos_mes",
           "ranking", "urgentes", "atrasados", "cliente", "clientes"}


def fold(text):
    text = unescape(str(text or "")).casefold().strip()
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def local_request(phrase):
    phrase = re.sub(r"^(?:ultron[, ]+)?(?:(?:no )?mantis[, ]+)?", "", phrase)
    phrase = re.sub(r" (?:no|do) mantis$", "", phrase)
    phrase = re.sub(r" em todos os projetos$", "", phrase)
    phrase = re.sub(r"\s+,? por favor$", "", phrase)
    latest = re.fullmatch(
        r"(?:(?:voce )?(?:consegue|pode) )?(?:me )?"
        r"(?:(?:mostrar|mostre|liste|listar|consulte|verifique|buscar|busque|qual(?: foi| e)?) )?"
        r"(?:o )?(?:ultimo|mais recente) ch(?:a)?m(?:a)?do(?: aberto| criado| registrado)? "
        r"(?:para (?:o |a )?|do |da |de )(?:cliente )?(.+?) "
        r"(?:sobre|referente a|relacionado a|a respeito de) (.+)", phrase)
    if latest:
        return {"acao": "ultimo_cliente", "cliente": latest[1], "texto": latest[2]}
    similar = re.fullmatch(
        r"(?:(?:voce )?(?:consegue|pode) )?(?:(?:listar?|liste|mostre|mostrar|procure|buscar|busque|quais sao|quais) )?"
        r"(?:(?:os|outros|os outros) )?cham(?:a)?dos "
        r"(?:(?:(?:que (?:tem|tenham|apresentam)|com) )?(?:o )?mesmo (?:erro|problema|escopo)"
        r"|semelhantes|parecidos|similares)(?: em seu escopo| no escopo)?"
        r"(?: (?:do|ao|com o|de referencia) (?:chamado )?#?(\d+))?", phrase)
    if similar:
        return {"acao": "semelhantes", "numero": int(similar[1] or 0)}
    phrase = re.sub(r"^(?:liste|leia|mostre|quais sao|quantos|quais|consulte|verifique) (?:os |o )?", "", phrase)
    phrase = re.sub(r"^chamdos\b", "chamados", phrase)
    by_state = re.fullmatch(
        r"chamados (?:(?:com (?:o )?|no |em |por )?(?:estado|status|situacao) "
        r"(?:de )?|na situacao (?:de )?)(.+)", phrase)
    if by_state:
        state = by_state[1].strip(" “”‘’«»" + chr(34) + chr(39))
        if state in ("novo", "novos", "10"):
            return {"acao": "listar", "status": "Novo"}
        if state and not re.search(r"\b(?:projeto|cliente|hoje|ontem|pagina|mes|e|ou)\b", state):
            return {"acao": "listar", "status": state}
    if phrase in ("chamados novos", "novos chamados"):
        return {"acao": "listar", "status": "Novo"}
    actions = {"chamados sem responsavel": "sem_responsavel", "chamados nao atribuidos": "sem_responsavel",
               "chamados abertos hoje": "abertos_hoje", "chamados foram abertos hoje": "abertos_hoje",
               "chamados resolvidos no mes": "resolvidos_mes", "chamados resolvidos este mes": "resolvidos_mes",
               "chamados urgentes": "urgentes", "chamados atrasados": "atrasados",
               "ranking de chamados por responsavel": "ranking", "ranking por responsavel": "ranking",
               "clientes com chamados pendentes": "clientes", "clientes possuem chamados aguardando atendimento": "clientes"}
    if phrase in actions:
        return {"acao": actions[phrase]}
    if re.search(r"\b(?:projeto|status|pagina|categoria|periodo)\b", phrase):
        return None
    for pattern, key in ((r"chamados (?:do|da|para o) cliente (.+)", "cliente"),
                         (r"chamados (?:atribuidos (?:a|ao)|do|da) (.+)", "responsavel"),
                         (r"chamados (?:o |a )?(.+?) tem pendentes", "responsavel")):
        match = re.fullmatch(pattern, phrase)
        if match:
            return {"acao": key, key: match[1]}
    return None


def _date(value):
    if isinstance(value, datetime):
        return value.astimezone().date()
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    try:
        if raw.isdecimal():
            return datetime.fromtimestamp(int(raw)).date() if int(raw) > 0 else None
        if "/" in raw:
            return datetime.strptime(raw[:10], "%d/%m/%Y").date()
        return datetime.fromisoformat(raw).astimezone().date()
    except (ValueError, OSError, OverflowError):
        return None


def _custom(row, *keys):
    for attr in getattr(row, "custom_fields", None) or []:
        if fold(getattr(attr.field, "name", "")) in keys and attr.value:
            return str(attr.value)
    return ""


def _name(obj):
    return " ".join(unescape(str(getattr(obj, "name", "") or "")).split())


def _general_filter(call, data):
    if data.get("general_filter_id"):
        return data["general_filter_id"], None
    filters = call("mc_filter_get", 0) or []
    available = [f for f in filters if f.project_id == 0 and
                 's:10:"handler_id";a:1:{i:0;i:0;}' in (f.filter_string or "")]
    preferred = [f for f in available if fold(f.name) == "ultron geral"]
    selected = preferred or available
    if len(selected) != 1:
        return None, None
    encoded = selected[0].filter_string
    match = re.search(r'"show_status";a:\d+:\{([i:0-9;-]+)\}', encoded)
    states = {int(i) for i in re.findall(r"i:\d+;i:(\d+);", match[1])} if match else set()
    return int(selected[0].id), states if states and 0 not in states else None


def _fetch(call, data, p):
    size = data.get("page_size", 50)
    # MantisConnect returns numeric status codes in its lightweight headers.
    headers = (p["acao"] == "sem_responsavel" and not p.get("status")
               or p["acao"] == "listar" and p.get("_state_id") is not None) and not any(
        p.get(k) for k in ("texto", "cliente", "responsavel"))
    if headers:
        size = 200
    elif p["acao"] == "semelhantes":
        size = max(size, 100)
    project = int(p.get("projeto") or 0)
    page = max(1, int(p.get("pagina") or 1))
    if project > 0:
        args = ("mc_project_get_issue_headers" if headers else "mc_project_get_issues", project)
    else:
        fid, states = _general_filter(call, data)
        if not fid:
            return None, "Não identifiquei um filtro geral. Informe o ID do projeto ou configure o filtro ULTRON Geral."
        if states and max(states) < 80 and (p["acao"] == "resolvidos_mes" or
                fold(p.get("status")) in ("80", "90", "resolvido", "fechado")):
            return None, ("O filtro geral do Mantis exclui resolvidos e fechados. Consulte um projeto "
                          "ou selecione um filtro que os inclua. A contagem mensal exige a data de resolução.")
        if states and p.get("_state_id") is not None and p["_state_id"] not in states:
            return None, "O filtro geral não inclui esse estado. Informe o projeto para consultar."
        args = ("mc_filter_get_issue_headers" if headers else "mc_filter_get_issues", 0, fid)
    rows = {}
    extended = headers or p["acao"] == "semelhantes"
    deadline = time.monotonic() + (38 if extended else 18)
    for _ in range(20 if extended else 5):
        try:
            batch = call(*args, page, size) or []
        except Exception:
            if not rows:
                raise
            break
        before = len(rows)
        rows.update((int(row.id), row) for row in batch)
        if len(batch) < size:
            return list(rows.values()), ""
        page += 1
        if len(rows) == before or time.monotonic() >= deadline:
            break
    return list(rows.values()), f" Resultado parcial. Continue na página {page}."


_STOP = set(("erro erros falha problema sistema tela chamado cliente usuario quando para pelo pela "
             "como esta este esse essa isso muito feito fazer ocorre ocorrer sempre mesmo mesma "
             "apresenta ao tentar apos segue anexo favor verificar versao").split())


def _signature(row):
    title = fold(row.summary)
    text = title + " " + fold(getattr(row, "description", "") or "")[:5000]
    codes = set(re.findall(r"\b(?:[a-z]{2,12}[-_]?\d{3,}|0x[0-9a-f]{4,})\b", text))
    codes.update(re.findall(r"\b(?:erro|error|codigo|rejeicao|sqlstate)\s*[:#-]?\s*(\d{3,})\b", text))
    def tokens(value):
        return set(re.findall(r"\b[a-z][a-z0-9_]{3,}\b", value)) - _STOP
    return codes, tokens(title), tokens(text)


def _similar(call, data, p):
    number = int(p.get("numero") or 0)
    if number <= 0:
        return "Mantis. Qual é o número do chamado que devo usar como referência?"
    reference = call("mc_issue_get", number)
    if not reference or int(reference.id) != number:
        return "Mantis. Não consegui confirmar o chamado de referência."
    codes, title, words = _signature(reference)
    if not codes and len(words) < 2:
        return f"Mantis. O chamado {number} não tem detalhes suficientes para comparar o erro."
    rows, partial = _fetch(call, data, p)
    if rows is None:
        return "Mantis. " + partial
    ranked = []
    checked = 0
    for row in rows:
        if int(row.id) == number:
            continue
        checked += 1
        other_codes, other_title, other_words = _signature(row)
        same_code = bool(codes & other_codes)
        if codes and other_codes and not same_code:
            continue
        common = words & other_words
        title_overlap = len(title & other_title) / max(1, len(title | other_title))
        overlap = len(common) / max(1, len(words | other_words))
        if same_code or (len(common) >= 2 and title_overlap >= .5) or (len(common) >= 3 and overlap >= .3):
            ranked.append((same_code, title_overlap + overlap, row))
    ranked.sort(key=lambda entry: entry[:2], reverse=True)
    scope = "do projeto" if p.get("projeto") else "do filtro geral"
    answer = f"Mantis. Comparei o chamado {number} com {checked} outros {scope}."
    if not ranked:
        return answer + " Não encontrei erros semelhantes nos chamados consultados." + partial
    answer += (" Encontrei um possível caso semelhante." if len(ranked) == 1
               else f" Encontrei {len(ranked)} possíveis casos semelhantes.")
    answer += partial
    for code, _, row in ranked[:5]:
        reason = "mesmo código" if code else "texto semelhante"
        summary = " ".join(unescape(str(row.summary or "")).split())[:100]
        answer += f" Número {row.id}, {summary} ({reason})."
    if len(ranked) > 5:
        answer += " Listei os cinco primeiros."
    return answer


def _terms(text):
    return set(re.findall(r"[a-z0-9]+", fold(text))) - {"o", "a", "um", "uma", "de", "da", "do", "dos", "das"}


def _latest_customer(call, data, p):
    customer = _terms(p.get("cliente"))
    topic = _terms(p.get("texto"))
    if not customer or not topic:
        return "Mantis. Informe o cliente e o assunto do chamado."
    projects = call("mc_projects_get_user_accessible") or []
    candidates = [x for x in projects if customer <= _terms(x.name)]
    exact = [x for x in candidates if customer == _terms(x.name)]
    candidates = exact or candidates
    if len(candidates) > 1:
        return "Mantis. Mais de um projeto corresponde ao cliente. Qual é o nome completo?"
    if not candidates:
        return "Mantis. Não encontrei o projeto desse cliente. Confira o nome cadastrado."
    project = candidates[0]
    page = max(1, int(p.get("pagina") or 1))
    size = min(50, data.get("page_size", 50))
    stop = time.monotonic() + 30
    seen = set()
    matches = []
    incomplete = True
    missing_dates = False
    for _ in range(20):
        try:
            batch = call("mc_project_get_issues", int(project.id), page, size) or []
        except Exception:
            if not seen:
                raise
            break
        before = len(seen)
        for row in batch:
            if row.id in seen:
                continue
            seen.add(row.id)
            if not topic <= _terms(f"{row.summary or ''} {row.description or ''}"):
                continue
            opened = getattr(row, "date_submitted", None)
            if not isinstance(opened, datetime):
                missing_dates = True
                continue
            matches.append((opened.astimezone(), int(row.id), row))
        if len(batch) < size:
            incomplete = False
            break
        page += 1
        if len(seen) == before or time.monotonic() >= stop:
            break
    notice = f" Resultado parcial. Continue na página {page}." if incomplete else ""
    if missing_dates:
        notice += " Há correspondências sem data de abertura confirmada."
    if not matches:
        if missing_dates:
            return "Mantis. Não pude determinar o chamado mais recente." + notice
        return f"Mantis. Não encontrei esse assunto nos {len(seen)} chamados consultados do cliente." + notice
    opened, number, row = max(matches, key=lambda entry: entry[:2])
    title = " ".join(unescape(str(row.summary or "")).split())[:160]
    return (f"Mantis. Chamado {number}, aberto em {opened:%d/%m/%Y às %H:%M}. "
            f"É o mais recente sobre o assunto entre os {len(seen)} registros verificados para o cliente."
            f"{notice} Detalhes. {_name(project)}, {title}. Estado {_name(row.status)}.")


def report(call, data, p, today=None):
    today = today or date.today()
    action = p["acao"]
    if action == "ultimo_cliente":
        return _latest_customer(call, data, p)
    if action == "semelhantes":
        return _similar(call, data, p)
    who = fold(p.get("responsavel"))
    customer = fold(p.get("cliente"))
    status = fold(p.get("status"))
    term = fold(p.get("texto"))
    if action == "responsavel" and not who:
        return "Qual é o nome ou login do responsável?"
    if action == "cliente" and not customer:
        return "Qual cliente devo pesquisar?"
    project = int(p.get("projeto") or 0)
    state_label = ""
    if action == "listar" and status:
        if status in ("novo", "novos", "10"):
            state_id, state_label = 10, "Novo"
        else:
            options = call("mc_enum_status") or []
            choice = [s for s in options if status in (fold(_name(s)), str(s.id))]
            if len(choice) != 1:
                return "Não identifiquei esse estado no Mantis. Confira o nome do status."
            state_id, state_label = int(choice[0].id), _name(choice[0])
        p = dict(p, _state_id=state_id)
        status = str(state_id)
    rows, partial = _fetch(call, data, p)
    if rows is None:
        return partial
    matches = []
    missing = 0
    people = set()
    for r in rows:
        state = int(getattr(r.status, "id", r.status) or 0)
        login = _name(r.handler)
        real = getattr(r.handler, "real_name", "") or ""
        if status and status not in (fold(_name(r.status)), str(state)):
            continue
        if action in {"ranking", "clientes", "sem_responsavel", "urgentes", "atrasados", "responsavel"} and not status and state >= 80:
            continue
        if who and who not in (fold(login), fold(real)) and who not in fold(real).split():
            continue
        if who:
            people.add(login)
        if action == "ranking" and not login:
            continue
        handler_id = r.handler if isinstance(r.handler, int) else getattr(r.handler, "id", None)
        if action == "sem_responsavel" and (login or handler_id):
            continue
        if action == "urgentes" and int(getattr(getattr(r, "priority", None), "id", 0) or 0) < 50:
            continue
        if action == "abertos_hoje" and _date(getattr(r, "date_submitted", None)) != today:
            continue
        if action == "atrasados":
            due = _date(getattr(r, "due_date", None)) or _date(_custom(r, "previsao de conclusao", "prazo"))
            if due is None:
                missing += 1
                continue
            if due >= today:
                continue
        if action == "resolvidos_mes":
            if state < 80:
                continue
            resolved = _date(getattr(r, "date_resolved", None)) or _date(
                _custom(r, "data de resolucao", "resolvido em", "data de conclusao"))
            if not resolved:
                missing += 1
                continue
            if not today.replace(day=1) <= resolved <= today:
                continue
        client = _custom(r, "cliente", "empresa", "razao social")
        project_name = _name(getattr(r, "project", None))
        text = fold(f"{r.summary} {getattr(r, 'description', '')}") if term or customer else ""
        if term and term not in text:
            continue
        if customer and customer not in fold(f"{client} {project_name} {text}"):
            continue
        matches.append((r, login, client or project_name))
    if len(people) > 1:
        return "Esse nome corresponde a mais de um responsável. Informe o login exato."
    scope = f"Projeto {project}" if project else "Mantis, somente os status incluídos no filtro geral"
    if action == "sem_responsavel" or state_label:
        count = len(matches)
        condition = f"no estado {state_label}" if state_label else "sem responsável"
        label = "um chamado" if count == 1 else f"{count} chamados"
        source = f"projeto {project}" if project else "filtro geral"
        answer = f"Mantis. Consultei {len(rows)} chamados do {source}."
        answer += (f" Encontrei {label} {condition}." if count else
                   f" Não encontrei chamados {condition} nessa consulta.")
        answer += partial
        for row, _, _ in matches[:5]:
            answer += f" Número {row.id}, {' '.join(str(row.summary or '').split())[:100]}."
        if count > 5:
            answer += " Listei os cinco primeiros."
        return answer
    if action == "resolvidos_mes" and not matches and not missing:
        return (f"{scope}. Não encontrei registros resolvidos ou fechados nessa seleção. "
                "Não consigo confirmar o total do mês pelo filtro atual." + partial)
    if action == "resolvidos_mes" and missing:
        return (f"{scope}. {len(matches)} resoluções comprovadas neste mês. "
                f"Sem data de resolução em {missing} registros resolvidos ou fechados. "
                "Não é possível confirmar o total mensal." + partial)
    answer = f"{scope}. Dos {len(rows)} chamados consultados, encontrei {len(matches)} para esse pedido." + partial
    if missing:
        answer += f" Ignorei {missing} sem prazo informado."
    if action in ("ranking", "clientes"):
        group = 1 if action == "ranking" else 2
        counts = Counter(row[group] or "Sem identificação" for row in matches)
        if group == 2:
            answer += " Na ausência de cliente, agrupei pelo projeto."
        if counts:
            answer += " " + ". ".join(f"{key}, {count}" for key, count in counts.most_common(10)) + "."
            if len(counts) > 10:
                answer += " Mostrei os dez primeiros."
    else:
        for r, login, _ in matches[:5]:
            answer += f" Número {r.id}, {' '.join(str(r.summary).split())[:100]}, {_name(r.status)}, {login or 'sem responsável'}."
        if len(matches) > 5:
            answer += " Listei os cinco primeiros."
    return answer
