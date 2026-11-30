"""Avisos y llamadas al móvil: lo «solo en este Mac» o privado nunca llega al transporte, las reglas respetan su interruptor,
el tope diario y el horario de silencio, Watson solo propone y la confirmación es del dueño y de un solo uso. El
transporte es el falso del contrato; nunca se llama a un agentring real."""

import asyncio
import http.server
import json
import threading
from datetime import datetime, timedelta

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from agora_core import agentring_outbound, calls_confirm, calls_log, calls_rules, calls_tools, calls_transport, engines, modules
from agora_core.agentring_transport import AgentringTransport
from agora_core.db import DB_NAME, connect, migrate
from agora_core.web_api import Connection

OWNER = "owner-uno"
LEAK = "ak_" + "q9w8e7r6" * 4


@pytest.fixture()
def connection(tmp_path):
    found = connect(tmp_path / DB_NAME)
    migrate(found)
    yield found
    found.close()


def turn_on(connection, **rules):
    calls_rules.save_settings(connection, {name: {"on": True, **extra} for name, extra in rules.items()})


def test_filtro_solo_nivel_normal():
    transport = calls_transport.FakeTransport()
    for level in ("local_only", "private", "calls"):
        assert not agentring_outbound.check("Hola", "motivo", level).ok
    assert agentring_outbound.check("Hola", "motivo").ok
    assert transport.messages == []


def test_filtro_claves_y_longitudes():
    leaked = agentring_outbound.check(f"clave: {LEAK}\nOtra línea")
    assert not leaked.ok and LEAK not in (leaked.motive or "")
    assert agentring_outbound.check("a" * 4000, "b" * 500).ok
    assert not agentring_outbound.check("a" * 4001).ok and not agentring_outbound.check("hola", "b" * 501).ok


def test_lo_privado_no_llega_al_transporte(connection):
    transport = calls_transport.FakeTransport()
    for level in ("local_only", "private", "calls"):
        assert calls_rules.deliver(connection, transport, "orders", "message", "Título", "Cuerpo", level) == "omitted"
    assert transport.messages == [] and transport.calls == []
    log = calls_log.recent(connection, 10)
    assert len(log) == 3 and all(row["status"] == "omitted" for row in log)
    assert "Cuerpo" not in json.dumps(log)


def test_regla_apagada_no_envia(connection):
    transport = calls_transport.FakeTransport()
    assert calls_rules.tick(connection, transport, datetime(2026, 12, 1, 12, 0).astimezone()) == 0
    assert transport.messages == [] and transport.calls == []


def test_todo_apagado_por_defecto(connection):
    chosen = calls_rules.settings(connection)
    assert all(chosen[name]["on"] is False for name in calls_rules.RULES)


def test_tope_diario(connection):
    transport = calls_transport.FakeTransport()
    calls_rules.save_settings(connection, {"cap": 2})
    for index in range(2):
        assert calls_rules.deliver(connection, transport, "daily", "message", f"t{index}", "b") == "sent"
    at = datetime.now().astimezone()
    assert calls_log.sent_today(connection, at) == 2
    turn_on(connection, daily={"mode": "message", "hour": "00:00"})
    calls_rules.save_settings(connection, {"quietFrom": "00:00", "quietTo": "00:00"})
    sent_before = len(transport.messages)
    calls_rules.tick(connection, transport, at.replace(hour=12, minute=0))
    assert len(transport.messages) == sent_before


def test_horario_de_silencio(connection):
    transport = calls_transport.FakeTransport()
    turn_on(connection, daily={"mode": "message", "hour": "00:00"})
    calls_rules.save_settings(connection, {"quietFrom": "22:00", "quietTo": "08:00"})
    night = datetime.now().astimezone().replace(hour=23, minute=30)
    assert calls_rules.tick(connection, transport, night) == 0
    assert transport.messages == []


def test_ocupado_se_registra_y_no_se_pierde(connection):
    transport = calls_transport.FakeTransport(busy=True)
    assert calls_rules.deliver(connection, transport, "daily", "call", "Título", "Cuerpo") == "busy"
    assert calls_log.recent(connection, 1)[0]["status"] == "busy"


