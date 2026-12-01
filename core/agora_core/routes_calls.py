"""Rutas de la Bandeja de llamadas y de «Revisar la llamada»."""

import re
import secrets
import time
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from . import calls_inbox, calls_tools, calls_turn, modules
from .settings import Settings
from .db import DB_NAME, connect

_OWNER = re.compile(r"[a-f0-9]{64}")


class Decision(BaseModel):
    state: Literal["pending", "done", "dismissed"]


def calls_router(settings: Settings, deps: calls_turn.Deps) -> APIRouter:
    router = APIRouter()

    def db(work):
        def task():
            connection = connect(settings.data_dir / DB_NAME)
            try:
                return work(connection)
            finally:
                connection.close()
        return run_in_threadpool(task)

    def owner_of(request: Request) -> str | None:
        owner = request.headers.get("x-agora-owner", "")
        return owner if _OWNER.fullmatch(owner) else None

    @router.get("/calls/summaries")
    async def summaries(request: Request, state: Literal["pending", "done", "dismissed"] = "pending", limit: int = 100):
        owner, limit = owner_of(request), max(1, min(limit, 300))

        def work(connection):
            if not modules.state(connection)["llamadas"]:
                return [], {"pending": 0, "done": 0, "dismissed": 0, "quiet": 0}
            return calls_inbox.summaries(connection, state, limit, owner), calls_inbox.counts(connection)
        items, counted = await db(work)
        return {"items": items, "counts": counted, "problem": None}

    @router.put("/calls/summaries/{event_id}")
    async def decide(event_id: int, body: Decision):
        def work(connection):
            if not modules.state(connection)["llamadas"]:
                return None
            return calls_inbox.decide(connection, event_id, body.state)
        found = await db(work)
        if found is None:
            return JSONResponse({"error": calls_inbox.OFF}, status_code=409)
        if not found:
            return JSONResponse({"error": calls_inbox.GONE}, status_code=404)
        return {"ok": True}

    @router.post("/calls/summaries/{event_id}/review")
    async def review(event_id: int, request: Request):
        """«Revisar la llamada»: crea la conversación del dueño de la cookie y lanza el turno una sola vez."""
        owner = owner_of(request)
        if not owner:
            return JSONResponse({"error": "Falta el propietario."}, status_code=400)

        def prepare(connection):
            if not modules.state(connection)["llamadas"]:
                return "off", None
            call = calls_inbox.call_of(connection, event_id)
            return "ok", call if call and calls_inbox.reviewable_by(connection, call, owner) else None
        status, call_id = await db(prepare)
        if status == "off":
            return JSONResponse({"error": calls_inbox.OFF}, status_code=409)
        if not call_id:
            return JSONResponse({"error": calls_inbox.GONE}, status_code=404)
        done = await calls_turn.launch(call_id, owner, deps)
        if done is None:
            return JSONResponse({"error": "Esa llamada ya se revisó o no se puede revisar ahora: el turno no se lanza dos veces."}, status_code=409)
        return done

    @router.post("/calls/summaries/{event_id}/callback-proposal")
    async def callback_proposal(event_id: int, request: Request):
        """La voz solo deja la propuesta de devolver la llamada; aquí se convierte en una tarjeta con vista previa y
        «Llamarme ahora» o «Enviar al móvil», que pasan por el mismo camino con confirmación que las de Watson."""
        owner = owner_of(request)
        if not owner:
            return JSONResponse({"error": "Falta el propietario."}, status_code=400)

        def work(connection):
            if not modules.state(connection)["llamadas"]:
                return "off", None
            row = connection.execute("SELECT reason FROM calls_event WHERE id = ? AND kind = 'callback'", (event_id,)).fetchone()
            return "ok", (row["reason"] if row else None)
        status, reason = await db(work)
        if status == "off":
            return JSONResponse({"error": calls_inbox.OFF}, status_code=409)
        if not reason:
            return JSONResponse({"error": calls_inbox.GONE}, status_code=404)
        proposal_id = secrets.token_urlsafe(12)
        deps.proposals[proposal_id] = {"owner": owner, "conversation_id": None, "call": {"mode": "call", "text": reason, "reason": reason},
                                       "expires": time.time() + calls_tools.PROPOSAL_SECONDS}
        return {"proposalId": proposal_id, "text": reason}

    return router
