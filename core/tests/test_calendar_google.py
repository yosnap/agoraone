import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from agora_core import calendar_google_accounts, calendar_google_http, calendar_store
from agora_core.brain_tools import Toolbox
from agora_core.calendar_google_accounts import GoogleAccounts
from agora_core.calendar_google_store import _payload
from agora_core.db import DB_NAME, connect
from agora_core.search import VectorCache
from test_calendar import at
from test_calendar_google_oauth import CLIENT, CONFIG, HEADERS, PREFIX, callback, conectar, escenario_google, esperar, iniciar  # noqa: F401 - shared fixture

SHARED = "mismo-calendario@example.test"
INSTANCE = "serie_20261202T090000Z"
BASE = "/calendar/v3/calendars/"


class Calendarios:
    def __init__(self):
        soon = datetime.now().astimezone() + timedelta(minutes=5)
        self.items = {account: {"id": INSTANCE, "summary": f"Título de {account}", "location": f"Lugar de {account}",
                                "start": {"dateTime": soon.isoformat()}, "end": {"dateTime": (soon + timedelta(hours=1)).isoformat()},
                                "organizer": {"self": True, "email": f"{account}@example.test"},
                                "etag": '"primera"', "recurringEventId": "serie", "description": "Notas previas",
                                "hangoutLink": "https://meet.google.com/abc-defg-hij",
                                "attendees": [{"email": "invitado@example.test", "responseStatus": "accepted"}]}
                      for account in ("cuenta-a", "cuenta-b")}
        self.writes = []
        self.race = False
        self.write_error = None

    def __call__(self, request, account):
        path, method = request.url.path, request.method
        if path.endswith("/calendarList"):
            assert method == "GET"
            if request.url.params.get("pageToken") == "p2":
                return httpx.Response(200, json={"items": [{"id": SHARED, "accessRole": "writer", "summary": "Compartido"}]})
            return httpx.Response(200, json={"nextPageToken": "p2", "items": [
                {"id": f"{account}@example.test", "primary": True, "accessRole": "owner", "summary": account},
                {"id": "festivos@example.test", "accessRole": "reader", "summary": "Festivos"},
            ]})
        calendar, tail = path.removeprefix(BASE).split("/events", 1)
        assert calendar in (SHARED, f"{account}@example.test", "festivos@example.test")
        if method == "POST":
            assert tail == "" and calendar != "festivos@example.test"
            self.writes.append((account, request))
            return httpx.Response(200, json={"id": "nuevo"})
        if method == "PATCH":
            assert tail == "/" + INSTANCE and calendar == SHARED
            assert request.headers["If-Match"] == self.items[account]["etag"]
            self.writes.append((account, request))
            if self.race:
                return httpx.Response(412, json={"error": {"message": "conditionNotMet"}})
            if self.write_error:
                status, reason = self.write_error
                return httpx.Response(status, json={"error": {"message": "dato privado de prueba", "errors": [{"reason": reason}]}})
            payload = json.loads(request.content)
            for name in ("start", "end"):
                merged = {**self.items[account][name], **payload[name]}
                payload[name] = {key: value for key, value in merged.items() if value is not None}
                if {"date", "dateTime"} <= payload[name].keys():
                    return httpx.Response(400, json={"error": {"message": "fecha y hora incompatibles"}})
            self.items[account].update({**payload, "etag": '"segunda"'})
            return httpx.Response(200, json=self.items[account])
        assert method == "GET" and calendar in (SHARED, f"{account}@example.test", "festivos@example.test")
        if tail:
            assert tail == "/" + INSTANCE and calendar == SHARED
            return httpx.Response(200, json=self.items[account])
        assert request.url.params["singleEvents"] == "true" and request.url.params["showDeleted"] == "false"
        assert request.url.params.get("timeMin") and request.url.params.get("timeMax")
        if calendar != SHARED:
            return httpx.Response(200, json={"items": []})
        if request.url.params.get("pageToken") == "eventos-2":
            return httpx.Response(200, json={"items": [self.items[account]]})
        return httpx.Response(200, json={"items": [{"id": "cancelado", "status": "cancelled"}], "nextPageToken": "eventos-2"})


def _request(client, method, url, **kwargs):
    return client.request(method, url, headers=HEADERS, **kwargs)


