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
NO_TARGET = ("Central no indica a qué proyecto o servidor se refiere. Abre Alertas de Central en AgoraOne y pulsa «Asignar a…» "
             "para elegir a mano el proyecto y el destino.")
REASON_LIMIT = 200
ORCA_FAILED = "No se pudo preparar el encargo: Orca no respondió."


def notice(reason: str, private: bool = False) -> dict:
    return {"mode": "notice", "reason": reason, **({"private": True} if private else {})}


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


def _bot(settings: dict, kind: str, runner) -> dict | None:
    """The active bot chosen for this type, or None (no bot chosen, or the one chosen is paused or gone)."""
    wanted = settings["serverBot"] if kind in SERVER_KINDS else settings["bots"].get(kind)
    if not wanted:
        return None
    return next(({"id": b["id"], "name": b["name"]} for b in orca_bots.bots(runner) if b["id"] == wanted and not b["paused"]), None)


def route(connection: sqlite3.Connection, target: central_api.Connection, alert: dict, settings: dict, runner=subprocess.run, forced: dict | None = None) -> dict:
    """{mode: 'errand', bot, client, project, repo}, {mode: 'launch', agent, client, project, repo} or {mode: 'notice', reason}.
    A chosen active bot always wins; without one a project whose repository is in Orca gets a new workspace with the agent
    of the settings; a server never launches. `forced` (the user's own pick for this one alert, the settings untouched) is
    {"bot": id}, {"agent": name}, {"issue": True} or {"vscode": True}."""
    kind, href = alert.get("kind"), alert.get("href")
    if kind not in PROJECT_KINDS + SERVER_KINDS or not isinstance(href, str):
        return notice(NO_TARGET)
    matched = (SERVER_HREF if kind in SERVER_KINDS else PROJECT_HREF).fullmatch(href)
    if not matched:
        return notice(NO_TARGET)
    try:
        local = next((k for k in ("issue", "vscode") if (forced or {}).get(k)), None)
        if forced and not local and kind in SERVER_KINDS and "agent" in forced:
            return notice("Un servidor solo se asigna a un bot de Orca: elige uno en «Asignar a…».")
        if local and kind in SERVER_KINDS:
            return notice("Un servidor no tiene repositorio: asígnalo a un bot de Orca.")
        bot = None if local or (forced and "agent" in forced) else _bot(forced and {"serverBot": forced["bot"], "bots": {kind: forced["bot"]}} or settings, kind, runner)
        if forced and "bot" in forced and not bot:
            return notice("El bot elegido no está disponible o está en pausa.")
        if bot:
            orca_bots.handle(connection, runner)
        if kind in SERVER_KINDS:
            if not bot:
                return notice("No hay un bot de Orca elegido para este tipo de alerta. Elige uno en Ajustes › Llamadas › Alertas críticas de Central, "
                              "o pulsa «Asignar a…» para elegir un bot solo para esta alerta.")
            return {"mode": "errand", "bot": bot, "client": "", "project": safe_name(alert.get("title"), "alerta"), "repo": ""}
        record = central_api.request(target, "GET", central_views.ITEM_PATHS["proyectos"].format(id=matched.group(1)), None)
        name = record.get("name") if isinstance(record, dict) and isinstance(record.get("name"), str) else safe_name(alert.get("title"), "alerta")
        client = record.get("client") if isinstance(record, dict) else None
        client = client.get("name") if isinstance(client, dict) else client
        client = client if isinstance(client, str) else ""
        if _private(connection, name, client):
            return notice("El proyecto o su cliente es privado o solo en este Mac.", private=True)
        repo = central.github_repo(record.get("repoUrl")) if isinstance(record, dict) and isinstance(record.get("repoUrl"), str) else None
        if not repo:
            return notice("El proyecto no tiene un repositorio de GitHub en Central. Asigna un repositorio de GitHub al proyecto en Central y vuelve a pulsar «Asignar a…».")
        if not local and repo.lower() not in orca_launch.projects(runner):
            return notice(f"El repositorio {repo} no está registrado en Orca. Añádelo en Orca y vuelve a pulsar «Asignar a…», "
                          "o elige «Crear issue en GitHub» o «Abrir en VS Code».")
        found = {"client": safe_name(client), "project": safe_name(name, "alerta"), "repo": repo}
        if local:
            return {"mode": local, **found}
        if bot:
            return {"mode": "errand", "bot": bot, **found}
        return {"mode": "launch", "agent": (forced or settings).get("agent") or settings.get("launchAgent", "claude"), **found}
    except orca_launch.OrcaError as error:  # own texts in Spanish with what to do; `reason` holds 200 characters at most
        return notice(" ".join(str(error).split())[:REASON_LIMIT] or ORCA_FAILED)
    except central_api.CentralApiError:
        return notice("No se pudo preparar el encargo: Orca o Central no respondieron o falta el buzón de AgoraOne.")

