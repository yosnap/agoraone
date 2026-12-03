"""Critical alerts of Central on the user's phone through the `calls_transport` contract (only `agentring_transport.py` names
agentring): a fixed notice with a six-digit code, and the approval or the discarding by replying «SÍ 482913» / «NO 482913».

An event of the relay has no reference to the notice it answers, so the code is the link: it is stored only as a hash bound
to the alert and the fingerprint of its errand (`central_alerts_approve`), lasts 30 minutes and matches exactly one alert in
`ready`. Wrong codes are limited: three in an hour invalidate every code. Anything that is not a valid reply is data and
triggers nothing. The log keeps steps and types, never the text of a reply nor a code."""

import json
import re
import secrets
import sqlite3
import subprocess
import unicodedata
from datetime import UTC, datetime, timedelta

from . import agentring_outbound, alerts, calls_log, calls_rules, calls_transport, modules
from . import central_alerts_approve as approval, central_alerts_resolved as resolved, central_alerts_route as routing, central_alerts_watch as watch
from .db import now, transaction

RULE = "central_alerts"
REPLY_RULE = "central_alerts_reply"  # replies to the user's own message: they do not count for the daily cap
CURSOR_KEY = "central_alerts.agentring_cursor"
FAILS_KEY = "central_alerts.agentring_fails"
MAX_WRONG, WRONG_WINDOW_MINUTES = 3, 60
MAX_TRIES = 3
DIGITS = re.compile(r"\d{6}")
RESOLVED = "Esa alerta ya está resuelta."
REPLY = re.compile(r"^(si|no)\s+(\d{6})\W*$")
CALL_TEXT = "Hay una alerta crítica en Central. Te mando un mensaje con lo que puedes responder."
BLOCKED = "Demasiados códigos erróneos: abre AgoraOne para aprobarlo."


def _active(connection: sqlite3.Connection) -> bool:
    """The rule of Calls is on, the module is on and the watcher of Central is on: otherwise nothing is announced nor approved."""
    return bool(modules.state(connection)["llamadas"] and calls_rules.settings(connection)[RULE]["on"] and watch.settings(connection)["enabled"])


def _setting(connection: sqlite3.Connection, key: str, default):
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def _store(connection: sqlite3.Connection, key: str, value) -> None:
    connection.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    connection.commit()


def _new_code(connection: sqlite3.Connection) -> str:
    """Six digits that no other alert waiting for approval is using."""
    rows = connection.execute("SELECT key, fingerprint, token_hash FROM central_alert_watch WHERE state = 'ready' AND token_hash IS NOT NULL").fetchall()
    while True:
        code = f"{secrets.randbelow(10**6):06d}"
        if not any(approval._hash(code, r["key"], r["fingerprint"]) == r["token_hash"] for r in rows):
            return code