def _shared(client):
    response = _request(client, "GET", "/calendar/calendars")
    assert response.status_code == 200 and not response.json()["problem"]
    return {row["account"]: row["id"] for row in response.json()["calendars"] if row["title"] == "Compartido"}


def _day(client):
    first = datetime.now().astimezone().date()
    return _request(client, "GET", "/calendar/agenda", params={"from": first, "to": first + timedelta(days=1)}).json()


def test_google_aisla_lecturas_escrituras_ajustes_y_olvido_entre_cuentas(escenario_google):
    client, fake, secrets, settings = escenario_google
    google = fake.calendar = Calendarios()
    a = conectar(client, fake, "cuenta-a")
    b = conectar(client, fake, "cuenta-b", {**CONFIG, "label": "Trabajo", "clientSecret": None})
    status = _request(client, "GET", "/calendar/status").json()
    assert status == {"events": "granted", "reminders": "unavailable", "nativeEvents": "unavailable", "googleAccounts": 2, "googleReconnect": False}
    calendars = _shared(client)
    assert calendars["Personal"] != calendars["Trabajo"]
    events = {e["calendarId"]: e for e in _day(client)["events"]}
    a_event, b_event = (events[calendars[label]]["id"] for label in ("Personal", "Trabajo"))
    assert a_event != b_event
    assert events[calendars["Trabajo"]]["title"] == "Título de cuenta-b"
    assert _request(client, "GET", "/calendar/event", params={"id": a_event}).json()["title"] == "Título de cuenta-a"
    assert _request(client, "GET", "/calendar/event", params={"id": "google:" + "0" * 32 + ":" + a_event.split(":", 2)[2]}).status_code == 404

    created = {"title": "Cita de prueba", "allDay": True, "start": at(8), "end": at(8)}
    assert _request(client, "POST", "/calendar/events", json=created).status_code == 422
    assert _request(client, "POST", "/calendar/reminders", json={"title": "Recordar"}).status_code == 409
    assert not google.writes
    assert _request(client, "POST", "/calendar/events", json={**created, "calendarId": calendars["Trabajo"]}).status_code == 201
    name, write = google.writes[-1]
    dates = json.loads(write.content)
    assert name == "cuenta-b" and write.url.path == BASE + SHARED + "/events"
    assert (datetime.fromisoformat(dates["end"]["date"]) - datetime.fromisoformat(dates["start"]["date"])).days == 1

    detail = _request(client, "GET", "/calendar/event", params={"id": a_event}).json()
    assert detail["editable"] and detail["recurring"] and detail["links"][0]["meeting"] == "Google Meet"
    change = {"id": a_event, "revision": detail["revision"], "title": "Instancia cambiada", "allDay": True, "start": at(20), "end": at(20)}
    google.race = True
    assert _request(client, "PUT", "/calendar/event", json=change).status_code == 409
    with closing(connect(settings.data_dir / DB_NAME)) as db:
        assert db.execute("SELECT applied FROM calendar_change").fetchone()[0] == 0
    google.race = False
    changed = _request(client, "PUT", "/calendar/event", json=change)
    assert changed.status_code == 200 and changed.json()["id"] == a_event
    name, write = google.writes[-1]
    assert name == "cuenta-a" and write.url.path == BASE + SHARED + "/events/" + INSTANCE
    assert write.url.params["sendUpdates"] == "all"
    assert set(json.loads(write.content)) == {"summary", "start", "end", "location", "description"}
    assert google.items["cuenta-b"]["summary"] == "Título de cuenta-b"
    assert _request(client, "PUT", "/calendar/event", json=change).status_code == 409
    assert _request(client, "PUT", "/calendar/calendars/" + calendars["Personal"], json={"confidentiality": "private"}).status_code == 200
    written = _request(client, "GET", "/calendar/calendars").json()["calendars"]
    assert {row["confidentiality"] for row in written if row["id"] == calendars["Trabajo"]} == {"normal"}

    n = len(fake.requests)
    assert _request(client, "POST", f"{PREFIX}/accounts/{a['id']}/forget", json={}).json() == {"ok": True}
    assert len(fake.requests) == n and set(secrets.saved) == {f"google-calendar:{b['id']}"}
    assert secrets.deleted == [f"google-calendar:{a['id']}"]
    assert _request(client, "GET", "/calendar/event", params={"id": a_event}).status_code == 404
    assert _request(client, "GET", "/calendar/event", params={"id": b_event}).json()["title"] == "Título de cuenta-b"
    assert _request(client, "DELETE", "/calendar/event", params={"id": b_event}).status_code == 405
    with pytest.raises(calendar_store.CalendarError, match="no permitida"):
        calendar_google_http.calendar("DELETE", f"/calendars/{SHARED}/events/{INSTANCE}", "ficticio")
    assert all(request.method != "DELETE" for request in fake.requests)


