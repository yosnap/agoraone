"""Registro de lo enviado al móvil: fecha, regla, tipo y estado, nunca el texto (tabla `calls_log`)."""

import sqlite3
from datetime import UTC, datetime

from .db import now


def record(connection: sqlite3.Connection, rule: str, kind: str, status: str, motive: str | None = None, call_id: str | None = None) -> None:
    connection.execute("INSERT INTO calls_log (at, rule, kind, status, motive, call_id) VALUES (?, ?, ?, ?, ?, ?)",
                       (now(), rule[:60], kind, status, (motive or None) and motive[:120], call_id))
    connection.commit()


def sent_today(connection: sqlite3.Connection, day: datetime) -> int:
    """Envíos de hoy de las reglas automáticas: lo que el usuario confirma a mano desde una tarjeta (regla «watson») no cuenta para el tope; tampoco los avisos de «resuelta», que respetan el tope pero no lo gastan."""
    start = day.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    row = connection.execute("SELECT COUNT(*) AS n FROM calls_log WHERE status = 'sent' AND rule NOT IN ('watson', 'central_alerts_reply', 'central_alerts_resolved') AND at >= ?", (start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),)).fetchone()
    return row["n"]


def recent(connection: sqlite3.Connection, limit: int = 30) -> list[dict]:
    return [dict(r) for r in connection.execute("SELECT at, rule, kind, status, motive FROM calls_log ORDER BY id DESC LIMIT ?", (limit,))]


PAGE_SIZE = 10


def page(connection: sqlite3.Connection, number: int, size: int = PAGE_SIZE) -> dict:
    """Una página del registro, la más reciente primero. Si `number` pasa del total devuelve la última página."""
    total = connection.execute("SELECT COUNT(*) AS n FROM calls_log").fetchone()["n"]
    pages = max(1, -(-total // size))
    current = min(max(1, number), pages)
    rows = [dict(r) for r in connection.execute("SELECT at, rule, kind, status, motive FROM calls_log ORDER BY id DESC LIMIT ? OFFSET ?", (size, (current - 1) * size))]
    return {"rows": rows, "page": current, "pages": pages, "total": total}
