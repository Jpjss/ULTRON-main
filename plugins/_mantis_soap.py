"""MantisConnect configuration and transport. HTTP requires an explicit local opt-in."""
import io
import json
from pathlib import Path
from urllib.parse import urlsplit

STORE = Path(__file__).resolve().parents[1] / "config" / "mantis.dpapi"


ENV = STORE.parents[1] / ".env"


class ConfigError(ValueError):
    pass


def _settings():
    if not ENV.is_file():
        return {}
    from dotenv import dotenv_values
    return {k: v or "" for k, v in dotenv_values(ENV, interpolate=False, encoding="utf-8-sig").items()
            if k.startswith("MANTIS_")}


def _number(values, key, default, maximum):
    try:
        number = int(values.get(key, default))
        if 1 <= number <= maximum:
            return number
    except ValueError:
        pass
    raise ConfigError(f"Defina {key} entre 1 e {maximum} no arquivo .env.")


def endpoint(raw, *, allow_http=False):
    url = raw.strip().removesuffix("?wsdl")
    parts = urlsplit(url)
    if parts.scheme == "http" and not allow_http:
        raise ConfigError("HTTP desativado. Prefira HTTPS ou configure o acesso no CONFIGURAR_MANTIS.bat.")
    if (parts.scheme not in ("https", "http") or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or "\\" in url or any(c.isspace() for c in url)
            or not parts.path.endswith("/mantisconnect.php")):
        raise ValueError("Informe o endereço HTTPS completo de mantisconnect.php.")
    return url


def _stored():
    if not STORE.is_file():
        return None
    import win32crypt
    raw = win32crypt.CryptUnprotectData(STORE.read_bytes(), None, None, None, 1)[1]
    return json.loads(raw)


def account():
    values = _settings()
    if not values:
        return _stored()
    if values.get("MANTIS_ENABLED", "false").lower() != "true":
        return None
    url = values.get("MANTIS_SOAP_URL", "").strip().removesuffix("?wsdl")
    user = values.get("MANTIS_USERNAME", "").strip()
    password = values.get("MANTIS_PASSWORD", "")
    saved = {}
    if not password:
        saved = _stored() or {}
        if saved.get("url") != url or (user and saved.get("user") != user):
            return None
        user, password = saved["user"], saved["password"]
    if not user:
        return None
    allow_http = values.get("MANTIS_ALLOW_HTTP", "").lower() == "true" or saved.get("allow_http", False)
    return dict(url=endpoint(url, allow_http=allow_http), user=user, password=password,
                briefing=values.get("MANTIS_BRIEFING", str(saved.get("briefing", False))).lower() == "true",
                general_filter_id=_number(values, "MANTIS_GENERAL_FILTER_ID", 1, 2147483647)
                if values.get("MANTIS_GENERAL_FILTER_ID") else None,
                filter_id=_number(values, "MANTIS_ASSIGNED_FILTER_ID", 1, 2147483647)
                if values.get("MANTIS_ASSIGNED_FILTER_ID") else None,
                allow_http=allow_http, timeout=_number(values, "MANTIS_TIMEOUT_SECONDS", 30, 120),
                page_size=_number(values, "MANTIS_PAGE_SIZE", 50, 200))


def store(data):
    import win32crypt
    raw = json.dumps(data).encode("utf-8")
    encrypted = win32crypt.CryptProtectData(raw, "ULTRON Mantis", None, None, None, 1)
    STORE.parent.mkdir(exist_ok=True)
    temp = STORE.with_suffix(".dpapi.tmp")
    temp.write_bytes(encrypted)
    temp.replace(STORE)


# Legacy MantisConnect needs the SOAP array schema. Resolve it in memory, never
# fetch links or local files named in a remote WSDL.
_ARRAY = b"""<schema xmlns="http://www.w3.org/2001/XMLSchema"
 targetNamespace="http://schemas.xmlsoap.org/soap/encoding/">
 <complexType name="Array"><sequence><any minOccurs="0" maxOccurs="unbounded"/>
 </sequence></complexType><attribute name="arrayType" type="string"/></schema>"""


