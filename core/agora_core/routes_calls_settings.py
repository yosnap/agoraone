"""Ajustes › Llamadas: las reglas que avisan al móvil sin que nadie lo pida (`calls_rules`) y el registro reciente
(fecha, regla, tipo y estado; nunca el texto).

- `GET /calls/settings`: reglas, tope diario, horario de silencio, conexión (si hay móvil que avisar) y registro.
- `GET /calls/log?page=N`: el registro de 10 en 10 (página desde 1, más reciente primero).
- `PUT /calls/settings`: cambia solo lo que llega. Todo empieza apagado; encender una regla cuenta como confirmación
  de esos avisos. Con el módulo apagado, 404."""

import re
from contextlib import contextmanager
from typing import Literal

from fastapi import APIRouter, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

from . import calls_log, calls_rules, modules
from .db import DB_NAME, connect
from .settings import Settings

OFF = "El módulo Llamadas está apagado."
HOUR = re.compile(calls_rules.HOUR)


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: StrictBool | None = None
    mode: Literal["message", "call"] | None = None
    hour: str | None = None

    @field_validator("hour")
    @classmethod
    def valid_hour(cls, value):
        if value is not None and not HOUR.fullmatch(value):
            raise ValueError("La hora va como HH:MM.")
        return value


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    meetings: RuleIn | None = None
    commitments: RuleIn | None = None
    orders: RuleIn | None = None
    daily: RuleIn | None = None
    central_alerts: RuleIn | None = None
    cap: int | None = Field(default=None, ge=1, le=50)
    quietFrom: str | None = None
    quietTo: str | None = None

    @field_validator("quietFrom", "quietTo")
    @classmethod
    def valid_hour(cls, value):
        if value is not None and not HOUR.fullmatch(value):
            raise ValueError("La hora va como HH:MM.")
        return value

    @model_validator(mode="after")
    def distinct_quiet_hours(self):
        if self.quietFrom is not None and self.quietFrom == self.quietTo:
            raise ValueError("El silencio no puede empezar y acabar a la misma hora.")
        return self


def calls_settings_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @contextmanager
    def database():
        connection = connect(settings.data_dir / DB_NAME)
        try:
            yield connection
        finally:
            connection.close()

    def read():
        with database() as connection:
            if not modules.state(connection)["llamadas"]:
                return None
            first = calls_log.page(connection, 1)
            return {**calls_rules.settings(connection), "labels": calls_rules.RULES, "log": first["rows"], "logPages": first["pages"], "logTotal": first["total"]}

    def read_log(number: int):
        with database() as connection:
            if not modules.state(connection)["llamadas"]:
                return None
            return calls_log.page(connection, number)

    def write(changes: dict):
        with database() as connection:
            if not modules.state(connection)["llamadas"]:
                return None
            calls_rules.save_settings(connection, changes)
        return read()

    @router.get("/calls/settings")
    async def get_settings():
        found = await run_in_threadpool(read)
        return found if found is not None else JSONResponse({"error": OFF}, status_code=404)

    @router.get("/calls/log")
    async def get_log(page: int = Query(default=1, ge=1)):
        found = await run_in_threadpool(read_log, page)
        return found if found is not None else JSONResponse({"error": OFF}, status_code=404)

    @router.put("/calls/settings")
    async def change(body: SettingsIn):
        changes = {}
        for name in calls_rules.RULES:
            rule = getattr(body, name)
            if rule is not None:
                changes[name] = {k: v for k, v in rule.model_dump().items() if v is not None and (k != "hour" or name == "daily")}
        for key in ("cap", "quietFrom", "quietTo"):
            if getattr(body, key) is not None:
                changes[key] = getattr(body, key)
        found = await run_in_threadpool(write, changes)
        return found if found is not None else JSONResponse({"error": OFF}, status_code=404)

    return router
