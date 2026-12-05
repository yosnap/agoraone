"""Assigning one alert of Central by hand: the user picks the destination for that alert only (the settings stay as they
are) and gets the exact errand back, frozen with its fingerprint; the approval is the usual one, from the screen.

Notices (non critical alerts) are assignable too but live on the screen only: they are read from Central on demand, never
go through the phone polling and never reach Telegram nor agentring. A private project or client cannot be assigned."""

import json
import re
import sqlite3
import subprocess

from . import central_alerts_approve as approve, central_alerts_route as routing, central_api, central_views, orca_launch
from .db import now, transaction

TARGET = re.compile(r"^(?:bot:([A-Za-z0-9_.:-]{1,64})|agent:(claude|codex)|issue|vscode)$")
BUSY = ("sending", "sent", "unsure", "failed")  # a failed one may have gone out (an Orca space exists, `gh` timed out): never reopened


class AssignError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def forced(destination: str) -> dict:
    matched = TARGET.fullmatch(destination or "")
    if not matched:
        raise AssignError("Destino no válido: un bot de Orca, un agente nuevo (Claude Code o Codex), «issue» o «vscode».")
    if matched.group(1):
        return {"bot": matched.group(1)}
    if matched.group(2):
        return {"agent": matched.group(2)}
    return {destination: True}


def assign(connection: sqlite3.Connection, target, key: str, destination: str, runner=subprocess.run) -> dict:
    """Freezes the errand of that alert for that destination and returns what the screen shows (the row of the listing)."""
    choice = forced(destination)
    data = central_api.request(target, "GET", central_views.LIST_PATHS["alertas"], None)
    alert = next((a for a in central_views._rows(data, "alerts") if a.get("key") == key), None)
    if not alert or not isinstance(alert.get("kind"), str):
        raise AssignError("Central ya no lista esa alerta.", 404)
    try:
        routed = routing.route(connection, target, alert, {"launchAgent": "claude", "bots": {}, "serverBot": None}, runner, choice)
    except orca_launch.OrcaError as error:
        raise AssignError(str(error), 502) from None
    if routed["mode"] == "notice":
        if routed["reason"].startswith("El proyecto o su cliente es privado"):  # a private one that was ready goes back to a plain notice
            connection.execute("UPDATE central_alert_watch SET state = 'notice', reason = ?, token_hash = NULL, token_expires_at = NULL, telegram_token_hash = NULL, "
                               "telegram_token_expires_at = NULL WHERE key = ? AND state = 'ready'", (routed["reason"], key))
        raise AssignError(routed["reason"], 409)
    kind, name = alert["kind"], approve._data(alert.get("title"), 120) or "alerta"
    detail = approve._data(alert.get("detail"), 300)
    errand = approve.build_errand(kind, alert, routed)
    print_ = approve.fingerprint(errand)
    notice = alert.get("level") != "critical"
    with transaction(connection):
        row = connection.execute("SELECT state FROM central_alert_watch WHERE key = ?", (key,)).fetchone()
        if row and row["state"] in BUSY:
            raise AssignError("Esta alerta ya se envió: no se puede asignar otra vez.", 409)
        if row:
            # the level is read again: an alert that is now a notice never keeps the phone path of the critical one it was
            connection.execute("UPDATE central_alert_watch SET state = 'ready', reason = NULL, fingerprint = ?, errand = ?, closed_at = NULL, token_hash = NULL, token_expires_at = NULL, "
                               "telegram_token_hash = NULL, telegram_token_expires_at = NULL, kind = ?, name = ?, screen_only = ?, detail = ? WHERE key = ? AND state IN ('notice', 'ready', 'closed', 'dismissed')",
                               (print_, json.dumps(errand, ensure_ascii=False), kind, name, 1 if notice else 0, detail, key))
        else:
            connection.execute("INSERT INTO central_alert_watch (key, kind, name, first_seen_at, last_seen_at, state, fingerprint, errand, screen_only, detail) VALUES (?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?)",
                               (key, kind, name, now(), now(), print_, json.dumps(errand, ensure_ascii=False), 1 if notice else 0, detail))
        approve.log(connection, "asignada", kind)
    return next(item for item in approve.listing(connection) if item["key"] == key)