def service(url, session, *, allow_http=False, timeout=30):
    from zeep import Client, Settings
    from zeep.transports import Transport

    url = endpoint(url, allow_http=allow_http)

    class RestrictedTransport(Transport):
        def load(self, address):
            if address in ("http://schemas.xmlsoap.org/soap/encoding/",
                           "https://schemas.xmlsoap.org/soap/encoding/"):
                return _ARRAY
            raise ValueError("Referência externa no WSDL.")

        def post(self, address, message, headers):
            if address != url:
                raise ValueError("Destino SOAP diferente do configurado.")
            response = session.post(url, data=message, headers=headers, timeout=timeout,
                                    verify=True, allow_redirects=False)
            if 300 <= response.status_code < 400:
                raise ValueError("Redirecionamento bloqueado.")
            return response

    session.trust_env = False
    with session.get(url + "?wsdl", timeout=timeout, verify=True,
                     allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            raise ValueError("WSDL indisponível.")
        buf = io.BytesIO()
        for block in response.iter_content(65536):
            buf.write(block)
            if buf.tell() > 2_000_000:
                raise ValueError("WSDL inválido.")
    buf.seek(0)
    client = Client(buf, transport=RestrictedTransport(session=session),
                    settings=Settings(forbid_dtd=True, forbid_entities=True,
                                      forbid_external=False, xsd_ignore_sequence_order=True))
    # Ignore advertised soap:address (often HTTP behind a TLS reverse proxy).
    return client.create_service("{http://futureware.biz/mantisconnect}MantisConnectBinding", url)


def setup():
    import getpass
    import requests
    import warnings
    warnings.simplefilter("error", getpass.GetPassWarning)
    values = _settings()
    if values.get("MANTIS_PASSWORD"):
        raise ConfigError("Para usar o configurador, deixe MANTIS_PASSWORD vazio no .env.")
    raw = values.get("MANTIS_SOAP_URL") or input("URL do MantisConnect (mantisconnect.php ou ?wsdl): ")
    allow_http = False
    if urlsplit(raw).scheme == "http":
        raw = endpoint(raw, allow_http=True)
        print(f"Atenção! {raw} usa HTTP. A senha e os chamados trafegam sem criptografia.")
        if input("Para aceitar esse risco e continuar, digite HTTP: ").strip() != "HTTP":
            print("Cancelado. Não enviei dados.")
            return
        allow_http = True
    url = endpoint(raw, allow_http=allow_http)
    with requests.Session() as session:
        api = service(url, session, allow_http=allow_http,
                      timeout=_number(values, "MANTIS_TIMEOUT_SECONDS", 30, 120))
        user = values.get("MANTIS_USERNAME", "").strip() or input("Usuário do Mantis: ").strip()
        password = getpass.getpass("Senha do Mantis (oculta): ")
        if not user or not password:
            raise ValueError("Login incompleto.")
        api.mc_projects_get_user_accessible(user, password)
    briefing = input("Incluir contagem de chamados no briefing? [s/N] ").strip().lower() in ("s", "sim")
    store(dict(url=url, user=user, password=password, briefing=briefing, allow_http=allow_http))
    if values:
        from dotenv import set_key
        set_key(str(ENV), "MANTIS_SOAP_URL", url, quote_mode="never")
        set_key(str(ENV), "MANTIS_ENABLED", "true", quote_mode="never")
        set_key(str(ENV), "MANTIS_BRIEFING", str(briefing).lower(), quote_mode="never")
    print("Login validado e salvo com criptografia do usuário do Windows.")


if __name__ == "__main__":
    try:
        setup()
    except ConfigError as exc:
        print(exc)
        raise SystemExit(1)
    except Exception as exc:
        print(f"Configuração interrompida ({type(exc).__name__}). Confira o endereço, WSDL e acesso SOAP com a equipe de TI.")
        raise SystemExit(1)