class Toolbox:
    def __init__(self):
        self.proposals, self.owner, self.conversation_id, self.events = {}, OWNER, 7, []

    def _record(self, event):
        self.events.append(event)


def test_las_herramientas_de_watson_solo_proponen():
    toolbox = Toolbox()
    transport = calls_transport.FakeTransport()
    answer = json.loads(asyncio.run(calls_tools.call(toolbox, "avisar_por_telefono", {"texto": "Llama al cliente", "motivo": "Urgente"})))
    assert "propuesta" in answer and len(toolbox.proposals) == 1 and toolbox.events[0]["tool"] == "call_proposal"
    asyncio.run(calls_tools.call(toolbox, "llamarme", {"motivo": "Servidor caído"}))
    assert len(toolbox.proposals) == 2
    assert transport.messages == [] and transport.calls == []


def test_watson_no_propone_claves():
    toolbox = Toolbox()
    answer = json.loads(asyncio.run(calls_tools.call(toolbox, "avisar_por_telefono", {"texto": f"clave: {LEAK}", "motivo": "x"})))
    assert "error" in answer and toolbox.proposals == {} and LEAK not in json.dumps(answer)


def test_modulo_apagado_oculta_las_herramientas(connection):
    modules.save(connection, {"llamadas": False})
    assert {"avisar_por_telefono", "llamarme"} <= engines.HIDDEN_TOOLS
    modules.save(connection, {"llamadas": True})
    assert not ({"avisar_por_telefono", "llamarme"} & engines.HIDDEN_TOOLS)
    modules.save(connection, {"llamadas": False})
    assert {"avisar_por_telefono", "llamarme"} <= set(engines.PRIVATE_TOOLS)


def test_modulo_apagado_para_el_worker(tmp_path):
    ticks = []
    stop = threading.Event()
    own = threading.Event()
    done = threading.Event()

    def run(event):
        ticks.append(1)
        event.wait(5)
        done.set()

    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    modules.save(connection, {"llamadas": True})
    connection.close()
    thread = threading.Thread(target=modules.gated, args=("llamadas", lambda: connect(tmp_path / DB_NAME), run, stop), daemon=True)
    thread.start()
    for _ in range(100):
        if ticks:
            break
        threading.Event().wait(0.05)
    assert ticks
    connection = connect(tmp_path / DB_NAME)
    modules.save(connection, {"llamadas": False})
    connection.close()
    stop.set()
    assert done.wait(10)
    thread.join(10)
    assert not own.is_set()