@pytest.mark.parametrize("all_day", [False, True], ids=["de-dia-completo-a-con-hora", "de-con-hora-a-dia-completo"])
def test_google_cambia_el_tipo_de_fecha_al_editar_un_evento(escenario_google, all_day):
    client, fake, _, _ = escenario_google
    google = fake.calendar = Calendarios()
    if not all_day:
        day = datetime.now().astimezone().date()
        google.items["cuenta-a"].update(start={"date": day.isoformat()}, end={"date": (day + timedelta(days=1)).isoformat()})
    conectar(client, fake, "cuenta-a")
    event = _day(client)["events"][0]
    saved = _request(client, "GET", "/calendar/event", params={"id": event["id"]}).json()
    assert saved["allDay"] is not all_day

    start, end = at(16), at(20)
    change = {"id": saved["id"], "revision": saved["revision"], "title": saved["title"],
              "start": start, "end": end, "allDay": all_day, "location": "Sala de prueba", "notes": "Notas editadas"}
    response = _request(client, "PUT", "/calendar/event", json=change)
    assert response.status_code == 200, response.json()

    item = google.items["cuenta-a"]
    if all_day:
        first = datetime.fromisoformat(start).astimezone().date()
        assert item["start"] == {"date": first.isoformat()}
        assert item["end"] == {"date": (first + timedelta(days=1)).isoformat()}
    else:
        for field, stamp in (("start", start), ("end", end)):
            moment = datetime.fromisoformat(item[field]["dateTime"])
            assert moment.utcoffset() is not None and moment == datetime.fromisoformat(stamp)
            assert "date" not in item[field]
    assert item["location"] == "Sala de prueba" and item["description"] == "Notas editadas"


def test_google_crea_un_evento_con_hora_y_desplazamiento_de_zona(escenario_google):
    client, fake, _, _ = escenario_google
    google = fake.calendar = Calendarios()
    conectar(client, fake, "cuenta-a")
    start, end = "2026-12-04T16:00:00+01:00", "2026-12-04T20:00:00+01:00"
    created = {"calendarId": _shared(client)["Personal"], "title": "Cita con hora", "start": start, "end": end,
               "allDay": False, "overlapOk": True}
    response = _request(client, "POST", "/calendar/events", json=created)
    assert response.status_code == 201
    _, request = google.writes[-1]
    payload = json.loads(request.content)
    for field, stamp in (("start", start), ("end", end)):
        assert set(payload[field]) == {"dateTime"}
        moment = datetime.fromisoformat(payload[field]["dateTime"])
        assert moment.utcoffset() is not None and moment == datetime.fromisoformat(stamp)


@pytest.mark.parametrize(("status", "reason", "message"), [
    (400, "badRequest", "datos no válidos"),
    (403, "forbidden", "permiso"),
    (403, "rateLimitExceeded", "límite de consultas"),
], ids=["datos-invalidos", "sin-permiso", "limite-de-consultas"])
def test_google_explica_el_rechazo_sin_exponer_el_cuerpo(escenario_google, status, reason, message):
    client, fake, _, _ = escenario_google
    google = fake.calendar = Calendarios()
    conectar(client, fake, "cuenta-a")
    event = _day(client)["events"][0]
    saved = _request(client, "GET", "/calendar/event", params={"id": event["id"]}).json()
    google.write_error = (status, reason)
    response = _request(client, "PUT", "/calendar/event", json={"id": saved["id"], "revision": saved["revision"],
                        "title": "Cambio de prueba", "start": at(16), "end": at(20)})
    assert response.status_code == 422
    assert message in response.json()["error"]
    assert "dato privado de prueba" not in response.text


