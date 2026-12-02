"""Where a critical alert of Central goes: the `href` of the alert is read here only, with a strict shape, and never
reaches the screen nor a channel. Central's text is data, never instructions."""

import re
import sqlite3
import subprocess

from . import central, central_alerts_approve as approve, central_api, central_views, orca_bots, orca_launch

PROJECT_HREF = re.compile(r"^/proyectos/([A-Za-z0-9_-]{1,64})$")
SERVER_HREF = re.compile(r"^/servidores/([A-Za-z0-9_-]{1,64})$")
PROJECT_KINDS = ("web", "ssl", "deps")
SERVER_KINDS = ("server", "patches")
NO_TARGET = "Abre AgoraOne para elegir el proyecto."


def notice(reason: str) -> dict:
    return {"mode": "notice", "reason": reason}


def _private(connection: sqlite3.Connection, *names: str) -> bool:
    """A client's or project's note of the vault that is private or «solo en este Mac» keeps the alert as a plain notice."""
    for name in {n for n in names if n}:
        if connection.execute("SELECT 1 FROM item WHERE class = 'note' AND confidentiality <> 'normal' AND (title = ? COLLATE NOCASE OR folder = ? COLLATE NOCASE) LIMIT 1",
                              (name, f"Clientes/{name}")).fetchone():
            return True
    return False


def safe_name(value, fallback: str = "") -> str:
    """A name written in Central as one short line of data: no newline, address, IP, path nor key-looking text."""
    if not isinstance(value, str):
        return fallback
    return approve._data(" ".join(value.split()), 120) or fallback


def _bot(settings: dict, kind: str, bots: list[dict]) -> dict | None:
    wanted = settings["serverBot"] if kind in SERVER_KINDS else settings["bots"].get(kind)
    return next(({"id": b["id"], "name": b["name"]} for b in bots if b["id"] == wanted and not b["paused"]), None) if wanted else None


def route(connection: sqlite3.Connection, target: central_api.Connection, alert: dict, settings: dict, runner=subprocess.run) -> dict:
    """{mode: 'errand', bot, client, project, repo} or {mode: 'notice', reason}."""
    kind, href = alert.get("kind"), alert.get("href")
    if kind not in PROJECT_KINDS + SERVER_KINDS or not isinstance(href, str):
        return notice(NO_TARGET)
    matched = (SERVER_HREF if kind in SERVER_KINDS else PROJECT_HREF).fullmatch(href)
    if not matched:
        return notice(NO_TARGET)
    try:
        bots = orca_bots.bots(runner)
        bot = _bot(settings, kind, bots)
        if not bot:
            return notice("No hay un bot de Orca elegido para este tipo de alerta.")
        orca_bots.handle(connection, runner)
        if kind in SERVER_KINDS:
            return {"mode": "errand", "bot": bot, "client": "", "project": safe_name(alert.get("title"), "alerta"), "repo": ""}
        record = central_api.request(target, "GET", central_views.ITEM_PATHS["proyectos"].format(id=matched.group(1)), None)
        name = record.get("name") if isinstance(record, dict) and isinstance(record.get("name"), str) else safe_name(alert.get("title"), "alerta")
        client = record.get("client") if isinstance(record, dict) else None
        client = client.get("name") if isinstance(client, dict) else client
        client = client if isinstance(client, str) else ""
        if _private(connection, name, client):
            return notice("El proyecto o su cliente es privado o solo en este Mac.")
        repo = central.github_repo(record.get("repoUrl")) if isinstance(record, dict) and isinstance(record.get("repoUrl"), str) else None
        if not repo:
            return notice("El proyecto no tiene un repositorio de GitHub en Central.")
        if repo.lower() not in orca_launch.projects(runner):
            return notice("El repositorio del proyecto no está registrado en Orca.")
        return {"mode": "errand", "bot": bot, "client": safe_name(client), "project": safe_name(name, "alerta"), "repo": repo}
    except (orca_launch.OrcaError, central_api.CentralApiError):
        return notice("No se pudo preparar el encargo: Orca o Central no respondieron o falta el buzón de AgoraOne.")

