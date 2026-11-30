"""Reglas del módulo Llamadas: qué avisa al móvil sin que nadie lo pida, y cómo.

Todo está apagado por defecto: activar una regla en Ajustes cuenta como confirmación de esos avisos (decisión del
usuario, 30/11/2026), con tope diario y horario de silencio. Las reglas solo ven lo de nivel normal (los avisos se piden
con `audience="external"`), pasan por el filtro de salida `agentring_outbound` y hablan con el transporte solo por el
contrato `calls_transport`. Cada envío se registra (fecha, regla, tipo, estado), nunca su texto."""

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta

from . import agentring_outbound, alerts, calls_log, calls_transport
from .db import DB_NAME, connect, now as utc_now, transaction

SETTING = "calls.rules"
MODES = ("message", "call")
HOUR = r"([01]\d|2[0-3]):[0-5]\d"
ORDER_WAIT = timedelta(minutes=30)
TICK_SECONDS = 60.0
RULES = {"meetings": "Reuniones que van a empezar", "commitments": "Compromisos de hoy o mañana en el correo",
         "orders": "Encargos a un bot sin respuesta", "daily": "Resumen del día"}
DEFAULTS = {**{name: {"on": False, "mode": "message"} for name in RULES}, "cap": 5, "quietFrom": "22:00", "quietTo": "08:00"}
DEFAULTS["daily"] = {"on": False, "mode": "message", "hour": "08:30"}
log = logging.getLogger("agora.calls")


def settings(connection: sqlite3.Connection) -> dict:
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    found = {name: {**DEFAULTS[name], **{k: v for k, v in (saved.get(name) or {}).items() if k in DEFAULTS[name]}} for name in RULES}
    for key in ("cap", "quietFrom", "quietTo"):
        found[key] = saved.get(key, DEFAULTS[key])
    return found


def save_settings(connection: sqlite3.Connection, changes: dict) -> dict:
    with transaction(connection):
        merged = settings(connection)
        for name in RULES:
            if name in changes:
                merged[name] = {**merged[name], **changes[name]}
        for key in ("cap", "quietFrom", "quietTo"):
            if key in changes:
                merged[key] = changes[key]
        connection.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                           (SETTING, json.dumps(merged)))
    return merged


def _delivered(connection: sqlite3.Connection, key: str) -> bool:
    return connection.execute("SELECT 1 FROM alert_delivered WHERE key = ?", (key,)).fetchone() is not None


def _mark(connection: sqlite3.Connection, key: str) -> None:
    connection.execute("INSERT OR IGNORE INTO alert_delivered (key, delivered_at) VALUES (?, ?)", (key, utc_now()))
    connection.commit()


def deliver(connection: sqlite3.Connection, transport: calls_transport.Transport, rule: str, mode: str, title: str, body: str,
            level: str = "normal") -> str:
    """Pasa por el filtro, envía y registra. Devuelve el estado: sent, omitted, busy o failed."""
    outcome = agentring_outbound.check(f"{title}\n{body}".strip() if mode == "message" else body or title, title, level)
    if not outcome.ok:
        calls_log.record(connection, rule, mode, "omitted", outcome.motive)
        return "omitted"
    try:
        if mode == "call":
            result = transport.call(outcome.reason or outcome.text[:200], outcome.text)
            calls_log.record(connection, rule, "call", "sent", call_id=result.call_id)
        else:
            transport.send_message(outcome.text)
            calls_log.record(connection, rule, "message", "sent")
        return "sent"
    except calls_transport.Busy:
        calls_log.record(connection, rule, mode, "busy")
        return "busy"
    except calls_transport.NoDevices:
        calls_log.record(connection, rule, mode, "failed", "sin móviles")
    except Exception as error:  # noqa: BLE001 - el motivo es el tipo, nunca el texto del error
        calls_log.record(connection, rule, mode, "failed", type(error).__name__)
    return "failed"


def _candidates(connection: sqlite3.Connection, chosen: dict, at: datetime) -> list[tuple[str, str, str, str]]:
    """(regla, clave de no repetir, título, cuerpo) de lo que ahora merece un aviso, solo de nivel normal."""
    found: list[tuple[str, str, str, str]] = []
    wanted = {"meetings": "meeting", "commitments": "commitment"}
    if any(chosen[name]["on"] for name in wanted) or chosen["daily"]["on"]:
        collected = alerts.collect(connection, at, audience="external", respect=False)
        for alert in collected["alerts"]:
            rule = next((name for name, kind in wanted.items() if kind == alert["kind"]), None)
            if rule and chosen[rule]["on"]:
                found.append((rule, f"calls:{rule}:{alert['key']}", alert["title"], alert["body"]))
        daily = chosen["daily"]
        if daily["on"] and collected["morning"] and at.hour * 60 + at.minute >= int(daily["hour"][:2]) * 60 + int(daily["hour"][3:]):
            found.append(("daily", f"calls:daily:{at.date().isoformat()}", "Tu día en AgoraOne", collected["morning"]["body"]))
    if chosen["orders"]["on"]:
        before = (at - ORDER_WAIT).astimezone().strftime("%Y-%m-%dT%H:%M:%SZ")
        for row in connection.execute("SELECT message_id, bot_name, subject FROM orca_bot_request WHERE answered_at IS NULL AND created_at <= ?", (before,)):
            found.append(("orders", f"calls:orders:{row['message_id']}", f"Sin respuesta de {row['bot_name']}", row["subject"]))
    return found


def tick(connection: sqlite3.Connection, transport: calls_transport.Transport, at: datetime | None = None) -> int:
    """Una pasada: evalúa las reglas y envía lo debido. Devuelve cuántos envíos hizo."""
    at = (at or datetime.now()).astimezone()
    chosen = settings(connection)
    if not any(chosen[name]["on"] for name in RULES) or alerts.quiet(at, chosen):
        return 0
    sent = 0
    for rule, key, title, body in _candidates(connection, chosen, at):
        if _delivered(connection, key):
            continue
        if calls_log.sent_today(connection, at) >= int(chosen["cap"]):
            calls_log.record(connection, rule, chosen[rule]["mode"], "omitted", "tope diario")
            _mark(connection, key)
            continue
        status = deliver(connection, transport, rule, chosen[rule]["mode"], title, body)
        if status != "busy":  # una llamada en curso se reintenta en la siguiente pasada
            _mark(connection, key)
        sent += status == "sent"
    return sent


def run(own: threading.Event, settings_dir, make_transport, seconds: float = TICK_SECONDS) -> None:
    """El hilo del módulo: una pasada por minuto hasta que `own` se activa (módulo apagado o cierre)."""
    while not own.is_set():
        try:
            transport = make_transport()
            if transport is not None:
                connection = connect(settings_dir / DB_NAME)
                try:
                    tick(connection, transport)
                finally:
                    connection.close()
        except Exception as error:  # noqa: BLE001
            log.warning("Regla de Llamadas: %s", type(error).__name__)
        own.wait(seconds)
