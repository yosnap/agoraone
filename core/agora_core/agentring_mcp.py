"""Cliente MCP efímero de agentring para las llamadas de voz: lanza `agentring mcp` sin shell, con el entorno mínimo del
módulo, habla JSON-RPC por stdio (`initialize`, `notifications/initialized`, `tools/call`) en un hilo aparte con un tiempo
máximo y lo para al acabar. Solo una llamada a la vez: otra mientras hay una en curso es `Busy`. Las llamadas no se
reutilizan sobre el hijo supervisado porque este no tiene stdout."""

import json
import queue
import subprocess
import threading
import time
from pathlib import Path

from . import agentring_gemini, calls_transport
from .web_api import Connection

CALL_SECONDS = 600.0  # una llamada de voz dura minutos
HANDSHAKE_SECONDS = 20.0
MAX_LINE = 1_000_000
_LOCK = threading.Lock()


def _read_lines(stream, lines: queue.Queue) -> None:
    try:
        for raw in iter(lambda: stream.readline(MAX_LINE), b""):
            lines.put(raw)
    finally:
        lines.put(None)


ABANDONED = "Se dejó de esperar el resultado de la llamada: puede que siga en curso o que ya haya terminado."


def _wait_for(lines: queue.Queue, ident: int, seconds: float, late: str = "agentring no respondió a tiempo.") -> dict:
    until = time.monotonic() + seconds
    while True:
        left = until - time.monotonic()
        if left <= 0:
            raise calls_transport.TransportError(late)
        try:
            raw = lines.get(timeout=left)
        except queue.Empty:
            raise calls_transport.TransportError(late) from None
        if raw is None:
            raise calls_transport.TransportError("agentring se cerró sin responder.")
        try:
            message = json.loads(raw)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("id") == ident:
            return message


def _send(process: subprocess.Popen, message: dict) -> None:
    try:
        process.stdin.write((json.dumps(message) + "\n").encode())
        process.stdin.flush()
    except OSError:
        raise calls_transport.TransportError("agentring se cerró sin responder.") from None


def call_tool(target: Connection, data_dir: Path, name: str, arguments: dict, seconds: float = CALL_SECONDS,
              gemini_key: str | None = None) -> dict:
    """Llama a la herramienta `name` de `agentring mcp` y devuelve su resultado (dict). Una sola a la vez."""
    from . import agentring_process, modules  # perezoso: agentring_process importa agentring_transport
    from .db import DB_NAME, connect

    connection = connect(data_dir / DB_NAME)
    try:
        if not modules.state(connection)["llamadas"]:
            raise calls_transport.TransportError("El módulo Llamadas está apagado.")
    finally:
        connection.close()
    if not _LOCK.acquire(blocking=False):
        raise calls_transport.Busy(calls_transport.BUSY_MESSAGE)
    process = None
    try:
        binary = agentring_process.find_binary()
        if not binary:
            raise calls_transport.TransportError(agentring_process.MISSING)
        process = subprocess.Popen([binary, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=agentring_process.child_env(target, data_dir, gemini_key), start_new_session=not agentring_process.IS_WINDOWS)
        lines: queue.Queue = queue.Queue()
        threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True).start()
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "AgoraOne", "version": "1"}}})
        _wait_for(lines, 1, HANDSHAKE_SECONDS)
        _send(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        answer = _wait_for(lines, 2, seconds, ABANDONED)
        if isinstance(answer.get("error"), dict):
            detail = answer["error"].get("message")
            raise calls_transport.TransportError(agentring_gemini.explain(detail if isinstance(detail, str) else "", target.key, gemini_key))
        result = answer.get("result")
        return result if isinstance(result, dict) else {}
    finally:
        if process is not None:
            agentring_process.stop_process(process, 2.0)
        _LOCK.release()
