"""Notice of «resuelta»: when Central stops listing an alert that already reached the phone, the same channel says so once.

Fixed short text (type and name, nothing else; a private alert says only that one was resolved), never a call and without
buttons. It goes out only after a poll that came after the closing still did not list the alert at any level
(`resolved_confirmed_at`): if the alert comes back first, `_freeze` replaces the row and nothing is said. Only what closed
after the switch was turned on (`notifyResolvedSince`) and within the last 24 hours is announced. Each channel notifies once
(`resolved_telegram_at`, `resolved_phone_at`): sent or omitted (daily cap, filter) marks it; a busy phone or a failed send is
tried again on the next passes, up to MAX_TRIES, and then marked and logged as `-fallida`. These notices respect the daily cap
but never count for it (own rule `central_alerts_resolved`). The log keeps steps and types, never the text of the alert."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from . import agentring_outbound, alerts, calls_log, calls_rules, central_alerts_approve as approval, central_alerts_route as routing
from . import central_alerts_watch as watch
from .db import now

COLUMNS = {"telegram": "resolved_telegram_at", "phone": "resolved_phone_at"}
REACHED = {"telegram": "telegram_message_id IS NOT NULL", "phone": "phone_sent = 1"}  # it really reached that channel
TRIES = {"telegram": "resolved_telegram_tries", "phone": "resolved_phone_tries"}
HEAD = "Resuelta en Central"
RULE = "central_alerts_resolved"  # excluded from the daily count in `calls_log.sent_today`
MAX_TRIES = 3
WINDOW = timedelta(hours=24)


def text(connection: sqlite3.Connection, row: sqlite3.Row) -> str:
    errand = json.loads(row["errand"]) if row["errand"] else None
    name = routing.safe_name(row["name"], "la alerta")
    if row["private"] or routing._private(connection, name, (errand or {}).get("project"), (errand or {}).get("client")):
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
    """Closed and confirmed alerts of this channel not yet announced, closed after the switch was turned on and in the last 24 h."""
    since = (datetime.now(UTC) - WINDOW).strftime("%Y-%m-%dT%H:%M:%SZ")
    switched = watch.resolved_since(connection)
    return connection.execute(f"SELECT * FROM central_alert_watch WHERE closed_at IS NOT NULL AND closed_at >= ? AND closed_at >= ? AND resolved_confirmed_at IS NOT NULL AND screen_only = 0 "
                              f"AND state NOT IN ('sending', 'dismissed') AND {COLUMNS[channel]} IS NULL AND {REACHED[channel]} ORDER BY first_seen_at",
                              (since, switched or "")).fetchall()


def mark(connection: sqlite3.Connection, key: str, channel: str) -> None:
    connection.execute(f"UPDATE central_alert_watch SET {COLUMNS[channel]} = ? WHERE key = ?", (now(), key))


def over_cap(connection: sqlite3.Connection, chosen: dict, at: datetime, key: str, kind: str, step: str) -> bool:
    """True (and it is left in the log, marked) when the daily cap is reached."""
    if calls_log.sent_today(connection, at) < int(chosen["cap"]):
        return False
    channel = "telegram" if step.endswith("telegram") else "phone"
    mark(connection, key, channel)
    calls_log.record(connection, RULE, "message", "omitted", "tope diario")
    approval.log(connection, f"{step}-omitido", kind, "denied")
    connection.commit()
    return True


def retry(connection: sqlite3.Connection, row: sqlite3.Row, channel: str, step: str) -> None:
    """A busy phone or a failed send: tried again on the next pass; after MAX_TRIES it is marked and logged as failed."""
    column = TRIES[channel]
    if row[column] + 1 >= MAX_TRIES:
        mark(connection, row["key"], channel)
        approval.log(connection, f"{step}-fallida", row["kind"], "failed")
    else:
        connection.execute(f"UPDATE central_alert_watch SET {column} = {column} + 1 WHERE key = ?", (row["key"],))
    connection.commit()