def test_watson_y_avisos_externos_omiten_google_privado_local_y_oculto(escenario_google):
    client, fake, _, settings = escenario_google
    fake.calendar = Calendarios()
    conectar(client, fake, "cuenta-a")
    conectar(client, fake, "cuenta-b", {**CONFIG, "label": "Trabajo"})
    calendars = _shared(client)

    @contextmanager
    def database():
        with closing(connect(settings.data_dir / DB_NAME)) as db:
            yield db

    toolbox = Toolbox(database, None, VectorCache())
    for level, hidden in (("private", False), ("local_only", False), ("normal", True)):
        assert _request(client, "PUT", "/calendar/calendars/" + calendars["Personal"],
                        json={"confidentiality": level, "hidden": hidden}).status_code == 200
        agenda = asyncio.run(toolbox.call("consultar_agenda", {"cuando": "semana"}))
        summary = asyncio.run(toolbox.call("resumen_del_dia", {}))
        for result in (agenda, summary):
            assert "Título de cuenta-a" not in result and "Lugar de cuenta-a" not in result
            assert "Título de cuenta-b" in result
        assert any(row["title"] == "Título de cuenta-a" for row in _day(client)["events"]) is not hidden


def test_google_permiso_revocado_en_una_cuenta_no_impide_leer_la_otra(escenario_google):
    client, fake, _, _ = escenario_google
    fake.calendar = Calendarios()
    conectar(client, fake, "cuenta-a")
    conectar(client, fake, "cuenta-b", {**CONFIG, "label": "Trabajo"})
    fake.refresh_denied.add("cuenta-a")
    agenda = _day(client)
    assert [row["title"] for row in agenda["events"]] == ["Título de cuenta-b"]
    assert "Vuelve a conectar" in agenda["problem"]
    accounts = _request(client, "GET", PREFIX + "/accounts").json()["accounts"]
    assert {a["label"]: a["state"] for a in accounts} == {"Personal": "reconnect", "Trabajo": "connected"}
    assert _request(client, "GET", "/calendar/status").json()["googleAccounts"] == 1
    assert "Vuelve a conectar" in _day(client)["problem"]


@pytest.mark.parametrize("reason", ["sin_secreto", "permiso_revocado", "ambito_retirado"])
def test_google_ofrece_reconectar_si_no_queda_ninguna_cuenta_activa(escenario_google, monkeypatch, reason):
    client, fake, secrets, _ = escenario_google
    monkeypatch.setattr(calendar_google_accounts, "SECRET_CACHE_SECONDS", 0)  # el borrado ocurre fuera de AgoraOne
    fake.calendar = Calendarios()
    account = conectar(client, fake, "cuenta-a")
    if reason == "sin_secreto":
        secrets.delete(f"google-calendar:{account['id']}")
    elif reason == "permiso_revocado":
        fake.refresh_denied.add("cuenta-a")
        _day(client)
    else:
        fake.refresh_scopes["cuenta-a"] = calendar_google_http.SCOPES[:1]
        _day(client)

    status = _request(client, "GET", "/calendar/status").json()
    assert status["events"] == "unavailable" and status["googleAccounts"] == 0 and status["googleReconnect"]
    assert "Vuelve a conectar" in _day(client)["problem"]
    assert _day(client)["unavailable"] is False
    assert _request(client, "GET", PREFIX + "/accounts").json()["accounts"][0]["state"] == "reconnect"
    reminder = _request(client, "POST", "/calendar/reminders", json={"title": "Prueba"})
    assert reminder.status_code == 409 and "Recordatorios" in reminder.json()["error"]
    assert "Google" not in reminder.json()["error"]


