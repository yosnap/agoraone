"""Google is simulated over HTTPX. Only the OAuth callback opens a real loopback socket."""
import base64
import hashlib
import json
import time
from contextlib import closing
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from agora_core import calendar_google_http, calendar_google_oauth, calendar_store, window_links
from agora_core.app import OWNER_HEADER, SECRET_HEADER, create_app
from agora_core.db import DB_NAME, connect
from agora_core.keystore import MemoryStore
from agora_core.settings import Settings

HEADERS = {SECRET_HEADER: "a" * 64, OWNER_HEADER: "b" * 64}
CLIENT = "cliente-de-prueba.apps.googleusercontent.com"
CONFIG = {"label": "Personal", "clientId": CLIENT, "clientSecret": "secreto-ficticio"}
PREFIX = "/calendar/google"


class Credenciales:
    def __init__(self):
        self.saved = {}
        self.deleted = []

    def get(self, name):
        return self.saved.get(name)

    def put(self, name, value):
        if value is None:
            self.saved.pop(name, None)
        else:
            self.saved[name] = value

    def delete(self, name):
        self.deleted.append(name)
        self.saved.pop(name, None)


class GoogleDePrueba:
    def __init__(self):
        self.browser = []
        self.requests = []
        self.refresh_denied = set()
        self.refresh_scopes = {}
        self.expiry = 1
        self.calendar = self.calendar_list

    def request(self, request):
        self.requests.append(request)
        assert request.method != "DELETE"
        assert request.url.scheme == "https"
        if request.url.host == "oauth2.googleapis.com":
            assert request.method == "POST" and request.url.path == "/token"
            body = {key: items[0] for key, items in parse_qs(request.content.decode()).items()}
            assert body["client_id"] == CLIENT
            account = body.get("code") if body["grant_type"] == "authorization_code" else body["refresh_token"].removeprefix("refresco-")
            if body["grant_type"] == "refresh_token" and account in self.refresh_denied:
                return httpx.Response(400, json={"error": "invalid_grant"})
            scopes = self.refresh_scopes.get(account, calendar_google_http.SCOPES) if "refresh_token" in body else calendar_google_http.SCOPES
            return httpx.Response(200, json={"access_token": f"acceso-{account}", "refresh_token": f"refresco-{account}",
                                            "expires_in": self.expiry, "scope": " ".join(scopes)})
        assert request.url.host == "www.googleapis.com"
        bearer = request.headers["Authorization"]
        assert bearer.startswith("Bearer acceso-")
        return self.calendar(request, bearer.removeprefix("Bearer acceso-"))

    @staticmethod
    def calendar_list(request, account):
        assert request.method == "GET" and request.url.path == "/calendar/v3/users/me/calendarList"
        return httpx.Response(200, json={"items": [{"id": f"{account}@example.test", "accessRole": "owner",
                                                  "summary": account, "primary": True}]})

    def open(self, url):
        self.browser.append(url)
        return True


@pytest.fixture
def escenario_google(tmp_path, monkeypatch):
    fake = GoogleDePrueba()
    secrets = Credenciales()
    settings = Settings(HEADERS[SECRET_HEADER], tmp_path / "data")
    monkeypatch.setattr(calendar_google_http, "_client", lambda: httpx.Client(transport=httpx.MockTransport(fake.request)))
    monkeypatch.setattr(window_links, "open_in_browser", fake.open)
    monkeypatch.setattr(calendar_store, "default_store", lambda: calendar_store.FakeStore(status="unavailable"))
    app = create_app(settings, MemoryStore(), scheduler=False, embedder=None, secrets=secrets)
    try:
        with TestClient(app, base_url=f"http://{settings.authority}") as client:
            yield client, fake, secrets, settings
    finally:
        calendar_store.use(None)


