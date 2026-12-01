"""Módulo Llamadas: sondeo del relé, proceso hijo `agentring mcp` y «Conectar con Hermes». Nunca se ejecuta el agentring
real ni se habla con un relé real: un servidor falso en loopback y un ejecutable falso en una carpeta temporal."""

import http.server
import json
import logging
import os
import stat
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_assistant import MemorySecrets
from test_central_api import HEADERS, app_with

from agora_core import agentring_hermes, agentring_process, agentring_transport, modules, web_api
from agora_core.agentring_process import Supervisor
from agora_core.db import DB_NAME, connect
from agora_core.web_api import Connection, WebApiError

KEY = "ak_" + "a1b2c3d4" * 4
LEAK = "ak_secretisimo123456"


class Relay(http.server.BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):  # noqa: N802
        Relay.seen.append((self.path, self.headers.get("Authorization")))
        if self.path != "/v1/status":
            self.send_response(404)
            self.end_headers()
            return
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self.send_response(401)
            self.end_headers()
            return
        body = json.dumps({"relay_id": "r1", "version": "0.2.0", "agent_name": "Hermes", "agent_online": True,
                           "device_count": 2, "active_call": None}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def relay():
    Relay.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_sondeo_correcto_sin_la_clave(relay):
    found = agentring_transport.probe(Connection(relay, KEY))
    assert found == {"version": "0.2.0", "agentName": "Hermes", "agentOnline": True, "deviceCount": 2}
    assert KEY not in json.dumps(found)
    assert Relay.seen == [("/v1/status", f"Bearer {KEY}")], "solo GET /v1/status"


def test_clave_mala_da_un_error_claro_sin_la_clave(relay):
    wrong = "ak_" + "z" * 32
    with pytest.raises(WebApiError) as raised:
        agentring_transport.probe(Connection(relay, wrong))
    assert str(raised.value) and wrong not in str(raised.value)


def test_http_solo_en_loopback_o_red_privada():
    spec = agentring_transport.SPEC
    assert web_api.normalize_url(spec, "http://192.168.1.20:8787")
    assert web_api.normalize_url(spec, "http://127.0.0.1:8787")
    with pytest.raises(Exception):  # noqa: B017
        web_api.normalize_url(spec, "http://relay.example.com")


def test_la_clave_no_sale_en_rutas_ni_registro(tmp_path, relay, caplog):
    caplog.set_level(logging.DEBUG)
    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        put = client.put("/connectors/agentring", json={"url": relay, "key": KEY}, headers=HEADERS)
        assert put.status_code == 200, put.text
        tested = client.post("/connectors/agentring/test", headers=HEADERS)
        assert tested.status_code == 200, tested.text
        listing = client.get("/connectors", headers=HEADERS).text
        status = client.get("/agentring/status", headers=HEADERS).text
    for text in (put.text, tested.text, listing, status, caplog.text):
        assert KEY not in text


def fake_agentring(folder, log):
    """Un `agentring` de mentira: `mcp` se queda vivo anotando su entorno; `connect hermes` anota argumentos y escribe."""
    script = folder / "agentring"
    script.write_text(f"""#!{sys.executable}
import json, os, sys, time, pathlib
log = pathlib.Path({str(log)!r})
args = sys.argv[1:]
if args[:1] == ["mcp"]:
    log.write_text(json.dumps({{"args": args, "relay": os.environ.get("AGENTRING_RELAY_URL"), "home": os.environ.get("AGENTRING_HOME"),
                               "hasKey": bool(os.environ.get("AGENTRING_API_KEY"))}}))
    time.sleep(600)
elif args[:2] == ["connect", "hermes"]:
    with open(str(log) + ".calls", "a") as f:
        f.write(json.dumps(args) + "\\n")
    if "--dry-run" in args:
        print(json.dumps({{"files": ["config.yaml", "skills/agentring"], "note": "AGENTRING_API_KEY={LEAK}"}}))
    else:
        home = pathlib.Path(os.environ["HERMES_HOME"])
        saved = list(pathlib.Path(os.environ["AGENTRING_HOME"]).parent.glob("profile-backups/*"))
        pathlib.Path(str(log) + ".order").write_text(str(len(saved)))
        (home / "config.yaml").write_text("cambiado")
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def wait_for(condition, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def connected(tmp_path, relay):
    secrets = MemorySecrets()
    settings, app = app_with(tmp_path, secrets)
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        assert client.put("/connectors/agentring", json={"url": relay, "key": KEY}, headers=HEADERS).status_code == 200
    return settings, secrets


def test_proceso_arranca_y_se_para_sin_dejar_huerfanos(tmp_path, relay):
    settings, secrets = connected(tmp_path, relay)
    log = tmp_path / "child.json"
    binary = fake_agentring(tmp_path, log)
    sup = Supervisor(settings.data_dir, secrets, binary=lambda: binary, grace=2, poll=0.05)
    own = threading.Event()
    worker = threading.Thread(target=sup.run, args=(own,), daemon=True)
    worker.start()
    try:
        assert wait_for(lambda: sup.status()["running"] and log.exists())
        seen = json.loads(log.read_text())
        assert seen["args"] == ["mcp"] and seen["relay"] == relay and seen["hasKey"] is True
        assert seen["home"] == str(settings.data_dir / "agentring")
        pid = sup.status()["pid"]
        assert (settings.data_dir / "agentring" / "agentring.pid").read_text().splitlines()[0] == str(pid)
    finally:
        own.set()
        worker.join(10)
    assert sup.status()["running"] is False
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not (settings.data_dir / "agentring" / "agentring.pid").exists()


def test_proceso_no_arranca_con_el_modulo_apagado_y_se_para_al_apagarlo(tmp_path, relay, monkeypatch):
    settings, secrets = connected(tmp_path, relay)
    log = tmp_path / "child.json"
    binary = fake_agentring(tmp_path, log)
    monkeypatch.setattr(modules, "CHECK_EVERY", 0.05)
    sup = Supervisor(settings.data_dir, secrets, binary=lambda: binary, grace=2, poll=0.05)
    stop = threading.Event()
    database = connect(settings.data_dir / DB_NAME)
    threading.Thread(target=modules.gated, args=("llamadas", lambda: connect(settings.data_dir / DB_NAME), sup.run, stop),
                     daemon=True).start()
    try:
        time.sleep(0.4)
        assert not log.exists() and sup.status()["running"] is False, "apagado por defecto: no hay proceso"
        modules.save(database, {"llamadas": True})
        assert wait_for(lambda: sup.status()["running"])
        modules.save(database, {"llamadas": False})
        assert wait_for(lambda: not sup.status()["running"], 10)
    finally:
        stop.set()
        sup.shutdown()


def test_sin_agentring_avisa_con_la_orden_de_instalar(tmp_path):
    answer = Supervisor(tmp_path, MemorySecrets(), binary=lambda: None).status()
    assert answer["installed"] is False and agentring_transport.INSTALL in answer["message"]


def sleeper(folder, name, *args):
    """Un proceso que duerme, con su propio grupo; el nombre del script y los argumentos fijan su comando."""
    (folder / "bin").mkdir(exist_ok=True)
    script = folder / "bin" / name
    script.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(600)\n")
    script.chmod(0o755)
    return subprocess.Popen([str(script), *args], start_new_session=True)


def test_resto_de_otra_sesion_se_limpia(tmp_path):
    child = sleeper(tmp_path, "agentring", "mcp")
    sup = Supervisor(tmp_path, MemorySecrets(), grace=2)
    sup.pid_file.parent.mkdir(parents=True)
    time.sleep(0.3)
    sup.pid_file.write_text(f"{child.pid}\n{agentring_process.process_identity(child.pid)}")
    sup.clean_leftover()
    assert child.wait(5) is not None
    assert not sup.pid_file.exists()


def test_pid_reciclado_de_un_proceso_ajeno_no_recibe_senal(tmp_path):
    other = sleeper(tmp_path, "otro", "agentring")
    looks = sleeper(tmp_path, "agentring", "mcp")
    time.sleep(0.3)
    try:
        sup = Supervisor(tmp_path, MemorySecrets(), grace=1)
        sup.pid_file.parent.mkdir(parents=True)
        # el comando contiene «agentring», pero no es `agentring mcp`
        sup.pid_file.write_text(f"{other.pid}\n{agentring_process.process_identity(other.pid)}")
        sup.clean_leftover()
        assert other.poll() is None and not sup.pid_file.exists()
        # es agentring mcp, pero la hora de inicio anotada es otra: el número se reciclo
        identity = agentring_process.process_identity(looks.pid)
        sup.pid_file.write_text(f"{looks.pid}\nMon Jan  1 00:00:00 2001\n{identity.split(chr(10), 1)[1]}")
        sup.clean_leftover()
        assert looks.poll() is None
        sup.pid_file.write_text(str(looks.pid))
        sup.clean_leftover()
        assert looks.poll() is None, "un PID sin hora de inicio anotada no se mata"
    finally:
        for process in (other, looks):
            process.kill()
            process.wait()


def test_el_hijo_no_hereda_claves_del_nucleo(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "no-debe-pasar")
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))
    env = agentring_process.child_env(Connection("http://127.0.0.1:1", KEY), tmp_path)
    assert "ANTHROPIC_API_KEY" not in env and "PATH" in env
    assert set(env) <= {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "USERPROFILE", "APPDATA",
                        "AGENTRING_RELAY_URL", "AGENTRING_API_KEY", "AGENTRING_HOME"}


def test_el_registro_del_hijo_es_privado(tmp_path, relay):
    settings, secrets = connected(tmp_path, relay)
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    sup = Supervisor(settings.data_dir, secrets, binary=lambda: binary, grace=2, poll=0.05)
    target = web_api.Connection(relay, KEY)
    process = sup._start(binary, target)
    try:
        log = settings.data_dir / "agentring" / "agentring.log"
        assert stat.S_IMODE(log.stat().st_mode) == 0o600
    finally:
        agentring_process.stop_process(process, 2)
        sup.pid_file.unlink(missing_ok=True)
    sup.shutdown()
    with pytest.raises(OSError):
        sup._start(binary, target)


def test_redaccion_de_claves_en_la_vista_previa():
    scrubbed = agentring_hermes._scrub({"AGENTRING_API_KEY": "valor-secreto-1", "apiToken": "otro", "note": '"AGENTRING_API_KEY": "valor-secreto-2"',
                                        "env": ["AGENTRING_API_KEY=valor-secreto-3"], "files": ["config.yaml"]})
    text = json.dumps(scrubbed)
    for leaked in ("valor-secreto-1", "valor-secreto-2", "valor-secreto-3", "otro"):
        assert leaked not in text
    assert scrubbed["files"] == ["config.yaml"]


def test_http_plano_no_acepta_link_local():
    spec = agentring_transport.SPEC
    with pytest.raises(Exception):  # noqa: B017
        web_api.normalize_url(spec, "http://169.254.169.254")


def test_con_el_modulo_apagado_hermes_da_409_sin_ejecutar_nada(tmp_path, relay, hermes, monkeypatch):
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        client.put("/connectors/agentring", json={"url": relay, "key": KEY}, headers=HEADERS)
        assert client.get("/agentring/status", headers=HEADERS).json()["module_on"] is False
        assert client.post("/agentring/hermes/preview", headers=HEADERS).status_code == 409
        assert client.post("/agentring/hermes/connect", json={"confirm": True, "digest": "x"}, headers=HEADERS).status_code == 409
        modules.save(connect(settings.data_dir / DB_NAME), {"llamadas": True})
        assert client.get("/agentring/status", headers=HEADERS).json()["module_on"] is True
    assert not (tmp_path / "child.json.calls").exists()
    assert (hermes / "config.yaml").read_text() == "original"


def test_segundo_connect_simultaneo_da_409(tmp_path, hermes):
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    assert agentring_hermes._connecting.acquire(blocking=False)
    try:
        with pytest.raises(agentring_hermes.HermesConnectError) as raised:
            agentring_hermes.connect(binary, Connection("http://127.0.0.1:1", KEY), tmp_path / "data", True, "x")
        assert raised.value.status == 409
    finally:
        agentring_hermes._connecting.release()


@pytest.fixture()
def hermes(tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    (home / "skills" / "agentring").mkdir(parents=True)
    (home / "skills" / "agentring" / "SKILL.md").write_text("vieja")
    (home / "hermes-agent").mkdir()
    (home / "config.yaml").write_text("original")
    (home / ".env").write_text("A=1")
    monkeypatch.setenv("AGORA_HERMES_HOME", str(home))
    return home


def test_conectar_con_hermes_no_escribe_sin_confirmar(tmp_path, hermes):
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    target = Connection("http://127.0.0.1:1", KEY)
    shown = agentring_hermes.preview(binary, target, tmp_path / "data")
    calls = [json.loads(line) for line in (tmp_path / "child.json.calls").read_text().splitlines()]
    assert all("--dry-run" in c and "--no-consult" in c for c in calls)
    assert LEAK not in json.dumps(shown), "ni lo que cuenta agentring enseña claves"
    with pytest.raises(agentring_hermes.HermesConnectError):
        agentring_hermes.connect(binary, target, tmp_path / "data", False, shown["digest"])
    assert (hermes / "config.yaml").read_text() == "original"
    assert not (tmp_path / "data" / "profile-backups").exists()


def test_conectar_con_hermes_hace_copia_antes_y_siempre_sin_consulta(tmp_path, hermes):
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    target = Connection("http://127.0.0.1:1", KEY)
    data = tmp_path / "data"
    shown = agentring_hermes.preview(binary, target, data)
    done = agentring_hermes.connect(binary, target, data, True, shown["digest"])
    assert done["done"] is True and done["backup"]
    saved = data / "profile-backups" / done["backup"]
    assert (saved / "config.yaml").read_text() == "original" and (saved / ".env").read_text() == "A=1"
    assert (saved / "skills" / "agentring" / "SKILL.md").read_text() == "vieja"
    assert not (saved / "hermes-agent").exists()
    assert (hermes / "config.yaml").read_text() == "cambiado"
    assert (tmp_path / "child.json.order").read_text() == "1", "la copia existía antes del cambio"
    calls = [json.loads(line) for line in (tmp_path / "child.json.calls").read_text().splitlines()]
    assert all("--no-consult" in c for c in calls) and any("--dry-run" not in c for c in calls)


def test_conectar_con_hermes_rechaza_lo_que_ya_no_es_lo_visto(tmp_path, hermes):
    binary = fake_agentring(tmp_path, tmp_path / "child.json")
    with pytest.raises(agentring_hermes.HermesConnectError) as raised:
        agentring_hermes.connect(binary, Connection("http://127.0.0.1:1", KEY), tmp_path / "data", True, "otra-huella")
    assert raised.value.status == 409
    assert (hermes / "config.yaml").read_text() == "original"


def test_todas_las_rutas_exigen_la_cookie_de_acceso(tmp_path):
    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        for method, path in (("get", "/agentring/status"), ("post", "/agentring/hermes/preview"), ("post", "/agentring/hermes/connect"),
                             ("get", "/agentring/gemini"), ("put", "/agentring/gemini"), ("delete", "/agentring/gemini")):
            assert getattr(client, method)(path).status_code in (401, 403), path
        assert client.get("/agentring/status", headers=HEADERS).status_code == 200


GEMINI = "AIza" + "Sy" * 12


def test_child_env_pasa_la_clave_de_gemini_solo_si_existe(tmp_path):
    target = Connection("http://127.0.0.1:1", KEY)
    assert "GEMINI_API_KEY" not in agentring_process.child_env(target, tmp_path)
    assert agentring_process.child_env(target, tmp_path, GEMINI)["GEMINI_API_KEY"] == GEMINI


def test_la_clave_de_gemini_vive_en_el_llavero_y_no_sale_en_rutas_ni_registro(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    secrets = MemorySecrets()
    settings, app = app_with(tmp_path, secrets)
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        assert client.get("/agentring/gemini", headers=HEADERS).json() == {"saved": False}
        assert client.put("/agentring/gemini", json={"key": "corta"}, headers=HEADERS).status_code == 422
        put = client.put("/agentring/gemini", json={"key": GEMINI}, headers=HEADERS)
        assert put.status_code == 200 and put.json() == {"saved": True}
        got = client.get("/agentring/gemini", headers=HEADERS)
        listing = client.get("/connectors", headers=HEADERS).text
        status = client.get("/agentring/status", headers=HEADERS).text
        assert got.json() == {"saved": True}
        assert secrets.values.get("agentring-gemini") == GEMINI
        gone = client.delete("/agentring/gemini", headers=HEADERS)
        assert gone.json() == {"saved": False} and "agentring-gemini" not in secrets.values
    for text in (put.text, got.text, listing, status, gone.text, caplog.text):
        assert GEMINI not in text


def test_errores_de_llamada_se_traducen_y_el_resto_se_registra_saneado(caplog):
    from agora_core import agentring_gemini

    assert "clave de Gemini" in agentring_gemini.explain("error: GEMINI_API_KEY is not set")
    assert "agentring[voice]" in agentring_gemini.explain("Voice support is not installed")
    caplog.set_level(logging.WARNING)
    assert agentring_gemini.explain(f"fallo raro con {GEMINI} y {KEY}", KEY, GEMINI) == agentring_gemini.GENERIC
    assert "fallo raro" in caplog.text and GEMINI not in caplog.text and KEY not in caplog.text


def test_la_llamada_traduce_el_fallo_de_la_herramienta(tmp_path, monkeypatch):
    from agora_core import agentring_mcp, calls_transport

    secrets = MemorySecrets()
    secrets.put("agentring-gemini", GEMINI)
    transport = agentring_transport.AgentringTransport(Connection("http://127.0.0.1:1", KEY), tmp_path, secrets)
    seen = {}

    def fake(target, data_dir, name, arguments, seconds=0, gemini_key=None):
        seen["key"] = gemini_key
        return {"isError": True, "content": [{"type": "text", "text": "GEMINI_API_KEY is required"}]}

    monkeypatch.setattr(agentring_mcp, "call_tool", fake)
    with pytest.raises(calls_transport.TransportError, match="clave de Gemini"):
        transport.call("motivo", "contexto")
    assert seen["key"] == GEMINI


def test_clave_rechazada_no_se_dice_que_falta(caplog):
    from agora_core import agentring_gemini

    assert agentring_gemini.explain("Gemini Live needs an API key (GEMINI_API_KEY)") == agentring_gemini.MISSING_KEY
    assert agentring_gemini.explain("invalid GEMINI_API_KEY, rejected by Google") == agentring_gemini.REJECTED_KEY


def test_el_saneado_enmascara_key_bearer_y_token_y_recorta_a_200(caplog):
    from agora_core import agentring_gemini

    text = "url ?key=secreto1 y Bearer abc123 y token_x=otro2 " + "x" * 400
    clean = agentring_gemini.scrub(text)
    for leaked in ("secreto1", "abc123", "otro2"):
        assert leaked not in clean
    caplog.set_level(logging.WARNING)
    assert agentring_gemini.explain(text) == agentring_gemini.GENERIC
    logged = caplog.records[-1].getMessage().split(": ", 1)[1]
    assert len(logged) <= 200 and "secreto1" not in logged


def test_la_clave_de_gemini_se_lee_al_llamar_y_no_al_crear_el_transporte(tmp_path, monkeypatch):
    class Counting(MemorySecrets):
        reads: list = []

        def get(self, account):
            Counting.reads.append(account)
            return super().get(account)

    secrets = Counting()
    secrets.put("agentring-gemini", GEMINI)
    Counting.reads = []
    monkeypatch.setattr(web_api, "connection_of", lambda spec, connection, store: Connection("http://127.0.0.1:1", KEY))
    transport = agentring_transport.transport_of(None, secrets, tmp_path)
    assert transport is not None and "agentring-gemini" not in Counting.reads


def test_llavero_caido_al_llamar_da_el_error_del_almacen(tmp_path):
    from agora_core import calls_transport

    class Broken(MemorySecrets):
        def get(self, account):
            raise RuntimeError("sin almacén")

    transport = agentring_transport.AgentringTransport(Connection("http://127.0.0.1:1", KEY), tmp_path, Broken())
    with pytest.raises(calls_transport.TransportError, match="almacén de secretos"):
        transport.call("motivo", "contexto")


def test_call_tool_pasa_la_clave_de_gemini_al_hijo_y_el_supervisor_no(tmp_path, monkeypatch):
    from agora_core import agentring_mcp, calls_transport

    envs = []

    class FakePopen:
        def __init__(self, args, **kwargs):
            envs.append(kwargs.get("env", {}))
            raise OSError("no arranca")

    monkeypatch.setattr(agentring_process, "find_binary", lambda: "/bin/agentring")
    monkeypatch.setattr(agentring_mcp.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(modules, "state", lambda connection: {"llamadas": True})
    with pytest.raises(OSError):
        agentring_mcp.call_tool(Connection("http://127.0.0.1:1", KEY), tmp_path, "call", {}, gemini_key=GEMINI)
    assert envs[-1]["GEMINI_API_KEY"] == GEMINI
    assert "GEMINI_API_KEY" not in agentring_process.child_env(Connection("http://127.0.0.1:1", KEY), tmp_path)
    source = (__import__("pathlib").Path(agentring_process.__file__)).read_text()
    assert "child_env(target, self.data_dir)" in source and calls_transport  # el Supervisor no la recibe


def test_error_jsonrpc_de_la_herramienta_se_traduce_o_es_generico(tmp_path, monkeypatch):
    from agora_core import agentring_mcp, calls_transport

    answers = iter([{"error": {"message": "invalid GEMINI_API_KEY"}}, {"error": {"code": 1}}, {"error": {"message": 5}}])

    class FakeStream:
        def readline(self, *_):
            return b""

    class FakeProc:
        stdin = type("S", (), {"write": lambda self, b: None, "flush": lambda self: None})()
        stdout = FakeStream()

    monkeypatch.setattr(agentring_process, "find_binary", lambda: "/bin/agentring")
    monkeypatch.setattr(agentring_process, "stop_process", lambda process, seconds: None)
    monkeypatch.setattr(agentring_mcp.subprocess, "Popen", lambda *a, **k: FakeProc())
    monkeypatch.setattr(modules, "state", lambda connection: {"llamadas": True})
    monkeypatch.setattr(agentring_mcp, "_wait_for", lambda lines, ident, seconds, *rest: next(answers) if ident == 2 else {})
    expected = ["Gemini rechazó", "no pudo hacer la llamada", "no pudo hacer la llamada"]
    for text in expected:
        with pytest.raises(calls_transport.TransportError, match=text):
            agentring_mcp.call_tool(Connection("http://127.0.0.1:1", KEY), tmp_path, "call", {}, gemini_key=GEMINI)


def test_llavero_caido_da_503_y_cuerpo_invalido_422_y_la_clave_se_guarda_recortada(tmp_path):
    class Broken(MemorySecrets):
        def get(self, account):
            raise RuntimeError("sin almacén")

        def put(self, account, value):
            raise RuntimeError("sin almacén")

    settings, app = app_with(tmp_path, Broken())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        for response in (client.get("/agentring/gemini", headers=HEADERS), client.delete("/agentring/gemini", headers=HEADERS),
                         client.put("/agentring/gemini", json={"key": GEMINI}, headers=HEADERS)):
            assert response.status_code == 503 and GEMINI not in response.text
    secrets = MemorySecrets()
    settings, app = app_with(tmp_path / "otro", secrets)
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        assert client.put("/agentring/gemini", content="{no es json", headers={**HEADERS, "content-type": "application/json"}).status_code == 422
        assert client.put("/agentring/gemini", json={"key": GEMINI, "relleno": "x" * 2000}, headers=HEADERS).status_code == 422
        assert client.put("/agentring/gemini", json={"key": f"  {GEMINI}\n "}, headers=HEADERS).status_code == 200
        assert secrets.values["agentring-gemini"] == GEMINI


def test_clave_gemini_con_formato_nuevo_de_ai_studio():
    from agora_core import agentring_gemini

    nueva = "AQ." + "Ab8RN6x" * 6
    assert agentring_gemini.valid(nueva)
    assert agentring_gemini.valid("AIza" + "x" * 35)
    assert not agentring_gemini.valid("con espacio " + "x" * 20)
    assert not agentring_gemini.valid("corta")
    assert nueva not in agentring_gemini.scrub(f"fallo con {nueva} en la llamada")
