"""Alertas críticas de Central en la Bandeja y sus ajustes (todo apagado por defecto).

- `GET/PUT /central/alerts-watch/settings`: regla, intervalo, bots de Orca por tipo, bot de servidores, agente de «Arreglar con…» y «saltar el silencio».
- `GET /central/alerts-watch`: la lista para la Bandeja; nunca el `href`, el detalle en bruto ni un token.
- `POST /central/alerts-watch/{key}/approve|dismiss`: desde la pantalla el que aprueba es el usuario al pulsar.
Con el módulo Central apagado, 404."""

import json
import re
import subprocess
from contextlib import contextmanager

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import central_alerts_approve as approval, central_alerts_assign as assigning, central_alerts_watch as watch, central_api, fiscal, github_issues, modules, orca_bots, orca_launch, repo_folders
from .db import DB_NAME, connect
from .settings import Settings

OFF = "El módulo Central está apagado."
KEY = re.compile(watch.KEY.pattern)


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(min_length=1, max_length=128)


class AssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination: str = Field(min_length=1, max_length=80)


class RepoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repo: str = Field(min_length=3, max_length=140)


class BotsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    web: str | None = Field(default=None, max_length=64)
    ssl: str | None = Field(default=None, max_length=64)
    deps: str | None = Field(default=None, max_length=64)


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool | None = None
    minutes: int | None = Field(default=None, ge=watch.MIN_MINUTES, le=watch.MAX_MINUTES)
    bots: BotsIn | None = None
    serverBot: str | None = Field(default=None, max_length=64)
    skipQuiet: StrictBool | None = None
    telegram: StrictBool | None = None
    notifyResolved: StrictBool | None = None
    launchAgent: str | None = Field(default=None, max_length=32)


def central_alerts_router(settings: Settings, secrets=None) -> APIRouter:
    router = APIRouter()

    @contextmanager
    def database():
        connection = connect(settings.data_dir / DB_NAME)
        try:
            yield connection
        finally:
            connection.close()

    async def db(work):
        def task():
            with database() as connection:
                if not modules.state(connection)["central"]:
                    return None
                return work(connection)
        found = await run_in_threadpool(task)
        return found if found is not None else JSONResponse({"error": OFF}, status_code=404)

    def read_settings(connection):
        try:
            bots = [{"id": b["id"], "name": b["name"]} for b in orca_bots.bots() if not b["paused"]]
            problem = None
        except orca_launch.OrcaError as error:
            bots, problem = [], str(error)[:200]
        return {**watch.settings(connection), "available": bots, "problem": problem}

    @router.get("/central/alerts-watch/settings")
    async def get_settings():
        return await db(read_settings)

    @router.put("/central/alerts-watch/settings")
    async def put_settings(body: SettingsIn):
        changes = body.model_dump(exclude_unset=True)
        if changes.get("launchAgent") is not None and changes["launchAgent"] not in orca_launch.AGENTS:
            return JSONResponse({"error": "Agente desconocido: claude o codex."}, status_code=400)

        def write(connection):
            try:
                watch.save_settings(connection, changes)
            except ValueError as error:
                return JSONResponse({"error": str(error)}, status_code=422)
            return read_settings(connection)
        return await db(write)

    def repo_listing(connection):
        return {"repos": repo_folders.listing(connection, github_issues.repos(connection))}

    @router.get("/central/alerts-watch/repo-folders")
    async def get_repo_folders():
        return await db(repo_listing)

    @router.post("/central/alerts-watch/repo-folders/choose")
    async def choose_repo_folder(body: RepoIn):
        """The Mac's chooser for the local copy of one repository of the Central projects; saved only after it is validated."""
        def choose(connection):
            if not github_issues.REPO.fullmatch(body.repo):
                return JSONResponse({"error": "Repositorio no válido."}, status_code=400)
            if body.repo.casefold() not in {r.casefold() for r in github_issues.repos(connection).values()}:
                return JSONResponse({"error": "Ese repositorio no es de ningún proyecto de Central."}, status_code=404)
            try:
                path = fiscal.choose_with_finder(prompt=f"Elige la carpeta de {body.repo}")
                if path:
                    repo_folders.save(connection, body.repo, path)
            except (fiscal.FiscalError, repo_folders.FolderError) as error:
                return JSONResponse({"error": str(error)}, status_code=422)
            return {**repo_listing(connection), "chosen": bool(path)}
        return await db(choose)

    @router.post("/central/alerts-watch/repo-folders/remove")
    async def remove_repo_folder(body: RepoIn):
        def remove(connection):
            repo_folders.remove(connection, body.repo)
            return repo_listing(connection)
        return await db(remove)

    @router.get("/central/alerts-watch/{key}/issue-visibility")
    async def issue_visibility(key: str):
        """Who will see the issue of that alert's errand: «public», «private», «internal» or null when it cannot be known."""
        if not KEY.fullmatch(key):
            return JSONResponse({"error": "Alerta desconocida."}, status_code=404)

        def look(connection):
            row = connection.execute("SELECT errand FROM central_alert_watch WHERE key = ? AND closed_at IS NULL", (key,)).fetchone()
            try:
                errand = json.loads(row["errand"]) if row and row["errand"] else None
            except ValueError:
                errand = None
            if not isinstance(errand, dict) or errand.get("mode") != "issue" or not isinstance(errand.get("repo"), str):
                return JSONResponse({"error": "Esta alerta no va a crear una issue."}, status_code=404)
            return {"repo": errand["repo"], "visibility": github_issues.cached_visibility(errand["repo"])}
        return await db(look)

    @router.get("/central/alerts-watch")
    async def listing():
        return await db(lambda connection: {"alerts": approval.listing(connection)})

    @router.post("/central/alerts-watch/{key}/approve")
    async def approve(key: str, body: ApproveIn):
        if not KEY.fullmatch(key):
            return JSONResponse({"error": "Alerta desconocida."}, status_code=404)

        def send(connection):
            try:
                sent = approval.approve(connection, key, None, "screen", seen=body.fingerprint)
            except approval.ApprovalError as error:
                return JSONResponse({"error": str(error)}, status_code=409)
            except orca_launch.OrcaError as error:
                return JSONResponse({"error": str(error)}, status_code=502)
            return {"bot": sent["bot"], "state": "sent", "mode": sent.get("mode", "errand"), **({"message": sent["message"]} if sent.get("message") else {}),
                    **({"url": sent["url"]} if sent.get("url") else {})}
        return await db(send)

    @router.post("/central/alerts-watch/{key}/assign")
    async def assign(key: str, body: AssignIn):
        """The user's pick of destination for that one alert: the settings stay as they are. Returns the frozen errand to preview."""
        if not KEY.fullmatch(key):
            return JSONResponse({"error": "Alerta desconocida."}, status_code=404)

        def freeze(connection):
            target = central_api.connection_of(connection, secrets)
            if target is None:
                return JSONResponse({"error": "Central no está conectado."}, status_code=409)
            try:
                return {"alert": assigning.assign(connection, target, key, body.destination, subprocess.run)}
            except assigning.AssignError as error:
                return JSONResponse({"error": str(error)}, status_code=error.status)
            except central_api.CentralApiError:
                return JSONResponse({"error": "Central no respondió."}, status_code=502)
        return await db(freeze)

    @router.post("/central/alerts-watch/{key}/dismiss")
    async def dismiss(key: str):
        if not KEY.fullmatch(key):
            return JSONResponse({"error": "Alerta desconocida."}, status_code=404)
        return await db(lambda connection: {"dismissed": approval.dismiss(connection, key)})

    return router
