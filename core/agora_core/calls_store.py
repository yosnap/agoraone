"""Tablas del módulo Llamadas que llenan el sondeo y los envíos: eventos del relé y resultado de cada llamada.
Todo lo que entra aquí es dato, nunca instrucciones."""

import json
import logging
import sqlite3

from . import calls_transport
from .db import now, transaction

CURSOR_KEY = "calls.cursor"
log = logging.getLogger("agora.calls")
TEXT_LIMIT = 20000
REASON_LIMIT = 300


def get_cursor(connection: sqlite3.Connection) -> str | None:
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (CURSOR_KEY,)).fetchone()
    return json.loads(row["value"]) if row else None


def set_cursor(connection: sqlite3.Connection, cursor: str) -> None:
    connection.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (CURSOR_KEY, json.dumps(cursor)))


def save_events(connection: sqlite3.Connection, events: list[calls_transport.Event]) -> None:
    """Guarda los eventos (sin duplicar por cursor) y deja el cursor en el último, todo en una sola transacción: si algo
    falla, el cursor no avanza y el siguiente sondeo vuelve a pedir lo mismo."""
    last = None
    with transaction(connection):
        for event in events:
            if event.cursor is None:
                continue
            last = event.cursor
            if event.kind not in calls_transport.KINDS:
                continue  # solo avanza el cursor
            connection.execute(
                "INSERT OR IGNORE INTO calls_event (cursor, kind, call_id, at, reason, text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (event.cursor[:120], event.kind, event.call_id and event.call_id[:80], event.at, event.reason and event.reason[:REASON_LIMIT],
                 (event.text or event.transcript or None) and (event.text or event.transcript)[:TEXT_LIMIT], now()))
        if last is not None:
            set_cursor(connection, last)


def save_result(connection: sqlite3.Connection, call_id: str | None, rule: str, transcript: str | None, owner: str | None) -> None:
    """Guarda lo que devolvió una llamada hecha desde AgoraOne. Con transcripción y dueño (tarjeta de Watson) el turno
    de lectura se lanza solo; sin dueño (una regla) lo lanza el usuario desde la Bandeja. Sin transcripción no hay turno."""
    if not call_id:
        return
    try:
        _save_result(connection, call_id, rule, transcript, owner)
    except Exception as error:  # noqa: BLE001 - la llamada ya se hizo: guardar su resultado nunca la hace fallar
        connection.rollback()
        log.warning("Resultado de la llamada sin guardar: %s", type(error).__name__)


def _save_result(connection, call_id: str, rule: str, transcript: str | None, owner: str | None) -> None:
    text = (transcript or "").strip()[:TEXT_LIMIT]
    state = "done" if not text else "pending" if owner else "manual"
    connection.execute(
        "INSERT OR IGNORE INTO calls_result (call_id, owner, rule, transcript, created_at, turn_state) VALUES (?, ?, ?, ?, ?, ?)",
        (call_id[:80], owner, rule[:60], text, now(), state))
    if text:  # la entrada de la Bandeja nace de un evento: un resultado con transcripción crea el suyo
        connection.execute(
            "INSERT OR IGNORE INTO calls_event (cursor, kind, call_id, at, reason, text, created_at) VALUES (?, 'ended', ?, ?, NULL, NULL, ?)",
            (f"result:{call_id[:80]}", call_id[:80], now(), now()))
    connection.commit()