@pytest.mark.parametrize("forget", [False, True], ids=["reconectar", "olvidar-durante-la-reconexion"])
def test_sondear_google_no_espera_a_la_lectura_que_bloquea_la_cuenta(escenario_google, monkeypatch, forget):
    client, fake, secrets, _ = escenario_google
    google = Calendarios()
    fake.calendar = google
    account = conectar(client, fake, "cuenta-a")
    reading, saving, release = threading.Event(), threading.Event(), threading.Event()
    original_save = GoogleAccounts.save

    def slow_calendar(request, account_code):
        if "/events" in request.url.path and not reading.is_set():
            reading.set()
            assert release.wait(10)
        return google(request, account_code)

    def watch_save(self, *args, **kwargs):
        saving.set()
        return original_save(self, *args, **kwargs)

    fake.calendar = slow_calendar
    monkeypatch.setattr(GoogleAccounts, "save", watch_save)
    with ThreadPoolExecutor(max_workers=4) as threads:
        pending_read = threads.submit(_day, client)
        try:
            assert reading.wait(3)
            flow, auth = iniciar(client, fake, {**CONFIG, "accountId": account["id"]})
            assert callback(auth, code="cuenta-a").status_code == 200 and saving.wait(3)
            poll = threads.submit(_request, client, "GET", PREFIX + "/connect/" + flow)
            assert poll.result(timeout=2).json()["state"] == "waiting"
            if forget:
                deletion = threads.submit(_request, client, "POST", f"{PREFIX}/accounts/{account['id']}/forget", json={})
                until_forgotten = threads.submit(esperar, client, flow)
                assert until_forgotten.result(timeout=2)["state"] == "error"
                assert not deletion.done(), "el borrado aún espera a la lectura"
        finally:
            release.set()
        pending_read.result(timeout=5)
        if forget:
            assert deletion.result(timeout=5).json() == {"ok": True}
            assert not secrets.saved
            assert _request(client, "GET", PREFIX + "/accounts").json()["accounts"] == []
        else:
            assert esperar(client, flow)["state"] == "connected"


def test_google_guarda_fechas_de_dia_entero_segun_europa_madrid():
    class FechaEnMadrid(datetime):
        def astimezone(self, tz=None):
            return super().astimezone(tz or ZoneInfo("Europe/Madrid"))

    start = FechaEnMadrid(2026, 12, 3, 23, tzinfo=UTC)
    end = FechaEnMadrid(2026, 12, 5, 23, tzinfo=UTC)
    payload = _payload("Prueba", start, end, True, None, None)
    assert payload["start"] == {"date": "2026-12-04"}
    assert payload["end"] == {"date": "2026-12-06"}


def test_una_revision_de_google_no_autoriza_un_evento_identico_de_otra_cuenta(escenario_google):
    client, fake, _, _ = escenario_google
    google = fake.calendar = Calendarios()
    google.items["cuenta-b"] = {**google.items["cuenta-a"], "organizer": {"self": True, "email": "cuenta-b@example.test"}}
    conectar(client, fake, "cuenta-a")
    conectar(client, fake, "cuenta-b", {**CONFIG, "label": "Trabajo"})
    items = _day(client)["events"]
    first, second = (_request(client, "GET", "/calendar/event", params={"id": item["id"]}).json() for item in items)
    assert first["editable"] and second["editable"]
    assert first["revision"] != second["revision"]
    update = {"id": second["id"], "revision": first["revision"], "title": "Cita", "start": at(20), "end": at(21)}
    assert _request(client, "PUT", "/calendar/event", json=update).status_code == 409
    assert not google.writes


def test_google_respeta_invitaciones_y_calendarios_de_solo_lectura(escenario_google):
    client, fake, _, _ = escenario_google
    google = fake.calendar = Calendarios()
    google.items["cuenta-a"]["organizer"] = {"self": True, "email": "otra-cuenta@example.test"}
    conectar(client, fake, "cuenta-a")
    event = _day(client)["events"][0]
    detail = _request(client, "GET", "/calendar/event", params={"id": event["id"]}).json()
    assert not detail["editable"] and "invitación" in detail["why"]
    readonly = next(c["id"] for c in _request(client, "GET", "/calendar/calendars").json()["calendars"] if c["title"] == "Festivos")
    new = {"title": "Cita", "calendarId": readonly, "start": at(20), "end": at(21), "overlapOk": True}
    assert _request(client, "POST", "/calendar/events", json=new).status_code == 422
    assert _request(client, "PUT", "/calendar/event", json={**new, "id": event["id"], "revision": detail["revision"]}).status_code == 422
    assert not google.writes