class Relay(http.server.BaseHTTPRequestHandler):
    code, payload = 409, b'{"error": "busy"}'

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(Relay.code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(Relay.payload)

    def log_message(self, *args):
        pass


@pytest.fixture()
def relay():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_409_ocupado_da_el_mensaje_de_llamada_en_curso(tmp_path, relay):
    Relay.code, Relay.payload = 409, b'{"error": "busy"}'
    transport = AgentringTransport(Connection(relay, "ak_" + "a1b2c3d4" * 4), tmp_path)
    with pytest.raises(calls_transport.Busy) as raised:
        transport.send_message("Hola")
    assert str(raised.value) == "Ya hay una llamada en curso."


def test_sin_moviles_da_un_mensaje_claro(tmp_path, relay):
    Relay.code, Relay.payload = 422, b'{"error": "no_devices"}'
    transport = AgentringTransport(Connection(relay, "ak_" + "a1b2c3d4" * 4), tmp_path)
    with pytest.raises(calls_transport.NoDevices):
        transport.send_message("Hola")


# La confirmación de la tarjeta, con el transporte falso y un router propio.

@pytest.fixture()
def cards(tmp_path):
    transport = calls_transport.FakeTransport()
    proposals = {}
    router = APIRouter()
    owner = {"value": OWNER}
    calls_confirm.register(router, proposals, lambda request: request.headers.get("x-agora-owner"),
                           lambda pid, who: (proposals.get(pid) if proposals.get(pid, {}).get("owner") == who else None),
                           lambda: connect(tmp_path / DB_NAME), lambda connection: transport)
    app = FastAPI()
    app.include_router(router)
    setup = connect(tmp_path / DB_NAME)
    migrate(setup)
    modules.save(setup, {"llamadas": True})
    setup.close()
    proposals["p1"] = {"owner": OWNER, "conversation_id": 1, "call": {"mode": "message", "text": "Aviso exacto", "reason": "motivo"}, "expires": 1e18}
    yield TestClient(app), transport, proposals, owner


def headers(owner=OWNER):
    return {"x-agora-owner": owner}


def test_confirmar_envia_una_vez_y_el_token_usado_no_repite(cards):
    client, transport, proposals, _ = cards
    preview = client.post("/proposals/p1/call-preview", json={"mode": "message"}, headers=headers())
    assert preview.status_code == 200 and preview.json()["text"] == "Aviso exacto"
    token = preview.json()["token"]
    assert transport.messages == [], "ver la tarjeta no envía nada"
    first = client.post("/calls/confirm", json={"token": token}, headers=headers())
    assert first.status_code == 200 and transport.messages == ["Aviso exacto"]
    again = client.post("/calls/confirm", json={"token": token}, headers=headers())
    assert transport.messages == ["Aviso exacto"], "un token usado no vuelve a enviar"
    assert again.json().get("repeated") is True


def test_confirmar_con_otro_dueno_falla(cards):
    client, transport, _, _ = cards
    token = client.post("/proposals/p1/call-preview", json={"mode": "message"}, headers=headers()).json()["token"]
    other = client.post("/calls/confirm", json={"token": token}, headers=headers("owner-dos"))
    assert other.status_code in (403, 404) and transport.messages == []
    assert client.post("/proposals/p1/call-preview", json={"mode": "message"}, headers=headers("owner-dos")).status_code == 404


def test_llamada_confirmada_usa_la_llamada(cards):
    client, transport, _, _ = cards
    token = client.post("/proposals/p1/call-preview", json={"mode": "call"}, headers=headers()).json()["token"]
    assert client.post("/calls/confirm", json={"token": token}, headers=headers()).status_code == 200
    assert len(transport.calls) == 1 and transport.messages == []


def test_ocupado_en_la_tarjeta_da_el_mensaje(cards, tmp_path):
    client, transport, _, _ = cards
    transport.busy = True
    token = client.post("/proposals/p1/call-preview", json={"mode": "call"}, headers=headers()).json()["token"]
    answer = client.post("/calls/confirm", json={"token": token}, headers=headers())
    assert answer.status_code == 409 and answer.json()["error"] == "Ya hay una llamada en curso."
    assert transport.calls == []


def test_modulo_apagado_la_tarjeta_no_envia(cards, tmp_path):
    client, transport, _, _ = cards
    setup = connect(tmp_path / DB_NAME)
    modules.save(setup, {"llamadas": False})
    setup.close()
    assert client.post("/proposals/p1/call-preview", json={"mode": "message"}, headers=headers()).status_code == 404
    assert transport.messages == []


def test_ajustes_de_llamadas_por_la_api(tmp_path):
    from test_assistant import MemorySecrets
    from test_central_api import HEADERS, app_with

    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        assert client.get("/calls/settings", headers=HEADERS).status_code == 404, "con el módulo apagado"
        client.put("/modules", json={"modules": {"llamadas": True}}, headers=HEADERS)
        found = client.get("/calls/settings", headers=HEADERS).json()
        assert all(found[name]["on"] is False for name in calls_rules.RULES) and found["log"] == []
        changed = client.put("/calls/settings", json={"meetings": {"on": True, "mode": "call"}, "cap": 3, "daily": {"hour": "09:15"}}, headers=HEADERS)
        assert changed.status_code == 200 and changed.json()["meetings"] == {"on": True, "mode": "call"} and changed.json()["cap"] == 3
        assert changed.json()["daily"]["hour"] == "09:15"
        for bad in ({"cap": 0}, {"quietFrom": "25:00"}, {"meetings": {"mode": "fax"}}, {"otra": 1}):
            assert client.put("/calls/settings", json=bad, headers=HEADERS).status_code == 422
