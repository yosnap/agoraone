"""Rutas del emparejado del bot de Telegram (la tarjeta del conector): estado, código de un solo uso y olvidar el chat.
Nunca devuelven el token del bot."""

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from . import central_alerts_telegram as telegram, modules
from .db import DB_NAME, connect
from .settings import Settings

OFF = "El módulo Telegram está apagado: enciéndelo en su tarjeta."
NO_TOKEN = "Guarda antes el token del bot."


def telegram_router(settings: Settings, secrets) -> APIRouter:
    router = APIRouter(prefix="/telegram")

    def work(action):
        database = connect(settings.data_dir / DB_NAME)
        try:
            return action(database)
        finally:
            database.close()

    @router.get("/pairing")
    async def status():
        return await run_in_threadpool(lambda: work(telegram.state))

    @router.post("/pairing/code")
    async def code():
        from . import telegram_transport

        def make(database):
            if not modules.state(database)["telegram"]:
                return JSONResponse({"error": OFF}, status_code=409)
            try:
                if telegram_transport.read(secrets) is None:
                    return JSONResponse({"error": NO_TOKEN}, status_code=409)
            except Exception:  # noqa: BLE001
                return JSONResponse({"error": NO_TOKEN}, status_code=503)
            return telegram.new_code(database)
        return await run_in_threadpool(lambda: work(make))

    @router.delete("/pairing")
    async def forget():
        def clear(database):
            telegram.unpair(database)
            return telegram.state(database)
        return await run_in_threadpool(lambda: work(clear))

    return router
