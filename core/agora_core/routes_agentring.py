"""Rutas del módulo Llamadas que no caben en las del conector: el estado del proceso `agentring mcp` y «Conectar con
Hermes» (vista previa y confirmación). Solo las usa la tarjeta del conector. Nunca devuelven la clave."""

import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import agentring_gemini, agentring_hermes, modules, web_api
from .agentring_process import Supervisor
from .agentring_serve import ServeSupervisor
from .agentring_transport import SPEC
from .db import DB_NAME, connect
from .settings import Settings

MAX_BODY = 1024
OFF = "El módulo Llamadas está apagado: enciéndelo en Ajustes para conectar con Hermes."


def agentring_router(settings: Settings, secrets, supervisor: Supervisor, serve: ServeSupervisor | None = None) -> APIRouter:
    router = APIRouter(prefix="/agentring")

    def target():
        database = connect(settings.data_dir / DB_NAME)
        try:
            return web_api.connection_of(SPEC, database, secrets)
        finally:
            database.close()

    def module_on() -> bool:
        database = connect(settings.data_dir / DB_NAME)
        try:
            return bool(modules.state(database)["llamadas"])
        finally:
            database.close()

    async def body_of(request: Request) -> dict:
        try:
            if int(request.headers.get("content-length", "0")) > MAX_BODY:
                return {}
        except ValueError:
            return {}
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

    @router.get("/receive")
    async def receive_status():
        if serve is None:
            return JSONResponse({"error": "No disponible."}, status_code=404)
        return await run_in_threadpool(lambda: {**serve.status(), "module_on": module_on()})

    @router.put("/receive")
    async def receive_set(request: Request):
        if serve is None:
            return JSONResponse({"error": "No disponible."}, status_code=404)
        body = await body_of(request)
        on = body.get("enabled")
        if not isinstance(on, bool):
            return JSONResponse({"error": "Falta «enabled»."}, status_code=400)

        def apply():
            if on and not module_on():
                return JSONResponse({"error": "El módulo Llamadas está apagado: enciéndelo en Ajustes."}, status_code=409)
            if on:
                blocker = serve.blocker()
                if blocker:
                    return JSONResponse({"error": blocker}, status_code=409)
            serve.set_enabled(on)
            return {**serve.status(), "module_on": module_on()}

        return await run_in_threadpool(apply)

    @router.get("/status")
    async def status():
        def answer():
            return {**supervisor.status(), "module_on": module_on()}

        return await run_in_threadpool(answer)

    @router.get("/gemini")
    async def gemini_state():
        try:
            return {"saved": await run_in_threadpool(lambda: agentring_gemini.read(secrets) is not None)}
        except web_api.WebApiError:
            return JSONResponse({"error": web_api.NO_STORE}, status_code=503)

    @router.put("/gemini")
    async def gemini_save(request: Request):
        key = (await body_of(request)).get("key")
        key = key.strip() if isinstance(key, str) else key
        if not agentring_gemini.valid(key):
            return JSONResponse({"error": "La clave de Gemini no tiene un formato válido."}, status_code=422)
        try:
            await run_in_threadpool(secrets.put, agentring_gemini.ACCOUNT, key)
        except Exception:  # noqa: BLE001 - el Llavero no responde; nunca se guarda en claro
            return JSONResponse({"error": web_api.NO_STORE}, status_code=503)
        return {"saved": True}

    @router.delete("/gemini")
    async def gemini_forget():
        try:
            await run_in_threadpool(secrets.put, agentring_gemini.ACCOUNT, None)
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": web_api.NO_STORE}, status_code=503)
        return {"saved": False}

    @router.post("/hermes/preview")
    async def hermes_preview():
        if not await run_in_threadpool(module_on):
            return JSONResponse({"error": OFF}, status_code=409)
        try:
            return await run_in_threadpool(lambda: agentring_hermes.preview(supervisor.binary(), target(), settings.data_dir))
        except agentring_hermes.HermesConnectError as error:
            return failure(error)

    @router.post("/hermes/connect")
    async def hermes_connect(request: Request):
        if not await run_in_threadpool(module_on):
            return JSONResponse({"error": OFF}, status_code=409)
        body = await body_of(request)
        try:
            return await run_in_threadpool(lambda: agentring_hermes.connect(
                supervisor.binary(), target(), settings.data_dir, body.get("confirm"), body.get("digest")))
        except agentring_hermes.HermesConnectError as error:
            return failure(error)

    return router
