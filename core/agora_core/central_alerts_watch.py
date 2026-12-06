"""The watcher of Central's critical alerts: asks `GET /api/v1/alertas` (only with the Central module on and connected and
the rule on), keeps the critical ones by `key`, freezes an errand for each new one and closes those Central stops listing.
An alert that comes back after being closed counts as new. Nothing is sent from here."""

import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import central_alerts_approve as approve, central_alerts_route as routing, central_api, central_views, modules, orca_bots, orca_launch
from .db import DB_NAME, connect, now, transaction

SETTING = "central.alerts_watch"
DEFAULT_MINUTES, MIN_MINUTES, MAX_MINUTES = 5, 2, 240
MAX_KIND = 40
TICK_SECONDS = 60
BOT_KINDS = ("web", "ssl", "deps")
KEY = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")
DEFAULTS = {"enabled": False, "minutes": DEFAULT_MINUTES, "bots": {}, "serverBot": None, "skipQuiet": False, "telegram": False, "notifyResolved": False, "launchAgent": "claude"}


def resolved_since(connection: sqlite3.Connection) -> str | None:
    """When «Avisar cuando una alerta ya se haya resuelto» was last switched on; internal, never part of `settings` nor editable."""
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone()
    since = json.loads(row["value"]).get("notifyResolvedSince") if row else None
    return since if isinstance(since, str) else None


def settings(connection: sqlite3.Connection) -> dict:
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone()
    saved = json.loads(row["value"]) if row else {}
    bots = saved.get("bots") if isinstance(saved.get("bots"), dict) else {}
    return {"enabled": saved.get("enabled") is True, "minutes": max(MIN_MINUTES, min(MAX_MINUTES, saved["minutes"])) if isinstance(saved.get("minutes"), int) else DEFAULT_MINUTES,
            "bots": {k: v for k, v in bots.items() if k in BOT_KINDS and isinstance(v, str)},
            "serverBot": saved["serverBot"] if isinstance(saved.get("serverBot"), str) else None, "skipQuiet": saved.get("skipQuiet") is True, "telegram": saved.get("telegram") is True,
            "notifyResolved": saved.get("notifyResolved") is True,
            "launchAgent": saved["launchAgent"] if isinstance(saved.get("launchAgent"), str) and saved["launchAgent"] in orca_launch.AGENTS else "claude"}


def save_settings(connection: sqlite3.Connection, changes: dict, runner=subprocess.run) -> dict:
    """Merges the changes; the bots chosen must exist in Orca (ValueError otherwise) and the interval keeps its minimum."""
    merged = settings(connection)
    was_on = merged["notifyResolved"]
    for name in ("enabled", "minutes", "skipQuiet", "telegram", "notifyResolved"):
        if changes.get(name) is not None:
            merged[name] = changes[name]
    if changes.get("launchAgent") is not None:
        if changes["launchAgent"] not in orca_launch.AGENTS:
            raise ValueError("Agente desconocido: claude o codex.")
        merged["launchAgent"] = changes["launchAgent"]
    if "serverBot" in changes:
        merged["serverBot"] = changes["serverBot"] or None
    if isinstance(changes.get("bots"), dict):
        merged["bots"] = {k: v for k, v in {**merged["bots"], **changes["bots"]}.items() if k in BOT_KINDS and v}
    merged["minutes"] = max(MIN_MINUTES, int(merged["minutes"]))
    # only what closes after switching it on is announced; kept apart from `merged` so nothing from outside can set it
    since = now() if merged["notifyResolved"] and not was_on else resolved_since(connection)
    chosen = {*merged["bots"].values(), *([merged["serverBot"]] if merged["serverBot"] else [])}
    if chosen:
        try:
            known = {b["id"] for b in orca_bots.bots(runner)}
        except orca_launch.OrcaError as error:
            raise ValueError(str(error)) from error
        if chosen - known:
            raise ValueError("Alguno de los bots elegidos no existe en Orca.")
    with transaction(connection):
        connection.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (SETTING, json.dumps({**merged, "notifyResolvedSince": since})))
    return settings(connection)


