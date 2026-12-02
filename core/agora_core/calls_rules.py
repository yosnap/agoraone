"""Reglas del módulo Llamadas: qué avisa al móvil sin que nadie lo pida, y cómo.

Todo está apagado por defecto: activar una regla en Ajustes cuenta como confirmación de esos avisos (decisión del
usuario, 30/11/2026), con tope diario y horario de silencio. Las reglas solo ven lo de nivel normal (los avisos se piden
con `audience="external"`), pasan por el filtro de salida `agentring_outbound` y hablan con el transporte solo por el
contrato `calls_transport`. Cada envío se registra (fecha, regla, tipo, estado), nunca su texto."""

import json
import logging
import sqlite3
import threading
from datetime import datetime

from . import agentring_outbound, alerts, calls_log, calls_pending, calls_store, calls_transport
from . import modules
from .db import DB_NAME, connect, now as utc_now, transaction

SETTING = "calls.rules"
MODES = ("message", "call")
HOUR = r"([01]\d|2[0-3]):[0-5]\d"
MAX_ATTEMPTS = 3  # reintentos de un mismo aviso que falla antes de darlo por perdido
TICK_SECONDS = 60.0
RULES = {"meetings": "Reuniones que van a empezar", "commitments": "Compromisos de hoy o mañana en el correo",
         "orders": "Encargos que esperan confirmación", "daily": "Resumen del día", "central_alerts": "Alertas críticas de Central"}
DEFAULTS = {**{name: {"on": False, "mode": "message"} for name in RULES}, "cap": 5, "quietFrom": "22:00", "quietTo": "08:00"}
DEFAULTS["daily"] = {"on": False, "mode": "message", "hour": "08:30"}
# Con llamada, el motivo y el texto son frases fijas de AgoraOne: nunca el título de un evento ni el asunto de un correo.
CALL_REASONS = {"meetings": "Reunión próxima", "commitments": "Compromiso próximo", "orders": "Algo espera tu confirmación",
                "daily": "Resumen del día", "central_alerts": "Alerta crítica en Central"}
CALL_PHRASES = {"meetings": "Tienes una reunión que empieza en unos minutos. Mira la agenda en AgoraOne.",
                "commitments": "Tienes un plazo de un correo para hoy o mañana. Míralo en la Bandeja de AgoraOne."}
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
            level: str = "normal", call_text: str | None = None) -> str:
    """Pasa por el filtro, envía y registra. Devuelve el estado: sent, omitted, busy, off o failed. Repite la
    comprobación del módulo antes de actuar. Un aviso de más de 4000 caracteres se recorta con «…»."""
    if not modules.state(connection)["llamadas"]:
        return "off"
    if mode == "call":
        text, reason = call_text or body or title, CALL_REASONS.get(rule, "Aviso de AgoraOne")
    else:
        text, reason = f"{title}\n{body}".strip(), title
        if len(text) > agentring_outbound.TEXT_LIMIT:
            text = text[:agentring_outbound.TEXT_LIMIT - 1].rstrip() + "…"
    outcome = agentring_outbound.check(text, reason, level)
    if not outcome.ok:
        calls_log.record(connection, rule, mode, "omitted", outcome.motive)
        return "omitted"
    try:
        if mode == "call":
            result = transport.call(outcome.reason or outcome.text[:200], outcome.text)
            calls_log.record(connection, rule, "call", "sent", call_id=result.call_id)
            calls_store.save_result(connection, result.call_id, rule, result.summary, None)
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


