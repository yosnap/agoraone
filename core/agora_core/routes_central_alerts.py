"""Alertas críticas de Central en la Bandeja y sus ajustes (todo apagado por defecto).

- `GET/PUT /central/alerts-watch/settings`: regla, intervalo, bots de Orca por tipo, bot de servidores, agente de «Arreglar con…» y «saltar el silencio».
- `GET /central/alerts-watch`: la lista para la Bandeja; nunca el `href`, el detalle en bruto ni un token.
- `POST /central/alerts-watch/{key}/approve|dismiss`: desde la pantalla el que aprueba es el usuario al pulsar.
Con el módulo Central apagado, 404."""

import re
import subprocess
from contextlib import contextmanager

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import central_alerts_approve as approval, central_alerts_assign as assigning, central_alerts_watch as watch, central_api, modules, orca_bots, orca_launch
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