def iniciar(client, fake, config=CONFIG):
    response = client.post(PREFIX + "/connect", json=config, headers=HEADERS)
    assert response.status_code == 202, response.text
    url = urlsplit(fake.browser[-1])
    assert (url.scheme, url.netloc, url.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    auth = {key: values[0] for key, values in parse_qs(url.query).items()}
    return response.json()["id"], auth


def esperar(client, flow_id):
    until = time.monotonic() + 6
    while time.monotonic() < until:
        response = client.get(f"{PREFIX}/connect/{flow_id}", headers=HEADERS)
        assert response.status_code == 200
        if response.json()["state"] != "waiting":
            return response.json()
        time.sleep(0.02)
    pytest.fail("No terminó el flujo")


def callback(auth, **params):
    redirect = urlsplit(auth["redirect_uri"])
    assert redirect.hostname == "127.0.0.1" and redirect.port > 0 and redirect.path == calendar_google_oauth.CALLBACK
    with httpx.Client(trust_env=False, timeout=1) as browser:
        return browser.get(auth["redirect_uri"], params={"state": auth["state"], **params})


def conectar(client, fake, code, config=CONFIG):
    flow_id, auth = iniciar(client, fake, config)
    assert callback(auth, code=code).status_code == 200
    completed = esperar(client, flow_id)
    assert completed["state"] == "connected", completed
    return next(row for row in client.get(PREFIX + "/accounts", headers=HEADERS).json()["accounts"] if row["label"] == config["label"])


def test_google_oauth_solo_acepta_el_estado_del_flujo_y_guarda_el_secreto_en_el_almacen(escenario_google):
    client, fake, secrets, settings = escenario_google
    assert client.get(PREFIX + "/accounts").status_code == 401
    assert client.post(PREFIX + "/connect", json=CONFIG, headers={SECRET_HEADER: HEADERS[SECRET_HEADER]}).status_code == 422
    flow_id, auth = iniciar(client, fake)
    assert auth["scope"].split() == list(calendar_google_http.SCOPES)
    assert auth["access_type"] == "offline" and auth["code_challenge_method"] == "S256"
    assert "client_secret" not in auth
    assert client.get(f"{PREFIX}/connect/{flow_id}", headers={**HEADERS, OWNER_HEADER: "c" * 64}).status_code == 404
    assert callback(auth, state="otro", code="no-autorizado").status_code == 400
    assert fake.requests == []
    assert callback(auth, code="cuenta-a").status_code == 200
    assert esperar(client, flow_id)["state"] == "connected"
    with pytest.raises((httpx.ConnectError, httpx.ConnectTimeout)):
        callback(auth, code="cuenta-a")
    exchange = parse_qs(fake.requests[0].content.decode())
    verifier = exchange["code_verifier"][0]
    assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=") == auth["code_challenge"]
    assert exchange["redirect_uri"] == [auth["redirect_uri"]]
    assert exchange["client_secret"] == [CONFIG["clientSecret"]]
    response = client.get(PREFIX + "/accounts", headers=HEADERS)
    account = response.json()["accounts"][0]
    assert account["state"] == "connected" and account["label"] == "Personal"
    assert json.loads(secrets.saved[f"google-calendar:{account['id']}"]) == {"refresh_token": "refresco-cuenta-a", "client_secret": CONFIG["clientSecret"]}
    with closing(connect(settings.data_dir / DB_NAME)) as db:
        persisted = "\n".join(db.iterdump())
    for private in (CONFIG["clientSecret"], "refresco-cuenta-a", "acceso-cuenta-a", verifier, auth["state"]):
        assert private not in response.text and private not in persisted
        assert all(private not in log.read_text(encoding="utf-8") for log in (settings.data_dir / "logs").glob("*.log"))


def test_google_oauth_cancela_el_permiso_denegado_y_cierra_el_puerto(escenario_google):
    client, fake, secrets, _ = escenario_google
    flow_id, auth = iniciar(client, fake)
    assert callback(auth, error="access_denied").status_code == 200
    assert esperar(client, flow_id)["state"] == "denied"
    with pytest.raises((httpx.ConnectError, httpx.ConnectTimeout)):
        callback(auth, code="sin-permiso")
    assert not secrets.saved and not fake.requests


def test_google_oauth_caduca_y_cierra_el_puerto(escenario_google, monkeypatch):
    client, fake, secrets, _ = escenario_google
    monkeypatch.setattr(calendar_google_oauth, "LIFETIME", 0.1)
    flow_id, auth = iniciar(client, fake)
    assert esperar(client, flow_id)["state"] == "expired"
    with pytest.raises((httpx.ConnectError, httpx.ConnectTimeout)):
        callback(auth, code="fuera-de-plazo")
    assert not secrets.saved and not fake.requests


def test_reconectar_google_con_otra_cuenta_no_sustituye_la_credencial(escenario_google):
    client, fake, secrets, _ = escenario_google
    account = conectar(client, fake, "cuenta-a")
    from_before = dict(secrets.saved)
    flow_id, auth = iniciar(client, fake, {**CONFIG, "accountId": account["id"]})
    assert callback(auth, code="cuenta-b").status_code == 200
    wrong = esperar(client, flow_id)
    assert wrong["state"] == "error" and "misma cuenta" in wrong["message"]
    assert secrets.saved == from_before
    reconnect = conectar(client, fake, "cuenta-a", {**CONFIG, "accountId": account["id"]})
    assert reconnect["id"] == account["id"]