def _candidates(connection: sqlite3.Connection, chosen: dict, at: datetime) -> list[tuple[str, str, str, str, str | None]]:
    """(regla, clave de no repetir, título, cuerpo, texto fijo para llamada) de lo que ahora merece un aviso, solo de
    nivel normal. Los plazos se miden con relojes absolutos (`time.time`), nunca con horas locales."""
    found: list[tuple[str, str, str, str, str | None]] = []
    wanted = {"meetings": "meeting", "commitments": "commitment"}
    if any(chosen[name]["on"] for name in wanted) or chosen["daily"]["on"]:
        collected = alerts.collect(connection, at, audience="external", respect=False, phone=True)
        for alert in collected["alerts"]:
            rule = next((name for name, kind in wanted.items() if kind == alert["kind"]), None)
            if rule and chosen[rule]["on"]:
                found.append((rule, f"calls:{rule}:{alert['key']}", alert["title"], alert["body"], CALL_PHRASES[rule]))
        daily = chosen["daily"]
        if daily["on"] and collected["morning"] and at.hour * 60 + at.minute >= int(daily["hour"][:2]) * 60 + int(daily["hour"][3:]):
            found.append(("daily", f"calls:daily:{at.date().isoformat()}", "Tu día en AgoraOne", collected["morning"]["body"], None))
    if chosen["orders"]["on"]:
        stamp = at.timestamp()
        waiting = calls_pending.hermes_waiting(stamp)
        if waiting:
            title, body = calls_pending.hermes_phrase(waiting[0])
            found.append(("orders", f"calls:orders:hermes:{int(waiting[1])}", title, body, body))
        stale = calls_pending.stale_proposals(stamp)
        fresh = [(pid, kind) for pid, kind in stale if not _delivered(connection, f"calls:orders:watson:{pid}")]
        if fresh:
            title, body = calls_pending.proposals_phrase([kind for _, kind in fresh])
            key = "calls:orders:watson:" + ",".join(sorted(pid for pid, _ in fresh))
            found.append(("orders", key, title, body, body))
    return found


def _attempts(connection: sqlite3.Connection, key: str) -> int:
    return connection.execute("SELECT COUNT(*) AS n FROM alert_delivered WHERE key LIKE ? ESCAPE '\\'",
                              (key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "#try%",)).fetchone()["n"]


def _finish(connection: sqlite3.Connection, key: str) -> None:
    """Da el aviso por resuelto. Un aviso de propuestas de Watson marca cada propuesta para no repetirla."""
    _mark(connection, key)
    if key.startswith("calls:orders:watson:"):
        for pid in key.rsplit(":", 1)[1].split(","):
            _mark(connection, f"calls:orders:watson:{pid}")


def tick(connection: sqlite3.Connection, transport: calls_transport.Transport, at: datetime | None = None) -> int:
    """Una pasada: evalúa las reglas y envía lo debido. Devuelve cuántos envíos hizo."""
    at = (at or datetime.now()).astimezone()
    chosen = settings(connection)
    if not any(chosen[name]["on"] for name in RULES) or alerts.quiet(at, chosen):
        return 0
    sent = 0
    for rule, key, title, body, call_text in _candidates(connection, chosen, at):
        if _delivered(connection, key):
            continue
        if calls_log.sent_today(connection, at) >= int(chosen["cap"]):
            calls_log.record(connection, rule, chosen[rule]["mode"], "omitted", "tope diario")
            _finish(connection, key)
            continue
        status = deliver(connection, transport, rule, chosen[rule]["mode"], title, body, call_text=call_text)
        if status == "failed":  # se reintenta en la siguiente pasada, hasta MAX_ATTEMPTS veces
            tried = _attempts(connection, key) + 1
            _mark(connection, f"{key}#try{tried}")
            if tried >= MAX_ATTEMPTS:
                _finish(connection, key)
        elif status in ("sent", "omitted"):  # una llamada en curso (busy) o el módulo apagado se reintentan
            _finish(connection, key)
        sent += status == "sent"
    return sent


def run(own: threading.Event, settings_dir, make_transport, seconds: float = TICK_SECONDS) -> None:
    """El hilo del módulo: una pasada por minuto hasta que `own` se activa (módulo apagado o cierre)."""
    while not own.is_set():
        try:
            connection = connect(settings_dir / DB_NAME)
            try:
                chosen = settings(connection)
                # Sin ninguna regla encendida no se toca el Llavero ni se crea el transporte.
                transport = make_transport() if any(chosen[name]["on"] for name in RULES) else None
                if transport is not None:
                    tick(connection, transport)
                    from . import central_alerts_agentring  # aquí dentro: ese módulo usa este
                    central_alerts_agentring.notify(connection, transport)
                    try:
                        central_alerts_agentring.notify_resolved(connection, transport)
                    except Exception as error:  # noqa: BLE001 - an informative notice never stops the cycle; only the type is kept
                        log.warning("Aviso de resuelta: %s", type(error).__name__)
            finally:
                connection.close()
        except Exception as error:  # noqa: BLE001
            log.warning("Regla de Llamadas: %s", type(error).__name__)
        own.wait(seconds)
