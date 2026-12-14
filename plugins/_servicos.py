import webbrowser


def abrir(url, resposta):
    try:
        if webbrowser.open_new_tab(url):
            return resposta
    except OSError:
        pass
    return "Não consegui abrir o navegador padrão."

