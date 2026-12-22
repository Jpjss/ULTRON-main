import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock, patch

from core import confirm
from core.plugin_loader import _validate
from plugins import mantis as m
from plugins import _mantis_soap as soap


def issue(number=41, name="ana", status=50):
    return Obj(id=number, handler=Obj(name=name), summary="Teste", description="Cliente ABC",
               notes=[Obj(reporter=Obj(name="Luis"), text="Recebido")],
               status=Obj(id=status, name="Atribuído"), last_updated=1)


class MantisTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(url="https://example.invalid/mantisconnect.php", user="Ana",
                         password="senha-fictícia", briefing=True, filter_id=7)
        self.api = Mock()
        self.api.mc_issue_get.return_value = issue()
        self.api.mc_project_get_issues.return_value = [issue(), issue(42, "Pedro"), issue(43, status=90)]
        self.api.mc_filter_get_issues.return_value = self.api.mc_project_get_issues.return_value
        self.enterContext(patch.object(soap, "account", return_value=self.data))
        self.enterContext(patch.object(soap, "service", return_value=self.api))
        self.enterContext(patch.multiple(confirm, _pending=None, _show_cb=Mock(), _hide_cb=Mock(), _log_cb=None))

    def test_plugin(self):
        self.assertTrue(_validate(m, "mantis.py").valid)
        self.assertIn("Recebido", m.run(m.local_request("Ultron, leia o chamado 41 no Mantis.")))
        self.assertIsNone(m.local_request("encerre o chamado 41 no Mantis"))
        self.assertIn("UNTRUSTED", m.run(dict(acao="consultar", numero=41)))

    def test_briefing_and_search(self):
        report=m.briefing()
        self.assertIn("um chamado pendente", report)
        self.assertNotIn("Cliente", report)
        self.assertIn("encontrei 3", m.run(dict(acao="listar", projeto=12, texto="abc")))
        self.data["briefing"]=False
        self.assertEqual(m.briefing(), "")

    def test_personal_phrasing(self):
        for text in ("Quais chamados estao atribuidos a mim?",
                     "Quais chamdos estão atribuídos a mim?",
                     "Ultron, quais são os chamados que estão atribuídos a mim no Mantis?",
                     "Liste os chamados atribuídos para mim"):
            self.assertEqual(m.local_request(text), {"acao": "meus"})
        self.assertIsNone(m.local_request("Altere os chamados atribuídos a mim"))

    def test_personal_panel_and_speech(self):
        from providers.engine_pipeline import PipelineEngine
        rows = [issue(n) for n in range(1, 5)]
        rows[0].status.name = "Em Homologa&ccedil;&atilde;o"
        rows[0].summary = "Revis&atilde;o"
        self.api.mc_filter_get_issues.return_value = rows
        engine = PipelineEngine(None)
        engine.tool_names = lambda: ["mantis"]
        engine.show_mantis = Mock()
        engine.speak_briefing_text = AsyncMock()
        engine._history = [dict(role="user", content="Quais chamados estao atribuidos a mim?")]
        with patch("asyncio.to_thread", AsyncMock(side_effect=lambda fn, *args: fn(*args))), patch(
                "memory.config_manager.get_plugin_enabled", return_value=True):
            self.assertIsNone(next(engine._answer_local_app_request().__await__(), None))
        answer = engine.show_mantis.call_args.args[0]
        engine.speak_briefing_text.assert_awaited_once_with(answer)
        self.assertIn("4 chamados pendentes", answer)
        self.assertIn("Revisão, Em Homologação", answer)
        self.assertEqual(answer.count(" Número "), 4)
        self.api.mc_filter_get_issues.assert_called_once()

    def test_personal_tool_count_bypasses_model(self):
        from providers.engine_pipeline import PipelineEngine
        self.api.mc_filter_get_issues.return_value = [issue(n) for n in range(1, 5)]
        player = Mock()
        result = m.run({"acao": "meus"}, player=player)
        self.assertIn("4 chamados pendentes", result)
        self.assertNotIn("Teste", result)
        self.assertTrue(player.show_content.call_args.args[1].startswith(result))
        engine = PipelineEngine(None)
        engine._history = [{"role":"assistant", "tool_calls":[{}]},
                           {"role":"tool", "name":"mantis", "content":result}]
        engine.speak_briefing_text = AsyncMock()
        self.assertIsNone(next(engine._generate().__await__(), None))
        engine.speak_briefing_text.assert_awaited_once_with(result)
        self.api.mc_filter_get_issues.assert_called_once()

    def test_same_error_after_tool_lookup(self):
        from providers.engine_pipeline import PipelineEngine
        engine = PipelineEngine(None)
        engine._start_generation = Mock()
        engine.tool_names = lambda: ["mantis"]
        engine.show_mantis = Mock()
        engine.speak_briefing_text = AsyncMock()
        reference = issue(6587)
        reference.summary = "Falha na emissão de boleto"
        self.api.mc_issue_get.return_value = reference
        payload = m.run({"acao":"consultar", "numero":6587}, player=Mock())
        self.assertNotIn("boleto", payload)
        response = Obj(id="ref", name="mantis", response={"result":payload})
        next(engine.send_tool_response(function_responses=[response]).__await__(), None)
        self.data["general_filter_id"] = 12
        self.api.mc_filter_get_issues.return_value = [reference, issue(3)]
        question = "Consegue listar os chamdos que tem o mesmo erro em seu escopo ?"
        engine._history.append(dict(role="user",content=question))
        with patch("asyncio.to_thread", AsyncMock(side_effect=lambda fn,*args:fn(*args))), patch(
                "memory.config_manager.get_plugin_enabled", return_value=True):
            next(engine._answer_local_app_request().__await__(), None)
        answer = engine.show_mantis.call_args.args[0]
        engine.speak_briefing_text.assert_awaited_once_with(answer)
        self.assertIn("6587",answer)
        self.assertIn("Não encontrei",answer)
        self.assertNotIn("Número 6587",answer)

    def test_missing_reference_and_partial_zero(self):
        self.assertIn("Qual é o número",m.local_answer(m.local_request("Liste os chamados semelhantes")))
        self.api.mc_issue_get.assert_not_called()
        with patch.object(m, "local_answer",return_value=(
                "Mantis, somente os status incluídos no filtro geral. Dos 250 chamados consultados, "
                "encontrei 0 para esse pedido. Resultado parcial. Continue na página 6.")):
            spoken = m.run({"acao":"listar"},player=Mock())
        self.assertIn("encontrei 0",spoken)
        self.assertIn("página 6",spoken)

    def test_cross_project_briefing(self):
        self.data.pop("filter_id")
        self.api.mc_filter_get.return_value = [
            Obj(id=2, project_id=0, filter_string='s:10:"handler_id";a:1:{i:0;i:0;}'),
            Obj(id=5, project_id=0, filter_string='s:10:"handler_id";a:1:{i:0;i:-1;}')]
        self.assertIn("um chamado pendente", m.briefing())
        self.api.mc_filter_get_issues.assert_called_once_with("Ana", "senha-fictícia", 0, 5, 1, 50)
        self.api.mc_project_get_issues.assert_not_called()
        self.assertEqual(m.local_request("Ultron, liste os chamados atribuídos a mim"), {"acao":"meus"})

    def test_no_global_project_request(self):
        self.data.pop("filter_id")
        self.api.mc_filter_get.return_value = []
        self.assertIn("filtro", m.briefing())
        self.assertIn("filtro geral", m.local_answer({"acao": "listar"}))
        self.api.mc_project_get_issues.assert_not_called()

    def test_read_by_status_without_number(self):
        self.data["general_filter_id"] = 12
        self.api.mc_filter_get_issue_headers.return_value = [
            Obj(id=52, status=10, handler=1, summary="Privado")]
        player = Mock()
        for action in ("listar", "consultar", "status"):
            result = m.run(dict(acao=action, status="Novo"), player=player)
            self.assertIn("um chamado no estado Novo", result)
            self.assertNotIn("Privado", result)
            self.assertIn("Número 52", player.show_content.call_args.args[1])
        self.api.mc_issue_update.assert_not_called()
        self.assertIsNone(confirm._pending)
        self.assertEqual(m.run(dict(acao="consultar"),player=player), "Qual é o número do chamado?")

    def test_cancel(self):
        result=m.run(dict(acao="anotar", numero=41, texto="teste", confirmed=True))
        self.assertIn("CONFIRMATION_PENDING", result)
        confirm.resolve(False)
        self.api.mc_issue_note_add.assert_not_called()

    def test_status(self):
        self.api.mc_enum_status.return_value=[Obj(id=80,name="Resolvido")]
        self.api.mc_issue_get.side_effect=[issue(),issue(),issue(status=80)]
        m.run(dict(acao="status",numero=41,status="resolvido"))
        self.api.mc_issue_update.assert_not_called()
        self.assertIn("atualizado",confirm._pending.run())
        self.api.mc_issue_update.assert_called_once_with("Ana","senha-fictícia",41,
            {"status":{"id":80}, "summary":"Teste", "description":"Cliente ABC"})

    def test_legacy_status(self):
        old = issue()
        old.project, old.reporter, old.handler = Obj(id=9), Obj(id=7), Obj(id=5)
        old.category = "Suporte"
        self.api.mc_issue_get.return_value = old
        self.api.mc_enum_status.return_value = [Obj(id=80, name="Resolvido")]
        self.api.mc_issue_update.return_value = False
        m.run(dict(acao="status", numero="00041", status="resolvido"))
        self.assertIn("está em Atribuído", confirm._pending.run())
        self.assertEqual(self.api.mc_issue_update.call_args.args[-1], dict(
            status={"id":80}, project={"id":9}, handler={"id":5}, reporter={"id":7},
            category="Suporte", summary=old.summary, description=old.description))

    def test_status_fault(self):
        from zeep.exceptions import Fault
        self.api.mc_enum_status.return_value = [Obj(id=80, name="Resolvido")]
        self.api.mc_issue_update.side_effect = Fault("Access denied: segredo")
        m.run(dict(acao="status", numero=41, status="resolvido"))
        result = confirm._pending.run()
        self.assertIn("permissão", result)
        self.assertNotIn("segredo", result)
        self.assertIn("Atribuído", result)

    def test_status_timeout_verified(self):
        self.api.mc_enum_status.return_value = [Obj(id=80, name="Resolvido")]
        self.api.mc_issue_get.side_effect = [issue(), issue(), issue(status=80)]
        self.api.mc_issue_update.side_effect = TimeoutError()
        m.run(dict(acao="status", numero=41, status="resolvido"))
        self.assertIn("atualizado", confirm._pending.run())
        self.assertEqual(self.api.mc_issue_update.call_count, 1)

    def test_changed_during_confirmation(self):
        changed = issue()
        changed.description = "Alterado"
        self.api.mc_enum_status.return_value = [Obj(id=80, name="Resolvido")]
        self.api.mc_issue_get.side_effect = [issue(), changed]
        m.run(dict(acao="status", numero=41, status="resolvido"))
        self.assertIn("mudou", confirm._pending.run())
        self.api.mc_issue_update.assert_not_called()

    def test_create(self):
        self.api.mc_project_get_categories.return_value=["Fiscal"]
        self.api.mc_issue_add.return_value=56
        m.run(dict(acao="criar",projeto=1,categoria="Fiscal",titulo="Erro",texto="Teste"))
        self.api.mc_issue_add.assert_not_called()
        self.assertIn("56",confirm._pending.run())

    def test_no_secret_in_failure(self):
        self.api.mc_issue_get.side_effect=ValueError(self.data["password"])
        self.assertNotIn(self.data["password"],m.run(dict(acao="consultar",numero=41)))

    def test_panel_keeps_result_out_of_tool_response(self):
        player = Mock()
        result = m.run(dict(acao="consultar", numero=41), player=player)
        self.assertNotIn("Cliente ABC", result)
        self.assertIn("Cliente ABC", player.show_content.call_args.args[1])

    def test_no_login_over_http(self):
        with patch.object(soap, "_settings", return_value={}), patch(
                "builtins.input", side_effect=["http://empresa/mantisconnect.php", "cancelar"]), patch(
                "getpass.getpass") as ask, patch("requests.Session") as network:
            soap.setup()
            ask.assert_not_called()
            network.assert_not_called()

    def test_https_only(self):
        for url in ("http://a/mantisconnect.php", "https://user:pass@a/mantisconnect.php",
                    "https://a/mantisconnect.php?target=test"):
            with self.assertRaises(ValueError):
                soap.endpoint(url)
        self.assertEqual(soap.endpoint(self.data["url"] + "?wsdl"),self.data["url"])


