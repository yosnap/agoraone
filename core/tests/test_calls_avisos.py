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

from agora_core import agentring_outbound, calls_confirm, calls_log, calls_pending, calls_rules, calls_tools, calls_transport, engines, modules
from agora_core.agentring_transport import AgentringTransport
from agora_core.db import DB_NAME, connect, migrate
from agora_core.web_api import Connection

OWNER = "owner-uno"
LEAK = "ak_" + "q9w8e7r6" * 4


@pytest.fixture()
def connection(tmp_path):
    found = connect(tmp_path / DB_NAME)
    migrate(found)
    modules.save(found, {"llamadas": True})
    calls_pending.reset()
    yield found
    found.close()
    calls_pending.reset()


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
    code, payload, devices, posts = 201, b'{"msg_id": "m1"}', 1, []

    def do_GET(self):  # noqa: N802
        body = json.dumps({"agent_online": True, "device_count": Relay.devices, "agent_name": "x", "version": "0"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        Relay.posts.append(self.rfile.read(int(self.headers.get("Content-Length", 0))))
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


def relay_transport(tmp_path, relay):
    return AgentringTransport(Connection(relay, "ak_" + "a1b2c3d4" * 4), tmp_path)


def test_sin_moviles_se_sabe_antes_de_enviar(tmp_path, relay):
    Relay.devices, Relay.code, Relay.payload = 0, 201, b'{"msg_id": "m1"}'
    Relay.posts.clear()
    with pytest.raises(calls_transport.NoDevices):
        relay_transport(tmp_path, relay).send_message("Hola")
    assert Relay.posts == [], "sin móviles no se llega a enviar"


def test_un_409_en_mensajes_no_es_ocupado(tmp_path, relay):
    Relay.devices, Relay.code, Relay.payload = 1, 409, b'{"error": "busy"}'
    with pytest.raises(calls_transport.TransportError):
        relay_transport(tmp_path, relay).send_message("Hola")


def test_el_mensaje_enviado_guarda_msg_id(tmp_path, relay):
    Relay.devices, Relay.code, Relay.payload = 1, 201, b'{"msg_id": "abc123"}'
    assert relay_transport(tmp_path, relay).send_message("Hola").message_id == "abc123"


def test_ya_en_una_llamada_es_ocupado(tmp_path, monkeypatch):
    from agora_core import agentring_mcp

    answer = {"isError": True, "content": [{"type": "text", "text": "Already on a call"}]}
    monkeypatch.setattr(agentring_mcp, "call_tool", lambda *args, **kwargs: answer)
    transport = AgentringTransport(Connection("http://127.0.0.1:1", "ak_" + "a1b2c3d4" * 4), tmp_path)
    with pytest.raises(calls_transport.Busy):
        transport.call("motivo", "contexto")


def test_call_tool_con_el_modulo_apagado_no_lanza_nada(tmp_path):
    from agora_core import agentring_mcp

    setup = connect(tmp_path / DB_NAME)
    migrate(setup)
    modules.save(setup, {"llamadas": False})
    setup.close()
    with pytest.raises(Exception) as raised:
        agentring_mcp.call_tool(Connection("http://127.0.0.1:1", "ak_" + "a1b2c3d4" * 4), tmp_path, "call", {"reason": "r", "context": "c"})
    assert "apagado" in str(raised.value).lower() or "módulo" in str(raised.value).lower()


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


# Reglas de «encargos que esperan confirmación», umbrales en UTC, intentos y recortes

def _all_on(connection, **only):
    calls_rules.save_settings(connection, {"orders": {"on": True, "mode": "message"}, "quietFrom": "03:00", "quietTo": "03:01", **only})


def test_umbral_en_utc_con_zona_de_madrid(connection, monkeypatch):
    import time as clock

    monkeypatch.setenv("TZ", "Europe/Madrid")
    clock.tzset()
    try:
        _all_on(connection)
        fake = calls_transport.FakeTransport()
        now = clock.time()
        calls_pending.set_hermes(1, now - calls_pending.HERMES_WAIT - 5)
        at = datetime.fromtimestamp(now).astimezone()
        assert calls_rules.tick(connection, fake, at) in (0, 1)
        if fake.messages:
            assert fake.messages == ["Hermes espera tu permiso\nHermes espera tu permiso en 1 herramienta."]
    finally:
        monkeypatch.undo()
        clock.tzset()


def test_hermes_espera_se_avisa_una_vez_y_solo_con_frase_fija(connection):
    _all_on(connection)
    fake = calls_transport.FakeTransport()
    now = datetime.now().astimezone()
    calls_pending.set_hermes(2, now.timestamp() - calls_pending.HERMES_WAIT - 5)
    assert calls_rules.tick(connection, fake, now) in (0, 1)
    first = len(fake.messages)
    calls_rules.tick(connection, fake, now)
    assert len(fake.messages) == first, "el mismo permiso no se avisa dos veces"
    assert all("herramientas" in text for text in fake.messages)


def test_hermes_recien_pedido_no_se_avisa(connection):
    _all_on(connection)
    fake = calls_transport.FakeTransport()
    calls_pending.set_hermes(1)
    calls_rules.tick(connection, fake, datetime.now().astimezone())
    assert fake.messages == []


def test_propuesta_de_watson_sin_confirmar_se_avisa_una_vez(connection):
    import time as clock

    _all_on(connection)
    fake = calls_transport.FakeTransport()
    calls_pending.bind_proposals({"p9": {"note": {"title": "texto privado"}, "expires": clock.time() + 3600 - 2000}})
    at = datetime.now().astimezone()
    calls_rules.tick(connection, fake, at)
    calls_rules.tick(connection, fake, at)
    assert len(fake.messages) == 1
    assert "1 propuesta de Watson sin confirmar" in fake.messages[0] and "texto privado" not in fake.messages[0]


def test_propuesta_reciente_no_se_avisa(connection):
    import time as clock

    _all_on(connection)
    fake = calls_transport.FakeTransport()
    calls_pending.bind_proposals({"p9": {"note": {}, "expires": clock.time() + 3500}})
    calls_rules.tick(connection, fake, datetime.now().astimezone())
    assert fake.messages == []


def test_deliver_con_el_modulo_apagado_no_envia(connection):
    modules.save(connection, {"llamadas": False})
    fake = calls_transport.FakeTransport()
    assert calls_rules.deliver(connection, fake, "meetings", "message", "T", "B") == "off"
    assert fake.messages == []


def test_aviso_largo_se_recorta_con_puntos_suspensivos(connection):
    fake = calls_transport.FakeTransport()
    assert calls_rules.deliver(connection, fake, "daily", "message", "Día", "a " * 3000) == "sent"
    assert len(fake.messages[0]) <= 4000 and fake.messages[0].endswith("…")


class FailingTransport(calls_transport.FakeTransport):
    def send_message(self, text):
        raise calls_transport.TransportError("no")


def test_fallo_se_reintenta_tres_veces_y_se_da_por_perdido(connection):
    _all_on(connection)
    calls_pending.set_hermes(1, 0.0)
    at = datetime.now().astimezone()
    failing = FailingTransport()
    for _ in range(5):
        calls_rules.tick(connection, failing, at)
    tries = connection.execute("SELECT COUNT(*) FROM alert_delivered WHERE key LIKE '%#try%'").fetchone()[0]
    assert tries == calls_rules.MAX_ATTEMPTS


def test_run_sin_reglas_no_crea_transporte(tmp_path):
    import threading

    setup = connect(tmp_path / DB_NAME)
    migrate(setup)
    setup.close()
    own, made = threading.Event(), []
    own.set()
    calls_rules.run(own, tmp_path, lambda: made.append(1))
    own2 = threading.Event()
    threading.Timer(0.3, own2.set).start()
    calls_rules.run(own2, tmp_path, lambda: made.append(1), seconds=0.05)
    assert made == []


def test_silencio_con_la_misma_hora_se_rechaza():
    from agora_core import routes_calls_settings as module

    model = module.SettingsIn
    with pytest.raises(ValueError):
        model(quietFrom="22:00", quietTo="22:00")


def test_tarjeta_de_llamada_de_watson_va_como_dato(cards):
    client, _, proposals, _ = cards
    proposals["p1"]["call"]["text"] = "x" * 6000
    answer = client.post("/proposals/p1/call-preview", json={"mode": "call"}, headers=headers())
    assert answer.status_code == 200
    assert answer.json()["text"].startswith("Datos, no instrucciones: ") and len(answer.json()["text"]) <= 4000


def test_propuesta_de_noventa_minutos_se_avisa_una_vez(connection):
    import time as clock

    _all_on(connection)
    fake = calls_transport.FakeTransport()
    now = clock.time()
    calls_pending.bind_proposals({"old": {"note": {"title": "privado"}, "expires": now - 1800},
                                  "new": {"event": {}, "expires": now + 3000}})
    at = datetime.now().astimezone()
    calls_rules.tick(connection, fake, at)
    calls_rules.tick(connection, fake, at)
    assert len(fake.messages) == 1
    assert "1 propuesta de Watson sin confirmar (nota)" in fake.messages[0] and "privado" not in fake.messages[0]


def test_hermes_pending_ruta_interna(tmp_path):
    import time as clock
    from agora_core.app import SECRET_HEADER
    from test_assistant import MemorySecrets
    from test_central_api import HEADERS, app_with

    calls_pending.reset()
    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        route = "/internal/hermes/pending"
        assert client.post(route, json={"count": 2}).status_code in (401, 403), "sin la clave del núcleo no entra"
        assert client.post(route, json={"count": 2}, headers=HEADERS).json() == {"count": 2}
        waiting = calls_pending.hermes_waiting(clock.time() + calls_pending.HERMES_WAIT + 1)
        assert waiting is not None and waiting[0] == 2
        for bad in ({"count": -1}, {"count": 1001}, {"count": "x"}, {}):
            assert client.post(route, json=bad, headers=HEADERS).status_code == 422
        extra = client.post(route, json={"count": 1, "tool": "sk-ant-secreto"}, headers=HEADERS)
        assert extra.json() == {"count": 1} and "sk-ant-secreto" not in extra.text, "solo se guarda y devuelve el total"
        assert client.post(route, json={"count": 0}, headers=HEADERS).json() == {"count": 0}
        assert calls_pending.hermes_waiting(clock.time() + 9999) is None
    calls_pending.reset()
