from urllib.parse import quote

from plugins._servicos import abrir

PLUGIN = {
    "name": "spotify_web",
    "description": "Abra o Spotify ou pesquise música, artista, podcast ou playlist.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "busca": {"type": "STRING", "description": "Nome ou termo de pesquisa"},
        },
    },
}


def run(parameters, player=None, session_memory=None):
    busca = parameters.get("busca", "").strip()
    url = "https://open.spotify.com/"
    if busca:
        url += "search/" + quote(busca, safe="")
    return abrir(url, "Solicitei a abertura do Spotify no navegador.")
