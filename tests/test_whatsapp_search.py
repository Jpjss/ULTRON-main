import unittest
from pathlib import Path
from playwright.sync_api import sync_playwright


class Search(unittest.TestCase):
    def test_lookup(self):
        with sync_playwright() as pw:
            exe = Path(pw.chromium.executable_path)
            if not exe.exists():
                exe = next((Path.home() / "AppData/Local/ms-playwright").glob("chromium-*/chrome-win64/chrome.exe"), None)
            if not exe:
                self.skipTest("Chromium indisponível")
            browser = pw.chromium.launch(executable_path=str(exe), headless=True)
            page = browser.new_page()
            page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<body></body>"))
            page.goto("https://web.whatsapp.com/")
            page.evaluate("window.chrome.runtime={id:'fixture',onMessage:{addListener:fn=>window.listener=fn}}")
            page.add_script_tag(path=str(Path(__file__).resolve().parents[1]/"integrations/whatsapp/content.js"))
            for field, rows, expected in [
                ("",1,"ready"), ("",2,"ambiguous"),
                ('<input type="search" value="outra">',0,"search_busy"),
                ('<input type="search" aria-label="Pesquisar">',0,"ready"),
                ('<div contenteditable="true" role="searchbox"></div>',0,"ready"),
                ("",0,"search_missing")
            ]:
                with self.subTest(field=field,rows=rows):
                    result = page.evaluate("""([field, count]) => {
                        document.body.innerHTML = '<div id="side">'+field+'<div id="pane-side"></div></div><div id="main"></div>';
                        const list=document.querySelector('#pane-side');
                        const display = n => list.innerHTML = '<span title="Faculdade">Faculdade</span>'.repeat(n);
                        display(count);
                        list.onclick = () => document.querySelector('#main').innerHTML =
                            '<header><span title="Faculdade"></span></header><footer><div contenteditable="true"></div></footer>';
                        document.querySelector('#side').oninput = () => display(1);
                        return new Promise(resolve => window.listener({receiver:'Faculdade', message:'',submit:false,expires:Date.now()+15000},{id:'fixture'},resolve));
                    }""", [field,rows])
                    self.assertEqual(result,expected)
                    if expected=="search_busy":
                        self.assertEqual(page.input_value("input"),"outra")
            for marker, expected in [('data-icon="default-group"', "group_ready"),
                                     ('aria-label="Dados do grupo"', "group_ready"),
                                     ('aria-label="Dados do contato"', "group_unverified")]:
                with self.subTest(marker=marker):
                    result = page.evaluate("""marker => {
                        document.body.innerHTML = '<div id="pane-side"><div role="row"><span dir="auto">Faculdade</span></div></div>'
                            + '<div id="main"><header><span dir="auto">Faculdade</span><button '+marker+'></button></header></div>';
                        return new Promise(resolve => window.listener({receiver:'grupo: Faculdade',
                            message:'',submit:false,expires:Date.now()+15000},{id:'fixture'},resolve));
                    }""", marker)
                    self.assertEqual(result,expected)
            for title, expected in [("Faculdade","group_ready"),("Outra turma","header")]:
                with self.subTest(title=title):
                    result = page.evaluate("""title => {
                        document.body.innerHTML = '<div id="pane-side"><div role="row"><div role="gridcell"><span title="Faculdade">Faculdade</span></div></div></div><div id="main"></div>';
                        const cell = document.querySelector('[role=gridcell]');
                        cell.onpointerdown = e => {
                            if (e.target !== cell || e.buttons !== 1) return;
                            document.querySelector("#main").innerHTML =
                                '<header><button aria-label="Dados do grupo"><span title="Foto">Foto</span></button>'
                                + '<div dir="auto">\\u200e'+title+'</div><span title="Faculdade">Faculdade</span></header>';
                        };
                        return new Promise(resolve => window.listener({receiver:'grupo: Faculdade',
                            message:'',submit:false,expires:Date.now()+15000},{id:'fixture'},resolve));
                    }""", title)
                    self.assertEqual(result,expected)
            for responds, expected in [(True, "group_ready"), (False, "unchanged")]:
                with self.subTest(responds=responds):
                    result = page.evaluate("""responds => {
                        document.body.innerHTML = '<div id="pane-side"><div role="row"><div role="gridcell"><span title="Faculdade 🎓">Faculdade</span></div></div></div>'
                            + '<div id="main"><header><span dir="auto">Outro grupo</span></header></div>';
                        if (responds) document.querySelector('#pane-side span').onmousedown = () => {
                            document.querySelector('#main header').innerHTML =
                                '<button aria-label="Dados do grupo"><span dir="ltr">Faculdade <img alt="🎓"></span></button>';
                        };
                        return new Promise(resolve => window.listener({receiver:'grupo: Faculdade',
                            message:'',submit:false,expires:Date.now()+15000},{id:'fixture'},resolve));
                    }""", responds)
                    self.assertEqual(result,expected)
            browser.close()
