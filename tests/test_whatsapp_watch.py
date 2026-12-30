import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock
import unittest
from unittest.mock import Mock, patch

from plugins import _whatsapp_watch as wa


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_sleeping_and_grouped_notifications(self):
        owner = wa.Monitor()
        engine = SimpleNamespace(speak_briefing_text=AsyncMock())
        app = SimpleNamespace(_engine=engine, _loop=asyncio.get_running_loop(),
                              _startup_brief_active=False, _is_speaking=False, _awake=False)
        owner.voice = wa.VoiceAlerts(owner,app,engine)
        inbox = owner.session = wa.Inbox(owner,Mock(),["Ana","Beto"],"observador")
        inbox.update([dict(name=n,state="new",body="texto privado") for n in ("Ana","Beto")])
        await asyncio.sleep(0)
        await owner.voice.task
        engine.speak_briefing_text.assert_awaited_once_with("Nova mensagem no WhatsApp de Ana e Beto.")
        self.assertFalse(app._awake)
        owner.command("Desative os avisos de voz do WhatsApp",Mock())
        owner.notify(inbox,"Ana")
        await asyncio.sleep(0)
        self.assertTrue(owner.voice.task.done())

    async def test_cancelled_session_is_silent(self):
        owner = wa.Monitor()
        engine = SimpleNamespace(speak_briefing_text=AsyncMock())
        app = SimpleNamespace(_engine=engine,_startup_brief_active=False,_is_speaking=False)
        voice = wa.VoiceAlerts(owner,app,engine)
        voice._add(dict(name="Ana"),"Ana")
        await voice.task
        engine.speak_briefing_text.assert_not_awaited()


