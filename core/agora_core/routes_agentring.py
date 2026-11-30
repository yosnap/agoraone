"""Rutas del módulo Llamadas que no caben en las del conector: el estado del proceso `agentring mcp` y «Conectar con
Hermes» (vista previa y confirmación). Solo las usa la tarjeta del conector. Nunca devuelven la clave."""

import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import agentring_hermes, web_api
from .agentring_process import Supervisor
from .agentring_transport import SPEC
from .db import DB_NAME, connect
from .settings import Settings

MAX_BODY = 1024


def agentring_router(settings: Settings, secrets, supervisor: Supervisor) -> APIRouter:
    router = APIRouter(prefix="/agentring")

    def target():
        database = connect(settings.data_dir / DB_NAME)
        try:
            return web_api.connection_of(SPEC, database, secrets)
        finally:
            database.close()

    async def body_of(request: Request) -> dict:
        raw = (await request.body())[: MAX_BODY + 1]
        if len(raw) > MAX_BODY:
            return {}
        try:
            data = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def failure(error: agentring_hermes.HermesConnectError) -> JSONResponse:
        return JSONResponse({"error": str(error)}, status_code=error.status)

    @router.get("/status")
    async def status():
        return await run_in_threadpool(supervisor.status)

    @router.post("/hermes/preview")
    async def hermes_preview():
        try:
            return await run_in_threadpool(lambda: agentring_hermes.preview(supervisor.binary(), target(), settings.data_dir))
        except agentring_hermes.HermesConnectError as error:
            return failure(error)

    @router.post("/hermes/connect")
    async def hermes_connect(request: Request):
        body = await body_of(request)
        try:
            return await run_in_threadpool(lambda: agentring_hermes.connect(
                supervisor.binary(), target(), settings.data_dir, body.get("confirm"), body.get("digest")))
        except agentring_hermes.HermesConnectError as error:
            return failure(error)

    return router
