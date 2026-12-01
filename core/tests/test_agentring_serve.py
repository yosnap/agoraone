"""«Recibir llamadas»: el hijo `agentring serve --ai`, su log y las rutas del interruptor. Un ejecutable falso, sin red real."""

import json
import os
import stat
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_agentring import GEMINI, KEY, connected, relay, wait_for  # noqa: F401 - `relay` es una fixture
from test_assistant import MemorySecrets
from test_central_api import HEADERS, app_with

from agora_core import agentring_serve, modules
from agora_core.agentring_serve import ServeSupervisor, parse_line
from agora_core.calls_voice_mcp import TOOLS, VoiceMcp
from agora_core.db import DB_NAME, connect


def fake_serve(folder, seen, lines=(), exit_now=False):
    """`serve` anota sus argumentos y su entorno, escribe `lines` en stderr y se queda vivo (o sale al momento)."""
    script = folder / "agentring"
    script.write_text(f"""#!{sys.executable}
import json, os, sys, time, pathlib
args = sys.argv[1:]
agents = args[args.index("--agents") + 1] if "--agents" in args else ""
mode = oct(os.stat(agents).st_mode & 0o777) if agents and os.path.exists(agents) else None
pathlib.Path({str(seen)!r}).write_text(json.dumps({{"args": args, "home": os.environ.get("AGENTRING_HOME"),
    "gemini": bool(os.environ.get("GEMINI_API_KEY")), "agents": json.load(open(agents)) if agents else None, "mode": mode}}))
for line in {list(lines)!r}:
    print(line, file=sys.stderr, flush=True)
if {exit_now!r}:
    sys.exit(1)
time.sleep(600)
""")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def build(tmp_path, relay, **options):
    settings, secrets = connected(tmp_path, relay)
    secrets.put("agentring-gemini", GEMINI)
    voice = VoiceMcp(settings.data_dir, embedder=None)
    return settings, secrets, voice, options


def run_in_thread(sup):
    own = threading.Event()
    worker = threading.Thread(target=sup.run, args=(own,), daemon=True)
    worker.start()
    return own, worker


def test_parser_de_lineas_validas_invalidas_y_de_formato_cambiado():
    assert parse_line("agentring 0.2.0 serving; relay https://relay.example") == ("serving", ())
    assert parse_line("INFO call c-123: completed, 42 s, 7 turns") == ("ended", ("c-123", "completed", 42))
    assert parse_line("call x9: hung up, 0 s, 0 turns") == ("ended", ("x9", "hung up", 0))
    assert parse_line("relay closed 4409: another agentring daemon is using this API key") == ("other", ())
    for rare in ("", "call: sin formato", "call c1: ok, mucho s, 3 turns", "Llamada c1 terminada tras 4 segundos", "\x00\xff", "call " + "x" * 500):
        assert parse_line(rare) is None


def test_el_log_solo_guarda_hora_duracion_y_final_nunca_texto(tmp_path):
    sup = ServeSupervisor(tmp_path, MemorySecrets(), voice=None)
    connect(tmp_path / DB_NAME).close()
    from agora_core.db import migrate
    database = connect(tmp_path / DB_NAME)
    migrate(database)
    database.close()
    sup.home.mkdir(parents=True)
    sup.log_path.write_text("agentring 0.2.0 serving; relay https://r\n"
                            "usuario dijo: mi clave es hunter2 y el pedido 5\n"
                            "call c-1: completed, 12 s, 3 turns\n"
                            "call c-2: hangup, 5 s, 1 turns\n"
                            "formato nuevo raro sin salto")
    sup.read_log()
    sup.read_log()  # releer no duplica
    database = connect(tmp_path / DB_NAME)
    rows = [dict(r) for r in database.execute("SELECT * FROM calls_incoming ORDER BY call_id")]
    database.close()
    assert [(r["call_id"], r["duration_s"], r["end_reason"]) for r in rows] == [("c-1", 12, "completed"), ("c-2", 5, "hangup")]
    assert "hunter2" not in json.dumps(rows) and set(rows[0]) == {"call_id", "ended_at", "duration_s", "end_reason"}


def test_un_formato_de_log_cambiado_no_rompe_ni_guarda_nada(tmp_path):
    from agora_core.db import migrate
    database = connect(tmp_path / DB_NAME)
    migrate(database)
    database.close()
    sup = ServeSupervisor(tmp_path, MemorySecrets(), voice=None)
    sup.home.mkdir(parents=True)
    sup.log_path.write_text("{\"event\": \"call_end\", \"id\": 1}\nCALL 1 ENDED\n")
    sup.read_log()
    database = connect(tmp_path / DB_NAME)
    assert database.execute("SELECT count(*) FROM calls_incoming").fetchone()[0] == 0
    database.close()