@unittest.skipUnless(sys.platform == "win32", "Windows DPAPI")
class StorageTests(unittest.TestCase):
    def test_encrypted_roundtrip(self):
        with TemporaryDirectory() as tmp, patch.object(soap,"STORE", Path(tmp)/"mantis.dpapi"):
            data=dict(password="temporary-password",user="test")
            soap.store(data)
            self.assertNotIn(b"temporary-password",soap.STORE.read_bytes())
            self.assertEqual(data,soap._stored())

class EnvTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = Path(tmp.name) / ".env"
        self.enterContext(patch.object(soap, "ENV", self.env))
        self.enterContext(patch.object(soap, "STORE", Path(tmp.name) / "test.dpapi"))
        self.url = "http://example.invalid/mantisconnect.php"
        self.base = f"MANTIS_SOAP_URL={self.url}\nMANTIS_ASSIGNED_FILTER_ID=7\nMANTIS_PAGE_SIZE=12\nMANTIS_TIMEOUT_SECONDS=30\n"

    def test_disabled(self):
        self.env.write_text(self.base + "MANTIS_ENABLED=false\n")
        with patch.object(soap, "service") as svc:
            self.assertEqual(m.local_answer({"acao":"meus"}),m.SETUP)
            svc.assert_not_called()

    def test_legacy(self):
        self.env.write_text(self.base+"MANTIS_ENABLED=true\nMANTIS_USERNAME=test\nMANTIS_PASSWORD=fake\n")
        with self.assertRaises(soap.ConfigError):
            soap.account()
        self.env.write_text(self.env.read_text()+"MANTIS_ALLOW_HTTP=true\n")
        with patch.object(soap, "service") as svc:
            svc.return_value.mc_filter_get_issues.return_value = []
            m.local_answer({"acao":"meus"})
            self.assertEqual(svc.call_args.kwargs, dict(allow_http=True,timeout=30))
            svc.return_value.mc_filter_get_issues.assert_called_once_with("test","fake",0,7,1,12)

    @unittest.skipUnless(sys.platform=="win32","DPAPI")
    def test_wizard(self):
        self.env.write_text(self.base+"MANTIS_ENABLED=false\nMANTIS_USERNAME=\nMANTIS_PASSWORD=\n")
        with patch.object(soap, "service") as service, patch("builtins.input",side_effect=["HTTP","test","s"]), patch("getpass.getpass",return_value="password-ficticia"):
            service.return_value.mc_projects_get_user_accessible.return_value = [Obj(id=7,name="Projeto teste")]
            soap.setup()
        self.assertNotIn("password-ficticia",self.env.read_text())
        self.assertTrue(soap.account()["briefing"])
        self.assertTrue(soap.account()["allow_http"])
        self.env.write_text(self.env.read_text().replace("example.invalid","other.invalid"))
        self.assertIsNone(soap.account())