def _issue(connection: sqlite3.Connection, key: str, code: str) -> bool:
    """Stores the hash of the code for a ready alert, with the 30 minutes of the approval."""
    with transaction(connection):
        row = connection.execute("SELECT fingerprint FROM central_alert_watch WHERE key = ? AND state = 'ready' AND closed_at IS NULL", (key,)).fetchone()
        if not row:
            return False
        expires = (datetime.now(UTC) + timedelta(minutes=approval.TOKEN_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = approval._hash(code, key, row["fingerprint"])  # `phone_code_hash` outlives the approval: it recognises a repeated reply
        connection.execute("UPDATE central_alert_watch SET token_hash = ?, phone_code_hash = ?, token_expires_at = ? WHERE key = ?", (digest, digest, expires, key))
    return True


def _texts(connection: sqlite3.Connection, row: sqlite3.Row) -> tuple[str, str | None]:
    """(text of the notice, code or None). A private alert, or one that has none, goes without bot nor code."""
    errand = json.loads(row["errand"]) if row["errand"] else None
    name = routing.safe_name(row["name"], "la alerta")
    project, client = (errand or {}).get("project"), (errand or {}).get("client")
    if routing._private(connection, name, project, client) or (row["reason"] or "").startswith("El proyecto o su cliente es privado"):
        return agentring_outbound.central_alert_notice(row["kind"], name, private=True), None
    if row["state"] != "ready" or not errand or not approval.asks_phone(errand):
        return agentring_outbound.central_alert_notice(row["kind"], name), None
    bot = routing.safe_name(approval.target_name(errand), "el bot")
    question = approval.launch_phrase(row["kind"], errand.get("project") or name, errand.get("agent")) if approval.is_launch(errand) else None
    if _locked(connection):  # after too many wrong codes no code is issued: it is approved in AgoraOne
        return agentring_outbound.central_alert_notice(row["kind"], name, bot, question=question), None
    code = _new_code(connection)
    return agentring_outbound.central_alert_notice(row["kind"], name, bot, code, question=question), code


def _skip(connection: sqlite3.Connection, key: str, kind: str, why: str) -> None:
    connection.execute("UPDATE central_alert_watch SET phone_notified_at = ? WHERE key = ?", (now(), key))
    calls_log.record(connection, RULE, "message", "omitted", why)
    approval.log(connection, "aviso-movil-omitido", kind, "denied")


def notify(connection: sqlite3.Connection, transport: calls_transport.Transport, at: datetime | None = None) -> int:
    """One pass: announces on the phone each critical alert that is ready (or a notice) and was not announced yet. Returns the notices sent."""
    if not _active(connection):
        return 0
    at = (at or datetime.now()).astimezone()
    chosen = calls_rules.settings(connection)
    if alerts.quiet(at, chosen) and not watch.settings(connection)["skipQuiet"]:
        return 0  # the alert waits for the end of the quiet hours
    sent = 0
    pending = connection.execute("SELECT * FROM central_alert_watch WHERE state IN ('ready', 'notice') AND closed_at IS NULL AND screen_only = 0 AND phone_notified_at IS NULL ORDER BY first_seen_at").fetchall()
    for row in pending:
        if calls_log.sent_today(connection, at) >= int(chosen["cap"]):
            _skip(connection, row["key"], row["kind"], "tope diario")
            connection.execute("UPDATE central_alert_watch SET capped_at = ? WHERE key = ?", (now(), row["key"]))
            continue
        text, code = _texts(connection, row)
        if code and not _issue(connection, row["key"], code):
            continue
        mode = chosen[RULE]["mode"]
        if mode == "call" and not row["phone_called_at"]:
            status = calls_rules.deliver(connection, transport, RULE, mode, text, "", call_text=CALL_TEXT)
            if status == "sent":  # a call only informs: remembered, so a failed message never calls again
                connection.execute("UPDATE central_alert_watch SET phone_called_at = ? WHERE key = ?", (now(), row["key"]))
                connection.commit()
                status = calls_rules.deliver(connection, transport, RULE, "message", text, "")
        else:
            status = calls_rules.deliver(connection, transport, RULE, "message" if mode == "call" else mode, text, "")
        if status == "sent":
            connection.execute("UPDATE central_alert_watch SET phone_notified_at = ?, phone_sent = 1 WHERE key = ?", (now(), row["key"]))
            approval.log(connection, "aviso-movil", row["kind"])
            sent += 1
        elif status == "omitted":
            connection.execute("UPDATE central_alert_watch SET phone_notified_at = ?, token_hash = NULL, token_expires_at = NULL WHERE key = ?", (now(), row["key"]))
        elif status in ("failed", "busy", "off"):  # tried again on the next pass, up to MAX_TRIES
            connection.execute("UPDATE central_alert_watch SET phone_tries = phone_tries + 1, token_hash = NULL, token_expires_at = NULL WHERE key = ?", (row["key"],))
            if row["phone_tries"] + 1 >= MAX_TRIES:
                connection.execute("UPDATE central_alert_watch SET phone_notified_at = ? WHERE key = ?", (now(), row["key"]))
        connection.commit()
    return sent


def notify_resolved(connection: sqlite3.Connection, transport: calls_transport.Transport, at: datetime | None = None) -> int:
    """One pass: sends, once and always as a text message (never a call), that an alert announced on the phone is already resolved."""
    if not _active(connection):
        return 0
    at = (at or datetime.now()).astimezone()
    go, chosen = resolved.allowed(connection, at)
    if not go:
        return 0
    sent = 0
    for row in resolved.due(connection, "phone"):
        if resolved.over_cap(connection, chosen, at, row["key"], row["kind"], "resuelta-movil"):
            continue
        status = calls_rules.deliver(connection, transport, resolved.RULE, "message", resolved.text(connection, row), "")
        if status in ("sent", "omitted"):  # omitted by the filter: said once, never retried
            resolved.mark(connection, row["key"], "phone")
            if status == "sent":
                approval.log(connection, "resuelta-movil", row["kind"])
                sent += 1
            connection.commit()
        elif status != "off":  # busy or failed: next pass, up to MAX_TRIES (the module off only waits)
            resolved.retry(connection, row, "phone", "resuelta-movil")
    return sent


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.strip().lower()) if unicodedata.category(c) != "Mn")


def parse(text: str | None) -> tuple[str, str] | None:
    """(«yes» or «no», code) of a reply with the exact shape «SÍ 482913» / «NO 482913» (any case and accent), else None."""
    found = REPLY.fullmatch(_plain(text or ""))
    return ("no" if found.group(1) == "no" else "yes", found.group(2)) if found else None


def _reply(connection: sqlite3.Connection, transport: calls_transport.Transport, text: str) -> None:
    outcome = agentring_outbound.check(text, "Respuesta a una alerta de Central")
    try:
        if outcome.ok:
            transport.send_message(outcome.text)
            calls_log.record(connection, REPLY_RULE, "message", "sent")
    except Exception as error:  # noqa: BLE001 - the reason is the type, never the text
        calls_log.record(connection, REPLY_RULE, "message", "failed", type(error).__name__)