def test_arranca_con_su_config_privada_y_se_para_sin_dejar_huerfanos(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    seen = tmp_path / "seen.json"
    binary = fake_serve(tmp_path, seen, ["agentring 0.2.0 serving; relay x", "call c-9: completed, 30 s, 4 turns"])
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    assert sup.enabled() is False
    sup.set_enabled(True)
    own, worker = run_in_thread(sup)
    try:
        assert wait_for(lambda: sup.status()["state"] == "connected" and seen.exists())
        data = json.loads(seen.read_text())
        assert data["args"][:2] == ["serve", "--ai"] and "--instructions" in data["args"]
        assert data["home"] == str(settings.data_dir / "agentring-serve") and data["gemini"] is True
        assert data["mode"] == "0o600" and oct(sup.home.stat().st_mode & 0o777) == "0o700"
        (server,) = data["agents"]["mcp"]
        assert server["url"].startswith("http://127.0.0.1:") and server["tools"] == list(TOOLS)
        assert server["headers"]["Authorization"] == f"Bearer {voice.token}"
        assert oct(sup.log_path.stat().st_mode & 0o777) == "0o600"
        assert wait_for(lambda: sup.status()["calls"])
        assert sup.status()["calls"][0]["durationSeconds"] == 30
        pid = int(sup.pid_file.read_text().splitlines()[0])
    finally:
        own.set()
        worker.join(10)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not sup.agents_file.exists() and not sup.pid_file.exists() and voice.token == ""
    assert sup.status()["running"] is False


def test_apagar_el_interruptor_o_el_modulo_para_el_hijo(tmp_path, relay, monkeypatch):
    settings, secrets, voice, _ = build(tmp_path, relay)
    seen = tmp_path / "seen.json"
    binary = fake_serve(tmp_path, seen, ["agentring 0.2.0 serving; relay x"])
    monkeypatch.setattr(modules, "CHECK_EVERY", 0.05)
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    sup.set_enabled(True)
    stop = threading.Event()
    database = connect(settings.data_dir / DB_NAME)
    threading.Thread(target=modules.gated, args=("llamadas", lambda: connect(settings.data_dir / DB_NAME), sup.run, stop), daemon=True).start()
    try:
        time.sleep(0.4)
        assert not seen.exists(), "con el módulo apagado no hay proceso"
        modules.save(database, {"llamadas": True})
        assert wait_for(lambda: sup.status()["running"])
        sup.set_enabled(False)
        assert wait_for(lambda: not sup.status()["running"], 10)
        sup.set_enabled(True)
        assert wait_for(lambda: sup.status()["running"])
        modules.save(database, {"llamadas": False})
        assert wait_for(lambda: not sup.status()["running"], 10)
    finally:
        stop.set()
        sup.shutdown()
    assert voice.token == ""


def test_reintentos_agotados_dejan_el_estado_en_error(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    binary = fake_serve(tmp_path, tmp_path / "seen.json", exit_now=True)
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=1, poll=0.05, retry=0.05, max_failures=2)
    sup.set_enabled(True)
    own, worker = run_in_thread(sup)
    try:
        assert wait_for(lambda: sup.status()["state"] == "error", 15)
        assert sup.status()["running"] is False and sup.status()["message"]
        time.sleep(0.4)
        assert sup.status()["state"] == "error", "no reintenta sin fin"
    finally:
        own.set()
        worker.join(10)


def test_sin_clave_de_gemini_o_sin_conector_no_se_puede_encender(tmp_path, relay):
    settings, secrets = connected(tmp_path, relay)
    binary = fake_serve(tmp_path, tmp_path / "seen.json")
    sup = ServeSupervisor(settings.data_dir, secrets, VoiceMcp(settings.data_dir, embedder=None), binary=lambda: binary)
    assert sup.blocker() == agentring_serve.agentring_gemini.MISSING_KEY and sup.status()["canEnable"] is False
    secrets.put("agentring-gemini", GEMINI)
    assert sup.blocker() is None
    assert ServeSupervisor(settings.data_dir, secrets, None, binary=lambda: None).blocker() is not None


def test_aviso_si_otro_serve_usa_la_misma_clave(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    binary = fake_serve(tmp_path, tmp_path / "seen.json", ["relay closed 4409: another agentring daemon with the same API key"])
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    sup.set_enabled(True)
    own, worker = run_in_thread(sup)
    try:
        assert wait_for(lambda: sup.status()["otherServe"] is True)
    finally:
        own.set()
        worker.join(10)


def test_rutas_del_interruptor(tmp_path, relay):
    secrets = MemorySecrets()
    settings, app = app_with(tmp_path, secrets)
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        state = client.get("/agentring/receive", headers=HEADERS)
        assert state.status_code == 200 and state.json()["enabled"] is False and state.json()["canEnable"] is False
        assert client.put("/agentring/receive", json={"enabled": "si"}, headers=HEADERS).status_code == 400
        database = connect(settings.data_dir / DB_NAME)
        modules.save(database, {"llamadas": False})
        assert client.put("/agentring/receive", json={"enabled": True}, headers=HEADERS).status_code == 409
        modules.save(database, {"llamadas": True})
        blocked = client.put("/agentring/receive", json={"enabled": True}, headers=HEADERS)
        assert blocked.status_code == 409, "sin relé ni clave de Gemini no se enciende"
        assert client.put("/agentring/receive", json={"enabled": False}, headers=HEADERS).status_code == 200
        database.close()


def test_propuesta_de_la_voz_se_convierte_en_tarjeta_sin_llamar(tmp_path):
    from agora_core.calls_voice_mcp import propose_callback
    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        database = connect(settings.data_dir / DB_NAME)
        modules.save(database, {"llamadas": True})
        propose_callback(settings.data_dir / DB_NAME, "Llámame por el presupuesto")
        event = database.execute("SELECT id FROM calls_event WHERE kind = 'callback'").fetchone()["id"]
        done = client.post(f"/calls/summaries/{event}/callback-proposal", headers=HEADERS)
        assert done.status_code == 200 and done.json()["text"] == "Llámame por el presupuesto" and done.json()["proposalId"]
        assert client.post("/calls/summaries/99999/callback-proposal", headers=HEADERS).status_code == 404
        modules.save(database, {"llamadas": False})
        assert client.post(f"/calls/summaries/{event}/callback-proposal", headers=HEADERS).status_code == 409
        database.close()
