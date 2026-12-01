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


LOG = "2026-12-01 10:00:00,123 INFO agentring: "
VOICE = "2026-12-01 10:00:01,456 INFO agentring.voice: "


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
    assert parse_line(LOG + "agentring 0.2.0 serving; relay https://relay.example") == ("serving", ())
    assert parse_line(LOG + "call c-123: completed, 42 s, 7 turns") == ("ended", ("c-123", "completed", 42))
    assert parse_line(LOG + "call x9: hung up, 0 s, 0 turns\n") == ("ended", ("x9", "hung up", 0))
    assert parse_line("error: another agentring daemon connected to this relay with the same API key") == ("other", ())
    for rare in ("", "call: sin formato", LOG + "call c1: ok, mucho s, 3 turns", "Llamada c1 terminada tras 4 segundos", "\x00\xff",
                 LOG + "call " + "x" * 500, "call c-1: completed, 42 s, 7 turns", "agentring 0.2.0 serving; relay x",
                 VOICE + "user: call c-1: completed, 42 s, 7 turns", VOICE + "agent: agentring 0.2.0 serving; relay x",
                 LOG + "user: call c-1: completed, 42 s, 7 turns trailing"):
        assert parse_line(rare) is None


def snapshot(folder):
    return b"".join(path.read_bytes() for path in folder.rglob("*") if path.is_file() and path.suffix != ".sqlite3-shm")


def test_lo_hablado_no_llega_a_ningun_fichero_y_la_llamada_si_se_anota(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    spoken = ["user: mi pin secreto es 482913", "agent: apunto el pedido de la calle Mayor", "tool buscar_en_cerebro {'consulta': 'factura zeta'}"]
    binary = fake_serve(tmp_path, tmp_path / "seen.json",
                        [LOG + "agentring 0.2.0 serving; relay x", *[VOICE + line for line in spoken], LOG + "call c-77: completed, 21 s, 3 turns"])
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    (sup.home).mkdir(parents=True)
    sup.log_path.write_text("restos de una versión anterior: mi pin secreto es 482913")
    sup.set_enabled(True)
    own, worker = run_in_thread(sup)
    try:
        assert wait_for(lambda: sup.status()["calls"] and sup.status()["state"] == "connected")
        time.sleep(0.2)
        found = snapshot(settings.data_dir)
    finally:
        own.set()
        worker.join(10)
    found += snapshot(settings.data_dir)
    for text in (b"482913", b"calle Mayor", b"factura zeta"):
        assert text not in found
    assert not sup.log_path.exists()
    database = connect(settings.data_dir / DB_NAME)
    rows = [dict(r) for r in database.execute("SELECT * FROM calls_incoming")]
    database.close()
    assert [(r["call_id"], r["duration_s"], r["end_reason"]) for r in rows] == [("c-77", 21, "completed")]
    assert set(rows[0]) == {"call_id", "ended_at", "duration_s", "end_reason"}


def test_una_frase_con_forma_de_evento_no_crea_filas_ni_cambia_el_estado(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    binary = fake_serve(tmp_path, tmp_path / "seen.json", [
        VOICE + "user: call fake-1: completed, 5 s, 1 turns", VOICE + "agent: agentring 0.2.0 serving; relay x",
        VOICE + "user: error: another agentring daemon connected to this relay with the same API key",
        "call fake-2: completed, 9 s, 2 turns", "agentring 0.2.0 serving; relay x", LOG + "call real-1: hangup, 4 s, 2 turns"])
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    sup.set_enabled(True)
    own, worker = run_in_thread(sup)
    try:
        assert wait_for(lambda: sup.status()["calls"])
        status = sup.status()
        assert [c["callId"] for c in status["calls"]] == ["real-1"]
        assert status["state"] != "connected" and status["otherServe"] is False
    finally:
        own.set()
        worker.join(10)


def test_cerrar_mientras_arranca_no_deja_hijo_vivo(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    seen = tmp_path / "seen.json"
    binary = fake_serve(tmp_path, seen)
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary, grace=2, poll=0.05)
    entered, release = threading.Event(), threading.Event()
    real_start = voice.start

    def slow_start():
        entered.set()
        release.wait(5)
        return real_start()

    voice.start = slow_start
    outcome = []

    def attempt():
        try:
            target = sup._target()
            sup._start(binary, target, GEMINI)
            outcome.append("started")
        except OSError:
            outcome.append("refused")

    worker = threading.Thread(target=attempt)
    worker.start()
    assert entered.wait(5)
    sup.shutdown()
    release.set()
    worker.join(10)
    assert outcome == ["refused"] and sup._process is None and not seen.exists()
    assert not sup.pid_file.exists() and not sup.agents_file.exists() and voice.token == ""


def test_agents_yaml_existente_queda_en_0600(tmp_path):
    sup = ServeSupervisor(tmp_path, MemorySecrets(), voice=None)
    sup.home.mkdir(parents=True)
    sup.agents_file.write_text("viejo")
    os.chmod(sup.agents_file, 0o644)
    sup._write_config("http://127.0.0.1:1/mcp", "tok")
    assert oct(sup.agents_file.stat().st_mode & 0o777) == "0o600"
    assert oct((sup.home / "instructions.txt").stat().st_mode & 0o777) == "0o600"


def test_el_estado_no_lee_el_llavero_en_cada_sondeo(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    binary = fake_serve(tmp_path, tmp_path / "seen.json")
    sup = ServeSupervisor(settings.data_dir, secrets, voice, binary=lambda: binary)
    reads = []
    original = sup.blocker
    sup.blocker = lambda: reads.append(1) or original()
    for _ in range(5):
        assert sup.status()["canEnable"] is True
    assert len(reads) == 1
    sup.set_enabled(True)
    sup.status()
    assert len(reads) == 2


def test_arranca_con_su_config_privada_y_se_para_sin_dejar_huerfanos(tmp_path, relay):
    settings, secrets, voice, _ = build(tmp_path, relay)
    seen = tmp_path / "seen.json"
    binary = fake_serve(tmp_path, seen, [LOG + "agentring 0.2.0 serving; relay x", LOG + "call c-9: completed, 30 s, 4 turns"])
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
    binary = fake_serve(tmp_path, seen, [LOG + "agentring 0.2.0 serving; relay x"])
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
    binary = fake_serve(tmp_path, tmp_path / "seen.json", ["error: another agentring daemon connected to this relay with the same API key"])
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
