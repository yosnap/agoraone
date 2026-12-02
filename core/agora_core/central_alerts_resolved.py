"""Notice of «resuelta»: when Central stops listing an alert that already reached the phone, the same channel says so once.

Fixed short text (type and name, nothing else; a private alert says only that one was resolved), never a call and without
buttons. It goes out only after a poll that came after the closing still did not list the alert (`resolved_confirmed_at`):
if the alert comes back first, `_freeze` replaces the row and nothing is said. Each channel notifies once
(`resolved_telegram_at`, `resolved_phone_at`), also when the daily cap leaves it out or the send fails. The log keeps steps
and types, never the text of the alert."""

import json
import sqlite3
from datetime import datetime

from . import agentring_outbound, alerts, calls_log, calls_rules, central_alerts_approve as approval, central_alerts_route as routing
from . import central_alerts_watch as watch
from .db import now

COLUMNS = {"telegram": "resolved_telegram_at", "phone": "resolved_phone_at"}
REACHED = {"telegram": "telegram_message_id IS NOT NULL", "phone": "phone_sent = 1"}  # it really reached that channel
HEAD = "Resuelta en Central"


def text(connection: sqlite3.Connection, row: sqlite3.Row) -> str:
    errand = json.loads(row["errand"]) if row["errand"] else None
    name = routing.safe_name(row["name"], "la alerta")
    if routing._private(connection, name, (errand or {}).get("project"), (errand or {}).get("client")) or (row["reason"] or "").startswith("El proyecto o su cliente es privado"):
        return f"{HEAD}."
    return f"{HEAD}: {agentring_outbound.KIND_WORDS.get(row['kind'], 'alerta de')} · {name}"


def allowed(connection: sqlite3.Connection, at: datetime) -> tuple[bool, dict]:
    """(can notify now, rule of Calls): off by default, and quiet hours wait unless critical alerts skip them."""
    config = watch.settings(connection)
    chosen = calls_rules.settings(connection)
    if not config["notifyResolved"] or (alerts.quiet(at, chosen) and not config["skipQuiet"]):
        return False, chosen
    return True, chosen


def due(connection: sqlite3.Connection, channel: str) -> list[sqlite3.Row]:
    return connection.execute(f"SELECT * FROM central_alert_watch WHERE closed_at IS NOT NULL AND resolved_confirmed_at IS NOT NULL AND screen_only = 0 "
                              f"AND {COLUMNS[channel]} IS NULL AND {REACHED[channel]} ORDER BY first_seen_at").fetchall()


def mark(connection: sqlite3.Connection, key: str, channel: str) -> None:
    connection.execute(f"UPDATE central_alert_watch SET {COLUMNS[channel]} = ? WHERE key = ?", (now(), key))


def over_cap(connection: sqlite3.Connection, chosen: dict, at: datetime, rule: str, key: str, kind: str, step: str) -> bool:
    """True (and it is left in the log, marked) when the daily cap is reached."""
    if calls_log.sent_today(connection, at) < int(chosen["cap"]):
        return False
    channel = "telegram" if step.endswith("telegram") else "phone"
    mark(connection, key, channel)
    calls_log.record(connection, rule, "message", "omitted", "tope diario")
    approval.log(connection, f"{step}-omitido", kind, "denied")
    connection.commit()
    return True