def test_fuente_compuesta_conserva_los_ids_y_recordatorios_de_eventkit():
    from agora_core.calendar_composite import CompositeStore
    from test_calendar import store

    native = store()
    remote = calendar_store.FakeStore(calendars=[{"id": "google:" + "1" * 32 + ":uno", "kind": "event"}])
    combined = CompositeStore(native, lambda: [("1" * 32, remote)])
    assert combined.status()["reminders"] == "granted"
    assert [c["id"] for c in combined.calendars()] == ["trabajo", "medico", "google:" + "1" * 32 + ":uno"]
    assert combined.detail("e3")["title"] == "Dentista"
    assert combined.reminders(datetime.now().astimezone() + timedelta(days=1))[0]["id"] == "r1"


def test_pedir_acceso_para_google_no_abre_el_aviso_de_eventkit():
    from agora_core.calendar_composite import CompositeStore

    class EventKitDePrueba(calendar_store.FakeStore):
        called = False

        def request(self):
            self.called = True
            return self.status()

    native = EventKitDePrueba(status="undetermined")
    combined = CompositeStore(native, lambda: [("1" * 32, calendar_store.FakeStore())])
    assert combined.request()["events"] == "granted" and not native.called
    combined.request_native()
    assert native.called, "el botón explícito sigue pudiendo pedir el permiso de macOS"
    unavailable = EventKitDePrueba(status="unavailable")
    CompositeStore(unavailable, lambda: []).request()
    assert not unavailable.called


class _AlmacenContado:
    def __init__(self, secrets):
        self.secrets, self.reads = secrets, 0

    def get(self, name):
        self.reads += 1
        return self.secrets.get(name)

    def put(self, name, value):
        self.secrets.put(name, value)

    def delete(self, name):
        self.secrets.delete(name)


GRANT = {"access_token": "acceso-nuevo", "refresh_token": "refresco-nuevo"}


def test_google_no_repite_la_lectura_del_llavero_y_la_actualiza_al_guardar_u_olvidar(escenario_google):
    client, fake, secrets, settings = escenario_google
    fake.calendar = Calendarios()
    account = conectar(client, fake, "cuenta-a")
    contado = _AlmacenContado(secrets)
    accounts = GoogleAccounts(settings.data_dir, contado)
    assert [accounts.list()[0]["state"] for _ in range(3)] == ["connected"] * 3
    assert accounts.sources()[0][1] is not None and contado.reads == 1
    accounts.forget(account["id"])
    assert accounts.list() == [] and contado.reads == 2  # el olvido solo comprueba que el secreto ya no está
    assert not accounts.secret_cache
    accounts.save(None, "Otra", CLIENT, None, GRANT, "b" * 32, still_waiting=lambda: True)
    before = contado.reads
    assert [accounts.list()[0]["state"] for _ in range(3)] == ["connected"] * 3
    assert contado.reads == before + 1
    secrets.delete(f"google-calendar:{accounts.list()[0]['id']}")  # borrado fuera de AgoraOne
    accounts.forget(accounts.list()[0]["id"])
    assert accounts.list() == []


@pytest.mark.parametrize("operation", ["save", "forget"])
def test_google_no_bloquea_el_estado_mientras_una_sesion_espera_a_la_red(escenario_google, operation):
    client, fake, secrets, settings = escenario_google
    fake.calendar = Calendarios()
    account = conectar(client, fake, "cuenta-a")
    accounts = GoogleAccounts(settings.data_dir, secrets)
    row = accounts._rows()[0]
    session = accounts._session(row)
    with ThreadPoolExecutor(max_workers=2) as threads:
        session.lock.acquire()  # una petición de red en curso
        try:
            if operation == "save":
                pending = threads.submit(accounts.save, account["id"], "Personal", CLIENT, None, GRANT, row["primary_key"],
                                         still_waiting=lambda: True)
            else:
                pending = threads.submit(accounts.forget, account["id"])
            time.sleep(0.3)  # la operación ya está esperando a la sesión ocupada
            for _ in range(3):
                begun = time.monotonic()
                assert accounts.list()[0]["state"] == "connected"
                assert accounts.sources()[0][1] is not None
                assert time.monotonic() - begun < 0.5
            assert not pending.done(), "la operación espera a la petición en curso"
        finally:
            session.lock.release()
        pending.result(timeout=5)
    assert (accounts.list() == []) is (operation == "forget")
