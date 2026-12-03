"""Critical alerts of Central on the user's own Telegram bot (`telegram_transport.py` is the only module that names Telegram):
the fixed notice (type, name and bot, never the detail of the alert) with the buttons «Aprobar» and «Descartar».

The bot answers only the chat paired with a one-use code that expires (10 minutes, at most five wrong tries); every other
message or button is data of a stranger: ignored and logged without its text. A button carries a short reference and the
one-use token of `central_alerts_approve` (64 bytes at most): the token is bound to the alert and its errand, lasts 30
minutes and sends once. What the user writes to the bot is data and triggers nothing. The log keeps steps and types, never
a text, a code, a token nor the token of the bot."""

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import subprocess
import time
from datetime import UTC, datetime, timedelta

from . import agentring_outbound, alerts, calls_log, calls_rules, modules, orca_bots, orca_launch, telegram_transport
from . import central_alerts_approve as approval, central_alerts_resolved as resolved, central_alerts_route as routing, central_alerts_watch as watch
from .db import now, transaction

RULE = "central_alerts_telegram"
CODE_MINUTES = 10
MAX_WRONG = 5
MAX_TRIES = 3
POLL_SECONDS = 25
IDLE_SECONDS = 20
BUTTON_DATA = re.compile(r"^([ad]):([A-Za-z0-9_-]{6,16}):([A-Za-z0-9_-]{8,24})$")
PAIRED = "Emparejado: aquí llegarán las alertas críticas de Central."
UNKNOWN = "Ya no vale: ábrelo en AgoraOne."
UNSURE = "No se pudo confirmar el envío: míralo en Orca antes de repetirlo."
FAILED = "No se pudo enviar ahora: puedes aprobarlo desde AgoraOne."
log = logging.getLogger("agora.telegram")
STRANGER_WINDOW = 3600
_LAST: dict[tuple[str, object], float] = {}


def _quiet_step(connection: sqlite3.Connection, step: str, chat_id: object, kind: str = "mensaje") -> None:
    """A stranger's (or ignored) message: one log row per chat, kind of event and hour, so a flood cannot fill the log."""
    moment = time.monotonic()
    key = (step, chat_id if isinstance(chat_id, int) else None)
    if key in _LAST and moment - _LAST[key] < STRANGER_WINDOW:
        return
    if len(_LAST) >= 256:
        for old in [k for k, v in _LAST.items() if moment - v >= STRANGER_WINDOW] or [next(iter(_LAST))]:
            del _LAST[old]
    _LAST[key] = moment
    _step(connection, step, kind, "denied")


def _active(connection: sqlite3.Connection) -> bool:
    """The module and the watcher of Central are on and the channel is chosen: otherwise nothing is announced nor approved."""
    config = watch.settings(connection)
    return bool(modules.state(connection)["telegram"] and config["enabled"] and config["telegram"])


def link(connection: sqlite3.Connection) -> sqlite3.Row:
    return connection.execute("SELECT * FROM telegram_link WHERE id = 1").fetchone()


def paired(connection: sqlite3.Connection) -> bool:
    return link(connection)["chat_id"] is not None


def _hash_code(code: str) -> str:
    return hashlib.sha256(f"telegram|{code}".encode()).hexdigest()


def code_pending(connection: sqlite3.Connection) -> bool:
    row = link(connection)
    return bool(row["code_hash"] and row["code_expires_at"] and row["code_expires_at"] >= now())


