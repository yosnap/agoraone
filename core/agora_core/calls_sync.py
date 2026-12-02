"""Sondeo del módulo Llamadas: pide al transporte lo nuevo (perdidas, rechazadas, mensajes) y lo guarda en
`calls_event`. Corre solo con el módulo encendido y el conector configurado; el cursor vive en `setting` y avanza
solo cuando lo recibido ya está guardado."""

import logging
import threading

from . import calls_store, calls_transport
from .db import DB_NAME, connect

log = logging.getLogger("agora.calls")
POLL_SECONDS = 20.0


def poll(connection, transport: calls_transport.Transport) -> int:
    """Una pasada: devuelve cuántos eventos nuevos guardó. Si guardar falla, el cursor se queda donde estaba."""
    events = transport.events(calls_store.get_cursor(connection))
    if not events:
        return 0
    before = connection.execute("SELECT COUNT(*) AS n FROM calls_event").fetchone()["n"]
    calls_store.save_events(connection, events)
    return connection.execute("SELECT COUNT(*) AS n FROM calls_event").fetchone()["n"] - before


def run(own: threading.Event, settings_dir, make_transport, seconds: float = POLL_SECONDS) -> None:
    while not own.is_set():
        try:
            transport = make_transport()
            if transport is not None:
                connection = connect(settings_dir / DB_NAME)
                try:
                    poll(connection, transport)
                    from . import central_alerts_agentring  # aquí dentro: ese módulo usa calls_rules
                    central_alerts_agentring.handle_replies(connection, transport)
                finally:
                    connection.close()
        except Exception as error:  # noqa: BLE001 - el motivo es el tipo, nunca el texto
            log.warning("Sondeo de Llamadas: %s", type(error).__name__)
        own.wait(seconds)
