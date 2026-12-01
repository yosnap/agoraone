"""FastAPI's own error answers ({"detail": ...}) in the shape the interface reads ({"error": "..."}).

Without this, a missing route, a wrong method or a body that fails validation reached the screen as «El backend no
está disponible», which hid the real cause. The log names the route template and the failing fields, never values."""
from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

MESSAGES = {
    404: "El núcleo no tiene esa ruta. Puede que la interfaz y el núcleo sean de versiones distintas.",
    405: "El núcleo no acepta ese método en esta ruta.",
}


def _fields(exc: RequestValidationError) -> str:
    """Where validation failed (body.title, query.limit…), never the value sent: it may carry private text."""
    names = []
    for item in exc.errors()[:5]:
        loc = ".".join(str(part) for part in item.get("loc", ()))
        if loc and loc not in names:
            names.append(loc)
    return ", ".join(names) or "(sin campo)"


def install(app: FastAPI, log: logging.Logger, route_of: Callable[[Request], str]) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        message = MESSAGES.get(exc.status_code) or (exc.detail if isinstance(exc.detail, str) else None)
        log.warning("%s %s respondió %s", request.method, route_of(request), exc.status_code)
        return JSONResponse({"error": message or f"El núcleo respondió {exc.status_code}."},
                            status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = _fields(exc)
        log.warning("%s %s rechazó datos no válidos en %s", request.method, route_of(request), fields)
        return JSONResponse({"error": f"Datos no válidos para el núcleo ({fields})."}, status_code=422)