def new_code(connection: sqlite3.Connection) -> dict:
    """A new one-use code to send to the bot (it replaces any other); only its hash is stored."""
    code = f"{secrets.randbelow(10**8):08d}"
    expires = (datetime.now(UTC) + timedelta(minutes=CODE_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with transaction(connection):
        connection.execute("UPDATE telegram_link SET code_hash = ?, code_expires_at = ?, code_wrong = 0 WHERE id = 1", (_hash_code(code), expires))
        approval.log(connection, "telegram-codigo", "emparejado")
    return {"code": code, "expiresAt": expires, "minutes": CODE_MINUTES}


def unpair(connection: sqlite3.Connection) -> None:
    """Forgets the chat, the code and the offset; the references of the buttons of notices already sent stop working."""
    with transaction(connection):
        connection.execute("UPDATE telegram_link SET chat_id = NULL, user_id = NULL, paired_at = NULL, code_hash = NULL, code_expires_at = NULL, code_wrong = 0, update_offset = 0 WHERE id = 1")
        connection.execute("UPDATE central_alert_watch SET telegram_ref = NULL")
        approval.log(connection, "telegram-olvidado", "emparejado")


def state(connection: sqlite3.Connection) -> dict:
    row = link(connection)
    return {"paired": row["chat_id"] is not None, "pairedAt": row["paired_at"], "codePending": code_pending(connection)}


def _texts(connection: sqlite3.Connection, row: sqlite3.Row) -> tuple[str, bool]:
    """(text, with buttons). A private alert, or one that has no errand ready, goes as a plain notice without buttons."""
    errand = json.loads(row["errand"]) if row["errand"] else None
    name = routing.safe_name(row["name"], "la alerta")
    project, client = (errand or {}).get("project"), (errand or {}).get("client")
    if routing._private(connection, name, project, client) or (row["reason"] or "").startswith("El proyecto o su cliente es privado"):
        return agentring_outbound.central_alert_notice(row["kind"], name, private=True), False
    if row["state"] != "ready" or not errand or not approval.asks_phone(errand):
        return agentring_outbound.central_alert_notice(row["kind"], name), False
    return f"{agentring_outbound.GENERIC_ALERT}. {approval.phone_phrase(row['kind'], name, errand)}", True


def _head(row: sqlite3.Row) -> str:
    name = routing.safe_name(row["name"], "la alerta")
    return f"{agentring_outbound.GENERIC_ALERT}: {agentring_outbound.KIND_WORDS.get(row['kind'], 'alerta de')} {name}."


def _step(connection: sqlite3.Connection, step: str, kind: str = "telegram", outcome: str = "done") -> None:
    approval.log(connection, step, kind, outcome)
    connection.commit()


def notify(connection: sqlite3.Connection, transport, at: datetime | None = None) -> int:
    """One pass: announces on Telegram each critical alert that is ready (or a notice) and was not announced yet."""
    if not _active(connection) or not paired(connection):
        return 0
    at = (at or datetime.now()).astimezone()
    chosen = calls_rules.settings(connection)
    if alerts.quiet(at, chosen) and not watch.settings(connection)["skipQuiet"]:
        return 0  # the alert waits for the end of the quiet hours
    chat = link(connection)["chat_id"]
    sent = 0
    pending = connection.execute("SELECT * FROM central_alert_watch WHERE state IN ('ready', 'notice') AND closed_at IS NULL AND screen_only = 0 AND telegram_notified_at IS NULL ORDER BY first_seen_at").fetchall()
    for row in pending:
        if calls_log.sent_today(connection, at) >= int(chosen["cap"]):
            connection.execute("UPDATE central_alert_watch SET telegram_notified_at = ?, capped_at = ? WHERE key = ?", (now(), now(), row["key"]))
            calls_log.record(connection, RULE, "message", "omitted", "tope diario")
            _step(connection, "aviso-telegram-omitido", row["kind"], "denied")
            continue
        text, buttons = _texts(connection, row)
        data = None
        if buttons:
            token = approval.issue_token(connection, row["key"], "telegram")
            if token:
                ref = secrets.token_urlsafe(6)
                data = [("Aprobar", f"a:{ref}:{token}"), ("Descartar", f"d:{ref}:{token}")]
                connection.execute("UPDATE central_alert_watch SET telegram_ref = ? WHERE key = ?", (ref, row["key"]))
                connection.commit()
            else:
                text = agentring_outbound.central_alert_notice(row["kind"], routing.safe_name(row["name"], "la alerta"))
        try:
            message_id = transport.send_message(chat, text, data)
        except telegram_transport.TelegramError as error:
            _failed(connection, row, str(error))
            continue
        except Exception as error:  # noqa: BLE001 - nothing but the type is kept
            _failed(connection, row, type(error).__name__)
            continue
        connection.execute("UPDATE central_alert_watch SET telegram_notified_at = ?, telegram_message_id = ? WHERE key = ?", (now(), message_id, row["key"]))
        calls_log.record(connection, RULE, "message", "sent")
        _step(connection, "aviso-telegram", row["kind"])
        sent += 1
    return sent


def notify_resolved(connection: sqlite3.Connection, transport, at: datetime | None = None) -> int:
    """One pass: tells, once and without buttons, that an alert announced here is already resolved in Central."""
    if not _active(connection) or not paired(connection):
        return 0
    at = (at or datetime.now()).astimezone()
    go, chosen = resolved.allowed(connection, at)
    if not go:
        return 0
    chat, sent = link(connection)["chat_id"], 0
    for row in resolved.due(connection, "telegram"):
        if resolved.over_cap(connection, chosen, at, row["key"], row["kind"], "resuelta-telegram"):
            continue
        try:
            transport.send_message(chat, resolved.text(connection, row), None)
        except Exception as error:  # noqa: BLE001 - nothing but the type is kept
            calls_log.record(connection, resolved.RULE, "message", "failed", telegram_transport.scrub(type(error).__name__)[:100])
            resolved.retry(connection, row, "telegram", "resuelta-telegram")
            continue
        resolved.mark(connection, row["key"], "telegram")
        calls_log.record(connection, resolved.RULE, "message", "sent")
        _step(connection, "resuelta-telegram", row["kind"])
        sent += 1
    return sent


def _failed(connection: sqlite3.Connection, row: sqlite3.Row, why: str) -> None:
    """A failed send: the token is dropped and it is tried again on the next pass, up to MAX_TRIES."""
    connection.execute("UPDATE central_alert_watch SET telegram_tries = telegram_tries + 1, telegram_ref = NULL, telegram_token_hash = NULL, telegram_token_expires_at = NULL WHERE key = ?", (row["key"],))
    if row["telegram_tries"] + 1 >= MAX_TRIES:
        connection.execute("UPDATE central_alert_watch SET telegram_notified_at = ? WHERE key = ?", (now(), row["key"]))
    calls_log.record(connection, RULE, "message", "failed", telegram_transport.scrub(why)[:100])
    _step(connection, "aviso-telegram-fallido", row["kind"], "failed")


def _pair(connection: sqlite3.Connection, transport, chat_id: int, user_id: int, text: str) -> None:
    """A private chat sends the code: it is paired on an exact, unexpired match; wrong codes are limited."""
    row = link(connection)
    if not code_pending(connection):
        _quiet_step(connection, "telegram-ignorado", chat_id, "sin-codigo")
        return
    given = re.sub(r"^/start\s+", "", text.strip())
    if given.isascii() and secrets.compare_digest(_hash_code(given), row["code_hash"]):
        with transaction(connection):
            connection.execute("UPDATE telegram_link SET chat_id = ?, user_id = ?, paired_at = ?, code_hash = NULL, code_expires_at = NULL, code_wrong = 0 WHERE id = 1", (chat_id, user_id, now()))
            approval.log(connection, "telegram-emparejado", "emparejado")
        _send_quiet(transport, chat_id, PAIRED)
        return
    wrong = row["code_wrong"] + 1
    connection.execute("UPDATE telegram_link SET code_wrong = ?, code_hash = CASE WHEN ? >= ? THEN NULL ELSE code_hash END WHERE id = 1", (wrong, wrong, MAX_WRONG))
    _step(connection, "telegram-codigo-erroneo", "emparejado", "denied")


def _send_quiet(transport, chat_id: int, text: str) -> None:
    try:
        transport.send_message(chat_id, text, None)
    except Exception:  # noqa: BLE001 - an answer that is not delivered changes nothing
        log.warning("telegram: respuesta no entregada")


def _answer(transport, callback_id: str, text: str) -> None:
    try:
        transport.answer_callback(callback_id, text)
    except Exception:  # noqa: BLE001
        log.warning("telegram: respuesta al botón no entregada")


def _edit(transport, chat_id: int, message_id: int, text: str) -> None:
    try:
        transport.edit_message(chat_id, message_id, text)
    except Exception:  # noqa: BLE001
        log.warning("telegram: mensaje no editado")


def _button(connection: sqlite3.Connection, transport, query: dict, runner, secrets_store) -> None:
    mine = link(connection)
    sender, message = (query.get("from") or {}).get("id"), query.get("message") or {}
    chat_id, message_id, callback_id = (message.get("chat") or {}).get("id"), message.get("message_id"), str(query.get("id") or "")
    if mine["chat_id"] is None or sender != mine["user_id"] or chat_id != mine["chat_id"]:
        _quiet_step(connection, "telegram-boton-ajeno", chat_id, "boton")
        return  # a stranger's press gets no answer at all
    found = BUTTON_DATA.fullmatch(str(query.get("data") or ""))
    row = connection.execute("SELECT * FROM central_alert_watch WHERE telegram_ref = ?", (found.group(2),)).fetchone() if found else None
    if not found or not row or not _active(connection):
        _answer(transport, callback_id, UNKNOWN)
        _step(connection, "telegram-boton-invalido", "boton", "denied")
        return
    result = _decide(connection, row, found.group(1), found.group(3), runner, secrets_store)
    _answer(transport, callback_id, result)
    if isinstance(message_id, int):
        _edit(transport, chat_id, message_id, f"{_head(row)} {result}")


def _decide(connection: sqlite3.Connection, row: sqlite3.Row, action: str, token: str, runner, secrets_store) -> str:
    if action == "d":
        if not _valid_token(connection, row, token):
            return UNKNOWN
        return "Descartada." if approval.dismiss(connection, row["key"]) else UNKNOWN
    try:
        sent = approval.approve(connection, row["key"], token, "telegram", runner, secrets_store)
    except approval.ApprovalError as error:
        return str(error)[:160]
    except orca_bots.UnsureSend:
        return UNSURE
    except orca_launch.OrcaError:
        return FAILED
    except Exception:  # noqa: BLE001 - the button always gets an answer; nothing of the error reaches Telegram
        return FAILED
    return approval.done_text(sent)


def _valid_token(connection: sqlite3.Connection, row: sqlite3.Row, token: str) -> bool:
    expired = not row["telegram_token_expires_at"] or row["telegram_token_expires_at"] < now()
    return bool(row["telegram_token_hash"] and not expired and secrets.compare_digest(approval._hash(token, row["key"], row["fingerprint"]), row["telegram_token_hash"]))


def handle_update(connection: sqlite3.Connection, transport, update: dict, runner=subprocess.run, secrets_store=None) -> None:
    """One update of Telegram. Messages of the paired chat are data and trigger nothing; a private chat with a valid code pairs."""
    query = update.get("callback_query")
    if isinstance(query, dict):
        _button(connection, transport, query, runner, secrets_store)
        return
    message = update.get("message")
    if not isinstance(message, dict):
        return
    chat, sender = message.get("chat") or {}, message.get("from") or {}
    mine = link(connection)
    if mine["chat_id"] is not None:
        _quiet_step(connection, "telegram-mensaje-ignorado" if chat.get("id") == mine["chat_id"] and sender.get("id") == mine["user_id"] else "telegram-mensaje-ajeno", chat.get("id"))
        return
    if chat.get("type") == "private" and isinstance(chat.get("id"), int) and isinstance(sender.get("id"), int) and isinstance(message.get("text"), str):
        _pair(connection, transport, chat["id"], sender["id"], message["text"])
    else:
        _quiet_step(connection, "telegram-mensaje-ajeno", chat.get("id"))


def _listening(connection: sqlite3.Connection) -> bool:
    """Only a paired chat that can approve, or a pairing code that is waiting, justify calling Telegram at all."""
    return bool((_active(connection) and paired(connection)) or code_pending(connection))


def poll(connection: sqlite3.Connection, transport, wait: int = 0, runner=subprocess.run, secrets_store=None) -> int:
    """One long poll: the offset is saved before each update is handled, so none is processed twice. Returns the updates read."""
    if not modules.state(connection)["telegram"] or not _listening(connection):
        return 0
    offset = link(connection)["update_offset"]
    updates = transport.get_updates(offset, wait)
    for update in updates:
        number = update.get("update_id")
        if not isinstance(number, int):
            continue
        connection.execute("UPDATE telegram_link SET update_offset = ? WHERE id = 1", (number + 1,))
        connection.commit()
        try:
            handle_update(connection, transport, update, runner, secrets_store)
        except Exception as error:  # noqa: BLE001 - one bad update must not stop the rest; only its type is kept
            log.warning("telegram: actualización fallida (%s)", type(error).__name__)
    return len(updates)


def run(own, connect, make_transport, secrets_store=None) -> None:
    """The worker of the module: polls and announces while it is on; with no token or nothing to do it does not connect at all."""
    while not own.is_set():
        wait = IDLE_SECONDS
        try:
            connection = connect()
            try:
                transport = make_transport() if _listening(connection) else None
                if transport is not None:
                    notify(connection, transport)
                    try:
                        notify_resolved(connection, transport)
                    except Exception as error:  # noqa: BLE001 - an informative notice never stops the polling; only the type is kept
                        log.warning("telegram: aviso de resuelta fallido (%s)", type(error).__name__)
                    poll(connection, transport, POLL_SECONDS, secrets_store=secrets_store)
                    wait = 1
            finally:
                connection.close()
        except Exception as error:  # noqa: BLE001 - never the text: the URL of Telegram carries the token
            log.warning("telegram: fallo del sondeo (%s)", type(error).__name__)
            wait = 30
        own.wait(wait)
    getattr(make_transport, "close", lambda: None)()
