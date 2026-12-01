"""El MCP de la voz de las llamadas entrantes: cuatro herramientas, loopback, token por arranque y solo notas normales."""

import asyncio
import json
import socket
import time

import httpx
import pytest
from test_brain_mcp import SOURCE, folder, ref  # noqa: F401 - la carpeta de datos con notas normales, privadas y solo-local

from agora_core import calls_voice_mcp
from agora_core.brain_mcp import Brain
from agora_core.calls_voice_mcp import TOOLS, VoiceMcp, build_server, clean_motive, propose_callback
from agora_core.db import DB_NAME, connect


def tools_of(server):
    return asyncio.run(server.list_tools())


def call(server, name, arguments):
    return asyncio.run(server.call_tool(name, arguments))


def test_solo_existen_las_cuatro_herramientas(folder):
    server = build_server(Brain(folder, embedder=None), folder / DB_NAME)
    assert sorted(t.name for t in tools_of(server)) == sorted(TOOLS) and len(TOOLS) == 4
    readonly = {t.name: t.annotations.read_only_hint for t in tools_of(server)}
    assert [n for n, flag in readonly.items() if not flag] == ["proponer_devolver_llamada"]


def test_lo_privado_y_solo_en_este_mac_no_sale_por_el_mcp(folder):
    brain = Brain(folder, embedder=None)
    server = build_server(brain, folder / DB_NAME)
    found = call(server, "buscar_en_cerebro", {"consulta": "ponencia agentes"})
    text = str(found)
    assert "Ponencia" in text and "Diario" not in text and "Fiscal" not in text
    assert "íntima" not in text and "facturas" not in text
    for number in (2, 3):
        assert "no disponible" in str(call(server, "leer_nota", {"source": SOURCE, "ref": ref(number)})).lower()


def test_escucha_solo_en_loopback_y_pide_token(folder):
    voice = VoiceMcp(folder, embedder=None)
    url = voice.start()
    try:
        host, port = voice.address
        assert host == "127.0.0.1" and url == f"http://127.0.0.1:{port}/mcp"
        body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
        accept = {"Accept": "application/json, text/event-stream"}
        assert httpx.post(url, json=body, headers=accept).status_code == 401
        assert httpx.post(url, json=body, headers={**accept, "Authorization": "Bearer otro"}).status_code == 401
        good = httpx.post(url, json=body, headers={**accept, "Authorization": f"Bearer {voice.token}"})
        assert good.status_code == 200
    finally:
        voice.stop()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    assert voice.token == ""


def test_cada_arranque_tiene_su_token(folder):
    voice = VoiceMcp(folder, embedder=None)
    voice.start()
    first = voice.token
    voice.stop()
    voice.start()
    try:
        assert voice.token and voice.token != first
    finally:
        voice.stop()


def events(folder):
    connection = connect(folder / DB_NAME)
    try:
        return [dict(r) for r in connection.execute("SELECT kind, call_id, reason, text FROM calls_event ORDER BY id")]
    finally:
        connection.close()


def test_proponer_devolver_solo_deja_una_propuesta_sin_llamar(folder):
    class Boom:
        def __getattr__(self, name):
            raise AssertionError("el transporte no debe tocarse")
    result = propose_callback(folder / DB_NAME, "Quiere que le llame mañana por el presupuesto")
    assert result["propuesta"] == "guardada"
    assert events(folder) == [{"kind": "callback", "call_id": None, "reason": "Quiere que le llame mañana por el presupuesto", "text": None}]
    assert "Boom" not in calls_voice_mcp.__dict__ and Boom  # el módulo no importa ningún transporte
    assert "calls_transport" not in calls_voice_mcp.__dict__ and "agentring_transport" not in calls_voice_mcp.__dict__


def test_tope_por_hora_y_se_libera_despues(folder):
    database = folder / DB_NAME
    for n in range(calls_voice_mcp.PROPOSALS_PER_HOUR):
        assert "propuesta" in propose_callback(database, f"motivo {n}")
    assert "error" in propose_callback(database, "otra más")
    later = time.time() + calls_voice_mcp.HOUR + 60  # pasada la hora, vuelve a admitir
    assert "propuesta" in propose_callback(database, "otra más", lambda: later)
    assert len(events(folder)) == calls_voice_mcp.PROPOSALS_PER_HOUR + 1


def test_el_motivo_pierde_las_lineas_con_pinta_de_clave(folder):
    secret = "api_key = " + "sk-" + "x" * 30
    result = propose_callback(folder / DB_NAME, f"Llámame por lo del hosting\n{secret}\ny luego otra cosa")
    assert "propuesta" in result
    reason = events(folder)[0]["reason"]
    assert "sk-" not in reason and "hosting" in reason and "otra cosa" in reason
    assert clean_motive("x" * 1000) == "x" * calls_voice_mcp.MOTIVE_LIMIT
    assert "error" in propose_callback(folder / DB_NAME, "   ")


def test_la_herramienta_devuelve_error_si_se_pasa_del_tope(folder):
    server = build_server(Brain(folder, embedder=None), folder / DB_NAME, clock=time.time)
    for n in range(calls_voice_mcp.PROPOSALS_PER_HOUR):
        call(server, "proponer_devolver_llamada", {"motivo": f"m{n}"})
    with pytest.raises(Exception):  # noqa: B017 - ToolError
        call(server, "proponer_devolver_llamada", {"motivo": "una más"})


def test_buscar_y_leer_nota_no_devuelven_lineas_con_pinta_de_clave(folder):
    from agora_core.index import Note, upsert_notes  # noqa: PLC0415
    secret = "contrase" + "ña: abc12345xyz"
    connection = connect(folder / DB_NAME)
    upsert_notes(connection, SOURCE, "Vault", [Note(ref(9), "Accesos del hosting", "", "r", "x", f"Datos del hosting del cliente.\n{secret}\nRenovación en marzo.")])
    connection.close()
    server = build_server(Brain(folder, embedder=None), folder / DB_NAME)
    found = call(server, "buscar_en_cerebro", {"consulta": "hosting cliente"})
    note = call(server, "leer_nota", {"source": SOURCE, "ref": ref(9)})
    text = json.loads(note.content[0].text)["text"]
    assert "hosting" in text and "Renovación" in text
    assert "abc12345xyz" not in str(found) and "abc12345xyz" not in str(note)
