import unittest
from datetime import date, datetime
from types import SimpleNamespace as Obj
from unittest.mock import Mock

from plugins import mantis
from plugins._mantis_reports import report

TODAY = date(2026, 12, 15)


def issue(i, user="Ana", state=50, priority=30, **kw):
    return Obj(id=i, summary="Teste", description="Pedido", project=Obj(name="Fiscal"),
               handler=Obj(name=user, real_name=user) if user else None,
               status=Obj(id=state, name="Homologa&ccedil;&atilde;o"),
               priority=Obj(id=priority), **kw)


def field(name, value):
    return Obj(field=Obj(name=name), value=value)


class Reports(unittest.TestCase):
    def setUp(self):
        self.rows = [
            issue(1, priority=50, date_submitted=TODAY, custom_fields=[
                field("Previsão de Conclusão","14/12/2026"), field("Cliente","Pão do Sul")]),
            issue(2, user="João Silva", priority=60, due_date=TODAY),
            issue(3, user="", priority=40),
            issue(4, state=80, last_updated=TODAY),
        ]
        self.call = Mock(return_value=self.rows)
        self.data = dict(general_filter_id=12)

    def ask(self, action, **options):
        return report(self.call, self.data, dict(acao=action, **options), TODAY)

    def test_person(self):
        self.assertIn("Número 2", self.ask("responsavel", responsavel="joao"))
        self.rows.append(issue(5, user="João Pereira"))
        self.assertIn("mais de um", self.ask("responsavel", responsavel="João"))

    def test_unassigned(self):
        self.assertIn("Número 3", self.ask("sem_responsavel"))
        self.call.assert_called_once_with("mc_filter_get_issue_headers",0,12,1,200)

    def test_unassigned_after_first_250(self):
        headers = [Obj(id=i, handler=0 if i == 570 else 14, status=40, summary="Teste")
                   for i in range(1,590)]
        self.call.side_effect = [headers[:200], headers[200:400], headers[400:]]
        request = mantis.local_request("“Liste os chamados sem responsável")
        answer = report(self.call, self.data, request)
        self.assertIn("589 chamados", answer)
        self.assertIn("Número 570", answer)
        self.assertNotIn("parcial", answer)

    def test_partial_unassigned(self):
        self.call.side_effect = [[Obj(id=i, handler=1, status=30) for i in range(200)], TimeoutError()]
        answer = self.ask("sem_responsavel")
        self.assertIn("Não encontrei", answer)
        self.assertIn("parcial", answer)
        self.assertIn("página 2", answer)
        self.assertEqual(mantis.local_request("Liste os chamados sem responsável, página 2."),
                         {"acao": "sem_responsavel", "pagina": 2})

    def test_new_status_from_chat(self):
        for phrase in ("liste os chamados com estado de novo", "liste os chamdos com estado de novo",
                       "Ultron, mostre os chamados com o status “Novo” no Mantis"):
            self.assertEqual(mantis.local_request(phrase), {"acao":"listar","status":"Novo"})
        self.assertIsNone(mantis.local_request("altere o chamado 45 para o estado novo"))
        self.call.return_value = [Obj(id=9, status=10, handler=25, summary="Teste"),
                                  Obj(id=11, status=20, handler=0, summary="Outro")]
        text = self.ask("listar",status="Novo")
        self.assertIn("um chamado no estado Novo", text)
        self.assertIn("Número 9", text)
        self.assertNotIn("Número 11", text)
        self.call.assert_called_once_with("mc_filter_get_issue_headers",0,12,1,200)

    def test_similar_past_page_250(self):
        ref = issue(6587)
        ref.summary = "Erro na emissão de boletos"
        ref.description = "Erro 9321"
        wrong = issue(7000)
        wrong.summary = ref.summary
        wrong.description = "Erro 4321"
        match = issue(8000)
        match.description = "Código 9321"
        similar = issue(8001)
        similar.summary = "Emissão de boletos"
        self.call.side_effect = [ref, [issue(i) for i in range(100)],
                                 [issue(i) for i in range(100,200)],
                                 [issue(i) for i in range(200,260)] + [wrong,ref,match,similar]]
        text = self.ask("semelhantes",numero=6587)
        self.assertIn("Número 8000",text)
        self.assertIn("Número 8001",text)
        self.assertNotIn("Número 6587",text)
        self.assertNotIn("Número 7000",text)

    def test_similar_explicit_number(self):
        self.assertEqual(mantis.local_request("Liste os chamados com o mesmo erro do chamado 123"),
                         {"acao":"semelhantes","numero":123})
        self.assertIsNone(mantis.local_request("Altere os chamados com o mesmo erro"))

    def test_latest_customer(self):
        for question in ("consegue me mostrar o ultimo chmado aberto para o cliente alcantara sobre certificado digital?",
                         "liste o ultimo chamdo aberto para o cliente alcantara calcados sobre certificado digital",
                         "Qual foi o último chamado aberto para o cliente Alcântara sobre certificado digital?"):
            request = mantis.local_request(question)
            self.assertEqual(request["acao"], "ultimo_cliente")
            self.assertEqual(request["texto"], "certificado digital")
            old = issue(90, state=10, date_submitted=datetime(2026, 12, 2))
            old.summary = "Certificado digital"
            new = issue(80, state=80, date_submitted=datetime(2026, 12, 3))
            new.description = "Renovação do certificado DIGITAL"
            other = issue(100, state=10, date_submitted=datetime(2026, 12, 4))
            self.call.side_effect = [[Obj(id=123,name="Alcântara Calçados")],[old,other,new]]
            answer = report(self.call,self.data,request)
            self.assertIn("Chamado 80,", answer)
            self.call.assert_called_with("mc_project_get_issues",123,1,50)

    def test_latest_partial(self):
        self.data["page_size"]=1
        self.call.side_effect = [[Obj(id=1,name="Loja")], [issue(1)], TimeoutError()]
        answer = self.ask("ultimo_cliente",cliente="loja",texto="certificado digital")
        self.assertIn("Não encontrei", answer)
        self.assertIn("parcial", answer)

    def test_ambiguous_customer(self):
        self.call.return_value = [Obj(name="Loja Azul"), Obj(name="Loja Verde")]
        self.assertIn("nome completo", self.ask("ultimo_cliente",cliente="loja",texto="pix"))
        self.call.assert_called_once_with("mc_projects_get_user_accessible")

    def test_today(self):
        self.assertIn("encontrei 1", self.ask("abertos_hoje"))

    def test_deadlines(self):
        answer = self.ask("atrasados")
        self.assertIn("encontrei 1", answer)
        self.assertIn("Número 1", answer)
        self.assertIn("1 sem prazo", answer)

    def test_priority(self):
        self.assertIn("encontrei 2", self.ask("urgentes"))

    def test_resolution(self):
        self.assertIn("Não é possível confirmar", self.ask("resolvidos_mes"))
        self.rows[-1].custom_fields=[field("Data de resolução", "2026-12-01")]
        self.assertIn("Número 4", self.ask("resolvidos_mes"))

    def test_incompatible_saved_filter(self):
        self.data.clear()
        self.call.return_value = [Obj(id=17, name="Geral", project_id=0,
            filter_string='s:10:"handler_id";a:1:{i:0;i:0;}s:11:"show_status";a:2:{i:0;i:10;i:1;i:50;}')]
        self.assertIn("exclui resolvidos", self.ask("resolvidos_mes"))
        self.call.assert_called_once_with("mc_filter_get", 0)

    def test_ranking(self):
        self.rows.append(issue(5))
        self.assertIn("Ana, 2. João Silva, 1", self.ask("ranking"))

    def test_customer(self):
        self.assertIn("Número 1",self.ask("cliente",cliente="pao do sul"))
        self.assertIn("Pão do Sul",self.ask("clientes"))
        self.call.side_effect = [[Obj(id=50, name="Homologa&ccedil;&atilde;o")], self.rows[:3]]
        self.assertIn("Encontrei 3 chamados no estado Homologação",self.ask("listar",projeto=15,status="homologacao"))
        self.call.assert_called_with("mc_project_get_issue_headers",15,1,200)

    def test_paging(self):
        self.data["page_size"]=2
        self.call.side_effect=[self.rows[:2], self.rows[1:3], self.rows[3:]]
        self.assertIn("Dos 4",self.ask("listar"))

    def test_partial(self):
        self.data["page_size"]=2
        self.call.side_effect=[self.rows[:2], TimeoutError()]
        self.assertIn("parcial",self.ask("listar"))

    def test_voice(self):
        for phrase,action in [
            ("Ultron, quantos chamados o João tem pendentes?", "responsavel"),
            ("Quais chamados foram abertos hoje em todos os projetos?", "abertos_hoje"),
            ("Liste os chamados sem responsável no Mantis", "sem_responsavel"),
            ("Mostre o ranking de chamados por responsável", "ranking"),
            ("Quais clientes possuem chamados aguardando atendimento?", "clientes"),
            ("Liste os chamados do cliente ABC no Mantis", "cliente"),
            ("Meus chamados no Mantis", "meus")]:
            self.assertEqual(mantis.local_request(phrase)["acao"],action)
        self.assertIsNone(mantis.local_request("Altere os chamados do cliente ABC"))