def _freeze(connection: sqlite3.Connection, target, alert: dict, config: dict, runner) -> bool:
    """Freezes the alert's errand; False when a sending of that alert is in progress (its row is never touched)."""
    kind, key = alert["kind"], alert["key"]
    name = approve._data(alert.get("title"), 120) or "alerta"
    routed = routing.route(connection, target, alert, config, runner)
    errand = print_ = reason = None
    state = "notice"
    if routed["mode"] in ("errand", "launch"):
        errand = approve.build_errand(kind, alert, routed)
        print_, state = approve.fingerprint(errand), "ready"
    else:
        reason = routed["reason"]
    with transaction(connection):
        current = connection.execute("SELECT state FROM central_alert_watch WHERE key = ?", (key,)).fetchone()
        if current and current["state"] == "sending":
            return False
        connection.execute("DELETE FROM central_alert_watch WHERE key = ?", (key,))
        connection.execute("INSERT INTO central_alert_watch (key, kind, name, first_seen_at, last_seen_at, state, reason, fingerprint, errand, private, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (key, kind, name, now(), now(), state, reason, print_, json.dumps(errand, ensure_ascii=False) if errand else None, 1 if routed.get("private") else 0,
                            approve._data(alert.get("detail"), 300)))
        quiet = connection.execute("SELECT phone, telegram FROM central_alert_quiet WHERE key = ?", (key,)).fetchone()
        if quiet:  # it already reached that channel before the old notices were removed: it is not notified again
            connection.execute("UPDATE central_alert_watch SET phone_notified_at = CASE WHEN ? THEN ? END, telegram_notified_at = CASE WHEN ? THEN ? END WHERE key = ?",
                               (quiet["phone"], now(), quiet["telegram"], now(), key))
            connection.execute("DELETE FROM central_alert_quiet WHERE key = ?", (key,))
        approve.log(connection, "detectada", kind)
    return True


def poll(connection: sqlite3.Connection, secrets, runner=subprocess.run) -> int:
    """One pass: returns how many alerts are new. Does nothing if the rule or the Central module is off or Central is not connected."""
    config = settings(connection)
    if not config["enabled"] or not modules.state(connection)["central"]:
        return 0
    target = central_api.connection_of(connection, secrets)
    if target is None:
        return 0
    data = central_api.request(target, "GET", central_views.LIST_PATHS["alertas"], None)
    if not isinstance(data, dict) or not isinstance(data.get("alerts"), list):  # a malformed answer closes and confirms nothing
        return 0
    alerts = [a for a in central_views._rows(data, "alerts") if a.get("level") == "critical" and isinstance(a.get("key"), str) and KEY.fullmatch(a["key"])
              and isinstance(a.get("kind"), str) and len(a["kind"]) <= MAX_KIND]
    listed = {a["key"] for a in alerts}
    every = {a["key"] for a in central_views._rows(data, "alerts") if isinstance(a.get("key"), str)}  # an assigned notice lives while Central lists it
    known = {r["key"]: r for r in connection.execute("SELECT key, closed_at, screen_only FROM central_alert_watch")}
    gone = lambda key, row: key not in (every if row["screen_only"] else listed)  # noqa: E731
    opened = [(k, r) for k, r in known.items() if r["closed_at"] is None]
    everything_vanished = len(opened) > 1 and all(gone(k, r) for k, r in opened)  # looks like an outage of Central, not resolutions
    fresh = 0
    for alert in alerts:
        if alert["key"] in known and known[alert["key"]]["closed_at"] is None:
            connection.execute("UPDATE central_alert_watch SET last_seen_at = ? WHERE key = ?", (now(), alert["key"]))
            continue
        try:
            fresh += 1 if _freeze(connection, target, alert, config, runner) else 0
        except Exception as error:  # noqa: BLE001 - one bad alert never stops the cycle; nothing of its text is logged
            print(f"AgoraOne núcleo: una alerta de Central no se pudo preparar ({type(error).__name__})", file=sys.stderr)
    for key, row in known.items():
        if key in (every if row["screen_only"] else listed):
            continue
        if row["closed_at"] is not None:  # closed before this pass and still not listed at any level: the «resuelta» notice may go out
            if key in every or everything_vanished:
                continue
            connection.execute("UPDATE central_alert_watch SET resolved_confirmed_at = ? WHERE key = ? AND resolved_confirmed_at IS NULL", (now(), key))
        else:
            with transaction(connection):
                connection.execute("UPDATE central_alert_watch SET closed_at = ?, token_hash = NULL, token_expires_at = NULL, telegram_token_hash = NULL, telegram_token_expires_at = NULL, "
                                   "state = CASE WHEN state IN ('ready', 'notice', 'failed') THEN 'closed' ELSE state END WHERE key = ?", (now(), key))
    return fresh


def tick(data_dir: Path, secrets, state: dict, clock=time.monotonic) -> None:
    """One wake-up: rereads the rule and the interval, and asks Central only when the interval has elapsed since the last ask."""
    connection = connect(data_dir / DB_NAME)
    try:
        config = settings(connection)
        if not config["enabled"]:
            return
        last = state.get("last")
        if last is not None and clock() - last < config["minutes"] * 60:
            return
        state["last"] = clock()
        poll(connection, secrets)
    finally:
        connection.close()


def run(own: threading.Event, data_dir: Path, secrets) -> None:
    """Worker loop (under `modules.gated('central', ...)`): wakes up every minute so a rule switched on does not wait a whole
    interval, and survives anything, saying nothing of the data."""
    own.wait(45)
    state: dict = {}
    while not own.is_set():
        try:
            tick(data_dir, secrets, state)
        except Exception as error:  # noqa: BLE001 - the worker never dies because of an alert
            print(f"AgoraOne núcleo: vigilante de alertas de Central en pausa ({type(error).__name__})", file=sys.stderr)
        own.wait(TICK_SECONDS)