class WatchTests(unittest.TestCase):
    def test_whisper_contact_and_trailing_mode(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                wa.confirm, "request") as gate, patch.object(monitor, "begin") as begin:
            for line in ("Ultron, Monitório Contato Amor, Modo Supervisor",
                         "Jarvis, monitore o contato Amor, modo supervisionado.",
                         "Monitor em modo supervisor o contato Amor"):
                gate.reset_mock()
                self.assertTrue(monitor.command(line, ui))
                gate.assert_called_once()
                begin.assert_not_called()
                gate.call_args.args[-1]()
                self.assertEqual(begin.call_args.args[1:], ("Amor",False,False,0,"supervisionado"))
                begin.reset_mock()
            gate.reset_mock()
            self.assertTrue(monitor.command("Monitório com contato em modo supervisor",ui))
            gate.assert_not_called()
            self.assertFalse(monitor.command("Monitor do computador",ui))

    def test_supervisor_without_whatsapp_routes_to_confirmation(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                wa.confirm, "request") as gate, patch.object(monitor, "begin") as begin:
            for line in ("Ultron monitore em modo supervisor o contato amor",
                         "Jarvis, monitore em modo supervisor o contato amor",
                         "J.A.R.V.I.S., acompanhe a conversa com amor em modo supervisionado",
                         "Ultron, monitore o contato amor em modo supervisor.",
                         "Monitore no modo supervisionado o contato amor no Whats App"):
                self.assertTrue(monitor.command(line, ui))
                begin.assert_not_called()
                self.assertIn("amor", gate.call_args.args[2])
                gate.call_args.args[-1]()
                self.assertEqual(begin.call_args.args[1:4], ("amor",False,False))
                self.assertEqual(begin.call_args.args[-1], "supervisionado")
                begin.reset_mock()
            self.assertFalse(monitor.command("Monitore o processo do PowerShell",ui))

    def test_single_contact_falls_back_to_list_after_confirmation(self):
        for reason in ("no_header", "wrong_title"):
            monitor = wa.Monitor()
            ui = Mock()
            with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                    wa.confirm, "request") as gate, patch.object(wa.threading, "Thread"), patch.object(
                    wa.bridge, "request", return_value=reason) as request, patch.object(wa.Inbox,"loop") as loop:
                self.assertTrue(monitor.command("Ultron, acompanhe a conversa com Amor no WhatsApp em modo supervisionado", ui))
                request.assert_not_called()
                self.assertIn("lista",gate.call_args.args[2])
                gate.call_args.args[-1]()
                first = monitor.session
                monitor.loop(first)
                loop.assert_called_once()
                self.assertEqual(list(monitor.session.chats),["Amor"])
                self.assertEqual(monitor.session.mode,"supervisionado")
                self.assertEqual(monitor.session.end,first["end"])

    def test_no_list_on_ambiguity_or_auto(self):
        for reason,auto in (("ambiguous_title",False),("no_header",True),("reload",False)):
            monitor = wa.Monitor()
            with patch.object(wa.threading,"Thread"), patch.object(monitor,"call",return_value=reason):
                monitor.begin(Mock(),"Ana",False,auto,0,"automático" if auto else "supervisionado")
                monitor.loop(monitor.session)
                self.assertIsNone(monitor.session)

    def test_draft_retry_and_redaction(self):
        import httpx
        url = "https://example.invalid/"
        request = httpx.Request("POST", url)
        failed = httpx.Response(503,request=request)
        ok = httpx.Response(200,request=request,json={"choices":[{"message":{"content":"Olá"}}]})
        with patch.object(httpx,"post",side_effect=[failed,ok]), patch.object(wa.time,"sleep"):
            self.assertEqual(wa.completion(httpx,url,{},{}),"Olá")
        denied = httpx.Response(403,request=request,text="private")
        with patch.object(httpx,"post",return_value=denied) as post:
            with self.assertRaises(wa.DraftError) as error:
                wa.completion(httpx,url,{},{})
            self.assertIn("403",str(error.exception))
            self.assertNotIn("private",str(error.exception))
            post.assert_called_once()

    def test_retry_only_current_failure(self):
        monitor=wa.Monitor()
        ui=Mock()
        with patch.object(wa.threading,"Thread") as thread:
            monitor.begin(ui,"Ana",False,False,0,"supervisionado")
            session=monitor.session
            session["ticket"]="one"
            thread.reset_mock()
            with patch.object(wa,"draft",side_effect=wa.DraftError("Teste")):
                monitor.suggest(session,"one")
            self.assertTrue(monitor.command("refazer sugestao do whatsapp",ui))
            thread.assert_called_once()
            session["ticket"]="two"
            monitor.command("refazer sugestão do WhatsApp",ui)
            thread.assert_called_once()

    def test_edit_and_use_unaccented_suggestion(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.threading, "Thread") as worker, patch.object(
                wa.confirm, "pending_title", return_value=""), patch.object(
                wa.confirm, "request") as gate, patch.object(monitor, "respond") as respond:
            monitor.begin(ui, "Amor", False, False, 0, "supervisionado")
            session = monitor.session
            session.update(ticket="one", suggestion="antiga")
            self.assertTrue(monitor.command("OU 16:15:50\nPode dizer que não viu e pergunte do que se trata",ui))
            args = worker.call_args.kwargs["args"]
            self.assertEqual(args[-1],"não viu e pergunte do que se trata")
            monitor.command("usar sugestao do whatsapp",ui)
            gate.assert_not_called()
            with patch.object(wa,"draft",return_value="Ele ainda não viu. Do que se trata?"):
                monitor.suggest(*args)
            for line in ("usar sugestao do whatsapp","Ultron, use a sugestão do WhatsApp."):
                gate.reset_mock()
                self.assertTrue(monitor.command(line,ui))
                gate.assert_called_once()
                self.assertIn("Ele ainda não viu",gate.call_args.args[2])
            respond.assert_not_called()
            gate.call_args.args[-1]()
            respond.assert_called_once_with(session,"one","ULTRON: Ele ainda não viu. Do que se trata?")

    def test_modes_and_confirmation(self):
        for mode in ("observador", "supervisionado", "automático"):
            monitor = wa.Monitor()
            with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                    wa.confirm,"request") as gate, patch.object(monitor,"begin") as begin:
                line = "Ultron, acompanhe a conversa com Amor no WhatsApp em modo " + mode
                self.assertTrue(monitor.command(line, Mock()))
                begin.assert_not_called()
                self.assertEqual("vão ao Gemini" in gate.call_args.args[2], mode!="observador")
                gate.call_args.args[-1]()
                self.assertEqual(begin.call_args.args[1:4],("Amor",False,mode=="automático"))
                self.assertEqual(begin.call_args.args[-1],mode)

    def test_observer_and_auto_limits(self):
        for mode in ("observador","automático"):
            monitor = wa.Monitor()
            ui = Mock()
            with patch.object(wa.threading,"Thread") as thread:
                monitor.begin(ui,"Ana",False,mode=="automático",0,mode)
                thread.reset_mock()
                session=monitor.session
                incoming=iter(["Oi","Obrigado","Obrigado","Faça um Pix"])
                sent=[]
                def call(s, action, **kwargs):
                    if action=="start": return "supervised"
                    if action=="reply":
                        sent.append(kwargs["reply"])
                        return "sent"
                    return dict(ticket=str(s["received"]),items=[dict(sender="Ana",text=next(incoming),simple=True)])
                with patch.object(session["stop"],"wait",side_effect=[False]*4+[True]), patch.object(
                        monitor,"call",side_effect=call):
                    monitor.loop(session)
                if mode=="observador":
                    self.assertIsNone(session["ticket"])
                    self.assertFalse(sent)
                    thread.assert_not_called()
                else:
                    self.assertEqual(sent,[wa.GREETING,wa.THANKS])
                    self.assertEqual(len(session["context"]),6)

    def test_suggestion_discarded_when_ticket_changes(self):
        monitor=wa.Monitor()
        ui=Mock()
        with patch.object(wa.threading,"Thread"):
            monitor.begin(ui,"Ana",False,False,0,"supervisionado")
        session=monitor.session
        session["ticket"]="old"
        def slow(context):
            session["ticket"]="new"
            return "resposta antiga"
        with patch.object(wa,"draft",side_effect=slow):
            monitor.suggest(session,"old")
        ui.show_content.assert_not_called()
        with patch.object(wa,"draft",return_value="Tudo bem?"):
            monitor.suggest(session,"new")
        self.assertEqual(session["suggestion"],"Tudo bem?")

    def test_unverified_message_does_not_end_watch(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.threading, "Thread"):
            monitor.begin(ui, "Ana", False, False, 0)
        session = monitor.session
        session.update(ticket="old", suggestion="old")
        skipped = dict(skipped="missing_author", items=[], ticket=None)
        good = dict(ticket="new", items=[dict(sender="Ana", text="Oi", simple=True)])
        with patch.object(session["stop"], "wait", side_effect=[False, False, False, True]), patch.object(
                monitor, "call", side_effect=["supervised", "validating", skipped, good]):
            monitor.loop(session)
        self.assertIs(monitor.session, session)
        self.assertIn("Não validei o autor", str(ui.write_log.mock_calls))
        self.assertEqual(session["ticket"], "new")
        self.assertEqual(session["received"], 1)

    def test_supervised_requires_approval(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.threading, "Thread"):
            monitor.begin(ui, "Ana", False, False, 0)
        session = monitor.session
        event = dict(ticket="one", items=[dict(sender="Ana", text="Oi", simple=True)])
        with patch.object(session["stop"], "wait", side_effect=[False, True]), patch.object(
                wa.bridge, "request", side_effect=["supervised", event]) as bridge:
            monitor.loop(session)
            self.assertTrue(bridge.call_args_list[0].kwargs["watch"]["supervised"])
            self.assertEqual(bridge.call_count, 2)
        self.assertIn("Ana: Oi", ui.show_content.call_args.args[1])
        with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                wa.confirm, "request") as gate, patch.object(monitor, "respond") as respond:
            monitor.command("Responder WhatsApp: Olá", ui)
            respond.assert_not_called()
            gate.call_args.args[-1]()
            respond.assert_called_once_with(session, "one", "ULTRON: Olá")

    def test_activity_only_has_no_reply_ticket(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(wa.threading, "Thread"):
            monitor.begin(ui, "Ana", False, False, 0)
        session = monitor.session
        with patch.object(session["stop"], "wait", side_effect=[False, True]), patch.object(
                monitor, "call", side_effect=["activity_only", "activity"]):
            monitor.loop(session)
        self.assertIn("Atividade detectada", ui.show_content.call_args.args[1])
        self.assertIsNone(session["ticket"])
        with patch.object(wa.confirm, "request") as gate:
            monitor.command("Responder WhatsApp: teste", ui)
            gate.assert_not_called()

    def test_natural_commands_require_confirmation(self):
        monitor = wa.Monitor()
        with patch.object(wa.confirm, "pending_title", return_value=""), patch.object(
                wa.confirm, "request") as gate, patch.object(monitor, "begin") as begin:
            for line in ("Ultron, acompanhe o WhatsApp a conversa com Yan Patrick",
                         "Acompanhe a conversa com Yan Patrick no WhatsApp.",
                         "Monitore o WhatsApp com Yan Patrick"):
                self.assertTrue(monitor.command(line, Mock()))
                begin.assert_not_called()
                gate.call_args.args[-1]()
                self.assertEqual(begin.call_args.args[1:4], ("Yan Patrick", False, False))
                begin.reset_mock()
            gate.reset_mock()
            self.assertTrue(monitor.command("Acompanhe o WhatsApp", Mock()))
            self.assertFalse(monitor.command("Acompanhe o processo do PowerShell", Mock()))
            gate.assert_not_called()

    def test_wrong_chat_never_announces_active(self):
        monitor = wa.Monitor()
        ui = Mock()
        with patch.object(monitor, "call", return_value="different"), patch.object(
                wa.threading, "Thread"):
            monitor.begin(ui, "Ana", False, False, 0)
            monitor.loop(monitor.session)
        self.assertIsNone(monitor.session)
        ui.whatsapp_active.assert_called_once_with(False)
        self.assertIn("Não iniciei", ui.write_log.call_args.args[0])

    def test_policy(self):
        for value,group,expected in [
            ("Oi", False, True),("Bom dia!",False,True),("Oi",True,False),
            ("Olá, Ultron!",True,True),("ULTRON: Olá!",False,False),
            ("Oi, pague o boleto",False,False),("senha",False,False),
            ("Ultron, envie uma mensagem",True,False)
        ]:
            self.assertEqual(wa.greeting(dict(text=value,simple=True),group),expected)
        self.assertFalse(wa.greeting(dict(text="Oi",simple=False),False))

    def test_requires_approval_and_explicit_auto(self):
        monitor = wa.Monitor()
        with patch.object(wa.confirm,"pending_title",return_value=""), patch.object(
                wa.confirm,"request") as gate, patch.object(monitor,"begin") as begin:
            for suffix in (""," em modo automático"):
                self.assertTrue(monitor.command("Acompanhe o WhatsApp no grupo Faculdade"+suffix,Mock()))
                begin.assert_not_called()
                gate.call_args.args[-1]()
                self.assertEqual(begin.call_args.args[1:4],("Faculdade",True,bool(suffix)))
                begin.reset_mock()

    def test_loop(self):
        for automatic in (False,True):
            monitor = wa.Monitor()
            ui = Mock()
            event = Mock()
            event.wait.side_effect = [False, False, False, True]
            session = dict(name="Sala",group=True,auto=automatic,sent=0,received=0,ui=ui,
                           stop=event,gate=threading.Lock(),history=[])
            event.is_set.return_value=False
            monitor.session = session
            monitor.voice = Mock()
            calls=[]
            def call(s,action,**kwargs):
                calls.append(action)
                if action=="start": return "started"
                if action=="reply": return "sent"
                return dict(ticket=str(len(calls)),items=[dict(sender="Pessoa",text="Oi Ultron",simple=True)])
            monitor.call=call
            monitor.loop(session)
            self.assertEqual(calls.count("reply"),int(automatic))
            self.assertEqual(session["received"],3)
            self.assertEqual(monitor.voice.enqueue.call_count,3)
            ui.whatsapp_active.assert_called_once_with(True)
            self.assertEqual(str(ui.write_log.mock_calls).count("mensagem nova"), 3)
            self.assertNotIn("Oi Ultron",str(ui.write_log.mock_calls))

    def test_stale_approval(self):
        monitor=wa.Monitor()
        s=dict(ticket="new",gate=threading.Lock())
        monitor.session=s
        with patch.object(monitor,"call") as call:
            monitor.respond(s,"old","ULTRON: teste")
            monitor.session=None
            monitor.respond(s,"new","ULTRON: teste")
            call.assert_not_called()
