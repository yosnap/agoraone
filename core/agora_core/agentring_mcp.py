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

from . import calls_transport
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


def _wait_for(lines: queue.Queue, ident: int, seconds: float) -> dict:
    until = time.monotonic() + seconds
    while True:
        left = until - time.monotonic()
        if left <= 0:
            raise calls_transport.TransportError("agentring no respondió a tiempo.")
        try:
            raw = lines.get(timeout=left)
        except queue.Empty:
            raise calls_transport.TransportError("agentring no respondió a tiempo.") from None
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


def call_tool(target: Connection, data_dir: Path, name: str, arguments: dict, seconds: float = CALL_SECONDS) -> dict:
    """Llama a la herramienta `name` de `agentring mcp` y devuelve su resultado (dict). Una sola a la vez."""
    from . import agentring_process  # perezoso: ese módulo importa agentring_transport

    if not _LOCK.acquire(blocking=False):
        raise calls_transport.Busy(calls_transport.BUSY_MESSAGE)
    process = None
    try:
        binary = agentring_process.find_binary()
        if not binary:
            raise calls_transport.TransportError(agentring_process.MISSING)
        process = subprocess.Popen([binary, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=agentring_process.child_env(target, data_dir), start_new_session=not agentring_process.IS_WINDOWS)
        lines: queue.Queue = queue.Queue()
        threading.Thread(target=_read_lines, args=(process.stdout, lines), daemon=True).start()
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "AgoraOne", "version": "1"}}})
        _wait_for(lines, 1, HANDSHAKE_SECONDS)
        _send(process, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        answer = _wait_for(lines, 2, seconds)
        if isinstance(answer.get("error"), dict):
            raise calls_transport.TransportError("agentring no pudo hacer la llamada.")
        result = answer.get("result")
        return result if isinstance(result, dict) else {}
    finally:
        if process is not None:
            agentring_process.stop_process(process, 2.0)
        _LOCK.release()
