import json
import time

import httpx
import pytest

from agora_core import calendar_google_http as google
from agora_core.calendar_google_accounts import _Session
from agora_core.calendar_store import CalendarError
from agora_core.routes_assistant import KeychainSecrets
from test_calendar_google_oauth import CLIENT, Credenciales

COLLECTION = "/calendars/prueba/events"


@pytest.mark.parametrize("extra", [(), ("https://www.googleapis.com/auth/calendar.events.readonly",)], ids=["iguales", "superconjunto"])
def test_refrescar_google_acepta_los_ambitos_requeridos(monkeypatch, extra):
    scopes = " ".join((*google.SCOPES, *extra))
    monkeypatch.setattr(google, "_send", lambda *args, **kwargs: (200, {"access_token": "simulado", "scope": scopes}))
    assert google.token(CLIENT, None, {"refresh_token": "simulado"})["scope"] == scopes


def _session(monkeypatch, responses, refresh=None):
    stored = Credenciales()
    session = _Session("a" * 32, "Prueba", CLIENT, stored)
    session.access, session.until = "acceso-inicial", time.monotonic() + 60
    stored.put(session.slot, json.dumps({"refresh_token": "refresco-ficticio"}))
    calls = []
    statuses = iter(responses)

    def handle(request):
        calls.append(request)
        if request.url.host == "oauth2.googleapis.com":
            assert request.method == "POST"
            status, data = refresh or (200, {"access_token": "acceso-nuevo", "expires_in": 3600, "scope": " ".join(google.SCOPES)})
            return httpx.Response(status, json=data)
        return httpx.Response(next(statuses), json={"id": "evento"})

    monkeypatch.setattr(google, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handle)))
    return session, calls


@pytest.mark.parametrize("method, path, headers", [
    ("POST", COLLECTION, {}),
    ("PATCH", COLLECTION + "/evento", {"etag": '"revision"'}),
])
def test_google_refresca_y_reintenta_una_vez_una_escritura_con_401(monkeypatch, method, path, headers):
    session, calls = _session(monkeypatch, [401, 200])
    assert session.request(method, path, payload={"summary": "Prueba"}, **headers)[0] == 200
    first, refresh, second = calls
    assert refresh.url.host == "oauth2.googleapis.com"
    assert first.method == second.method == method and first.url == second.url and first.content == second.content
    assert first.headers["Authorization"] == "Bearer acceso-inicial"
    assert second.headers["Authorization"] == "Bearer acceso-nuevo"
    assert first.headers.get("If-Match") == second.headers.get("If-Match") == headers.get("etag")
    assert not session.reconnect


@pytest.mark.parametrize("status", [200, 400, 403, 429, 500])
def test_el_alta_en_google_no_se_duplica_si_la_respuesta_no_fue_401(monkeypatch, status):
    session, calls = _session(monkeypatch, [status])
    assert session.request("POST", COLLECTION, payload={"summary": "Prueba"})[0] == status
    assert len(calls) == 1 and calls[0].method == "POST"


def test_dos_respuestas_401_de_google_no_fuerzan_reconectar(monkeypatch):
    session, calls = _session(monkeypatch, [401, 401])
    with pytest.raises(CalendarError, match="Vuelve a intentarlo") as error:
        session.store._request("POST", COLLECTION)
    assert not isinstance(error.value, google.Reconnect)
    assert len(calls) == 3 and not session.reconnect


@pytest.mark.parametrize("problem", ["invalid_grant", "invalid_client"])
def test_google_solo_marca_reconexion_si_el_refresco_rechaza_el_permiso(monkeypatch, problem):
    session, calls = _session(monkeypatch, [401], refresh=(400, {"error": problem}))
    with pytest.raises(CalendarError) as error:
        session.request("POST", COLLECTION)
    assert len(calls) == 2
    assert session.reconnect is (problem == "invalid_grant")
    assert isinstance(error.value, google.Reconnect) is session.reconnect


def test_el_almacen_de_sistema_borra_la_credencial_de_google(monkeypatch):
    import keyring

    saved = {}
    monkeypatch.setattr(keyring, "get_password", lambda service, account: saved.get((service, account)))
    monkeypatch.setattr(keyring, "set_password", lambda service, account, value: saved.update({(service, account): value}))
    monkeypatch.setattr(keyring, "delete_password", lambda service, account: saved.pop((service, account)))
    secrets = KeychainSecrets()
    slot = "google-calendar:" + "a" * 32
    secrets.put(slot, "valor-ficticio")
    assert secrets.get(slot) is not None
    secrets.delete(slot)
    assert secrets.get(slot) is None and not saved


@pytest.mark.parametrize("grant, reconnects", [("authorization_code", False), ("refresh_token", True)])
def test_google_distingue_ambitos_incompletos_en_el_alta_y_al_refrescar(monkeypatch, grant, reconnects):
    monkeypatch.setattr(google, "_send", lambda *args, **kwargs: (200, {"access_token": "acceso", "scope": google.SCOPES[0]}))
    with pytest.raises(CalendarError) as error:
        google.token(CLIENT, None, {"grant_type": grant})
    assert isinstance(error.value, google.Reconnect) is reconnects
    assert ("Vuelve a conectar" in str(error.value)) is reconnects
    assert reconnects or "marca todas las casillas de Google Calendar" in str(error.value)