def _wrong(connection: sqlite3.Connection) -> bool:
    """Counts a wrong code; True when this one reached the limit (every code is then invalidated)."""
    limit = (datetime.now(UTC) - timedelta(minutes=WRONG_WINDOW_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    recent = [t for t in _setting(connection, FAILS_KEY, []) if isinstance(t, str) and t >= limit] + [now()]
    _store(connection, FAILS_KEY, recent[-MAX_WRONG:])
    if len(recent) < MAX_WRONG:
        return False
    connection.execute("UPDATE central_alert_watch SET token_hash = NULL, token_expires_at = NULL WHERE state = 'ready'")
    connection.commit()
    approval.log(connection, "codigos-bloqueados", "movil", "denied")
    connection.commit()
    return True


def _locked(connection: sqlite3.Connection) -> bool:
    limit = (datetime.now(UTC) - timedelta(minutes=WRONG_WINDOW_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return len([t for t in _setting(connection, FAILS_KEY, []) if isinstance(t, str) and t >= limit]) >= MAX_WRONG


def _known(connection: sqlite3.Connection, code: str) -> bool:
    """The code is, or was, the one of an alert (ready or already resolved)."""
    rows = connection.execute("SELECT key, fingerprint, phone_code_hash FROM central_alert_watch WHERE phone_code_hash IS NOT NULL").fetchall()
    return any(secrets.compare_digest(approval._hash(code, r["key"], r["fingerprint"]), r["phone_code_hash"]) for r in rows)


def _resolved(connection: sqlite3.Connection, code: str) -> bool:
    """The code of an alert that is no longer waiting: approved, discarded or closed. A repeated reply is not a wrong code."""
    rows = connection.execute("SELECT key, fingerprint, phone_code_hash FROM central_alert_watch WHERE phone_code_hash IS NOT NULL "
                              "AND (state <> 'ready' OR closed_at IS NOT NULL)").fetchall()
    return any(secrets.compare_digest(approval._hash(code, r["key"], r["fingerprint"]), r["phone_code_hash"]) for r in rows)


def _answer(connection: sqlite3.Connection, transport: calls_transport.Transport, choice: str, code: str, runner, secrets_store) -> None:
    ready = connection.execute("SELECT key, kind, fingerprint, token_hash, errand FROM central_alert_watch WHERE state = 'ready' AND closed_at IS NULL AND token_hash IS NOT NULL").fetchall()
    matched = [r for r in ready if secrets.compare_digest(approval._hash(code, r["key"], r["fingerprint"]), r["token_hash"])]
    if _locked(connection):
        return  # after too many wrong codes nothing is answered nor approved until the hour ends
    if not matched and _resolved(connection, code):
        _reply(connection, transport, RESOLVED)  # one neutral answer per repeated reply; it never counts as a wrong code
        return
    if len(matched) != 1:
        _reply(connection, transport, BLOCKED if _wrong(connection) else "Ese código no vale: míralo en AgoraOne.")
        return
    row = matched[0]
    if choice == "no":
        if not approval.dismiss(connection, row["key"]):  # approved or closed meanwhile: never «Descartada» for what went out
            approval.log(connection, "descartada-movil", row["kind"], "denied")
            connection.commit()
            _reply(connection, transport, RESOLVED)
            return
        approval.log(connection, "descartada-movil", row["kind"])
        connection.commit()
        _reply(connection, transport, "Descartada.")
        return
    try:
        sent = approval.approve(connection, row["key"], code, "agentring", runner, secrets_store)
        _reply(connection, transport, approval.done_text(sent))
    except approval.ApprovalError as error:
        _reply(connection, transport, f"No se envió: {error}"[:300])
    except Exception:  # noqa: BLE001 - Orca's text never goes to the phone
        _reply(connection, transport, "No se pudo enviar: míralo en AgoraOne.")


def handle_replies(connection: sqlite3.Connection, transport: calls_transport.Transport, runner=None, secrets_store=None) -> int:
    """Reads the `message` events saved by the polling of Calls after its own cursor (the Bandeja keeps them untouched) and
    answers the replies with the shape «SÍ/NO <code>». Returns how many replies it handled."""
    cursor = _setting(connection, CURSOR_KEY, None)
    if cursor is None:  # first run: the history already there is not a reply
        cursor = connection.execute("SELECT COALESCE(MAX(id), 0) FROM calls_event").fetchone()[0]
        _store(connection, CURSOR_KEY, cursor)
    rows = connection.execute("SELECT id, text FROM calls_event WHERE kind = 'message' AND id > ? ORDER BY id", (cursor,)).fetchall()
    if not rows:
        return 0
    active, handled = _active(connection), 0
    for row in rows:
        _store(connection, CURSOR_KEY, row["id"])  # first: an error below never stalls the queue nor counts twice
        reply = parse(row["text"]) if active else None
        if not reply:
            continue
        known = _known(connection, reply[1])
        try:
            _answer(connection, transport, reply[0], reply[1], runner, secrets_store)
        except Exception as error:  # noqa: BLE001 - only the type is kept, never the text
            approval.log(connection, "respuesta-movil-error", type(error).__name__, "denied")
            connection.commit()
        if known:  # the code of a real alert does not stay in clear in the Bandeja
            connection.execute("UPDATE calls_event SET text = ? WHERE id = ?", (DIGITS.sub("······", row["text"]), row["id"]))
            connection.commit()
        handled += 1
    return handled
