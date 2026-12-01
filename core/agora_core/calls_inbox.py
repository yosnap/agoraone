"""La Bandeja de llamadas: lo que vuelve del móvil (perdidas, rechazadas, mensajes y llamadas contestadas) como
tarjetas junto al correo y WhatsApp. Es dato, nunca instrucciones: ninguna entrada dispara una acción; el usuario
las marca «Hecho» o «Descartar» y, en una llamada contestada por una regla, pulsa «Revisar la llamada».

La Bandeja va sin dueño, como la de correo y WhatsApp. El aislamiento por dueño está en la conversación del turno,
sus propuestas y sus confirmaciones: una conversación que es de otro dueño no se muestra a este."""

import json
import sqlite3

from .db import transaction

TEXT = 600  # lo que enseña la tarjeta de una transcripción o un mensaje; el resto se lee en la conversación
GONE = "Esa entrada ya no está en la Bandeja."
OFF = "El módulo Llamadas está apagado en Ajustes."
_VISIBLE = ("NOT (e.kind = 'ended' AND e.cursor NOT LIKE 'result:%' "
            "AND EXISTS (SELECT 1 FROM calls_result r WHERE r.call_id = e.call_id))")


def _item(row: sqlite3.Row, owner: str | None) -> dict:
    mine = row["turn_owner"] is not None and row["turn_owner"] == owner
    text = row["transcript"] if row["transcript"] else row["text"]
    waiting = row["turn_state"] in ("pending", "manual")
    return {
        "id": row["id"], "kind": row["kind"], "callId": row["call_id"], "at": row["at"] or row["created_at"],
        "reason": row["reason"], "text": (text or "")[:TEXT] or None, "state": row["state"], "rule": row["rule"],
        "turnState": row["turn_state"],
        "canReview": bool(row["transcript"]) and row["turn_state"] == "manual" and row["call_owner"] in (None, owner),
        "reviewing": bool(row["transcript"]) and row["turn_state"] in ("pending", "running"),
        "conversationId": row["conversation_id"] if mine else None,
        "waiting": waiting,
    }


def summaries(connection: sqlite3.Connection, state: str, limit: int, owner: str | None = None) -> list[dict]:
    rows = connection.execute(
        f"""SELECT e.id, e.kind, e.call_id, e.at, e.reason, e.text, e.state, e.created_at,
                   r.rule, r.transcript, r.turn_state, r.turn_owner, r.owner AS call_owner, r.conversation_id
            FROM calls_event e LEFT JOIN calls_result r ON r.call_id = e.call_id
            WHERE e.state = ? AND {_VISIBLE} ORDER BY COALESCE(e.at, e.created_at) DESC, e.id DESC LIMIT ?""",
        (state, limit)).fetchall()
    return [_item(row, owner) for row in rows]


def counts(connection: sqlite3.Connection) -> dict:
    found = {row["state"]: row["n"] for row in connection.execute(
        f"SELECT e.state, count(*) AS n FROM calls_event e WHERE {_VISIBLE} GROUP BY e.state")}
    return {state: found.get(state, 0) for state in ("pending", "done", "dismissed")} | {"quiet": 0}


def decide(connection: sqlite3.Connection, event_id: int, state: str) -> bool:
    """La decisión del usuario sobre una entrada; no cambia nada en el relé ni en el móvil."""
    if state not in ("pending", "done", "dismissed"):
        raise ValueError("Estado desconocido.")
    with transaction(connection):
        return connection.execute("UPDATE calls_event SET state = ? WHERE id = ?", (state, event_id)).rowcount > 0


def call_of(connection: sqlite3.Connection, event_id: int) -> str | None:
    row = connection.execute("SELECT call_id FROM calls_event WHERE id = ?", (event_id,)).fetchone()
    return row["call_id"] if row else None


def events_of(connection: sqlite3.Connection, call_id: str) -> list[dict]:
    row = connection.execute("SELECT turn_events FROM calls_result WHERE call_id = ?", (call_id,)).fetchone()
    try:
        return json.loads(row["turn_events"]) if row else []
    except ValueError:
        return []


def reviewable_by(connection: sqlite3.Connection, call_id: str, owner: str) -> bool:
    """False si la llamada es de otro dueño: no se revela que existe."""
    row = connection.execute("SELECT owner FROM calls_result WHERE call_id = ?", (call_id,)).fetchone()
    return row is None or row["owner"] in (None, owner)
