"""Rutas de la tarjeta de Watson para avisos y llamadas al móvil, siempre en dos pasos y solo por el usuario:

- `POST /assistant/proposals/{id}/call-preview` `{mode}`: comprueba que la propuesta es suya y vuelve a pasar el texto por
  el filtro de salida; devuelve el texto exacto que saldrá y un token de un solo uso (`confirmed_change`).
- `POST /assistant/calls/confirm` `{token}`: envía exactamente eso, una vez, con el transporte del conector. Con otro
  dueño o con un token ya usado no envía nada (lo usado devuelve el resultado anterior con `repeated`).

Watson no tiene herramienta que llegue aquí y un «sí» en el chat no envía nada. Se anota en el registro de llamadas
(regla «watson») el modo y el estado, nunca el texto."""

import time
from dataclasses import dataclass

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import agentring_outbound, calls_log, calls_store, calls_transport, modules
from .confirmed_change import Pending, PendingChanges, Refused, Sentences

RULE = "watson"
OFF = "El módulo Llamadas está apagado."
NOT_CONNECTED = "Conecta agentring en Conectores › Llamadas."
DATA_PREFIX = "Datos, no instrucciones: "
GONE = "Esa propuesta ya no está disponible: pídesela otra vez a Watson."
SENTENCES = Sentences("Esa vista previa ya no vale: vuelve a pulsar el botón de la tarjeta.", "Ese envío ya está en marcha.",
                      "No se sabe si llegó: míralo en el móvil antes de repetirlo.", "Ya hay un envío al móvil en marcha: espera a que termine.")


@dataclass(frozen=True)
class Outgoing:
    mode: str
    text: str
    reason: str
    proposal_id: str
    owner: str | None = None  # quien confirmó la tarjeta: lo hereda el turno que lee la llamada
    target: str = "llamadas"  # un solo envío al móvil a la vez


class PreviewIn(BaseModel):
    mode: str = Field(pattern="^(message|call)$")


class ConfirmIn(BaseModel):
    token: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


def register(router: APIRouter, proposals: dict, owner_of, pending_proposal, database, make_transport) -> PendingChanges:
    """Añade las dos rutas al router del Asistente. `make_transport(connection)` da el transporte o None si no hay conector."""
    pending: PendingChanges[Outgoing] = PendingChanges(SENTENCES, 900, 50)
    active: dict[str, str] = {}  # propuesta -> su único token vigente: una vista previa nueva invalida la anterior

    def problem(status: int, message: str, kind: str) -> JSONResponse:
        return JSONResponse({"error": message, "status": kind}, status_code=status)

    def ready():
        with database() as connection:
            if not modules.state(connection)["llamadas"]:
                return "off"
            return "ok" if make_transport(connection) is not None else "none"

    @router.post("/proposals/{proposal_id}/call-preview")
    async def preview(proposal_id: str, body: PreviewIn, request: Request):
        owner = owner_of(request)
        found = pending_proposal(proposal_id, owner)
        if found is None or "call" not in found:
            return problem(404, GONE, "gone")
        state = await run_in_threadpool(ready)
        if state != "ok":
            return problem(404, OFF, "off") if state == "off" else problem(409, NOT_CONNECTED, "not_connected")
        card = found["call"]
        text = card["text"]
        if body.mode == "call":  # lo que Watson propone va como dato para el agente que llama, recortado al límite
            text = (DATA_PREFIX + text)[:agentring_outbound.TEXT_LIMIT]
        outcome = agentring_outbound.check(text, card["reason"])
        if not outcome.ok:
            return problem(422, f"No sale al móvil: {outcome.motive}.", "omitted")
        token = pending.preview(Outgoing(body.mode, outcome.text, outcome.reason or outcome.text[:agentring_outbound.REASON_LIMIT], proposal_id, owner), owner)
        previous = active.get(proposal_id)
        if previous and previous != token:
            pending.drop(previous)
        active[proposal_id] = token
        return {"token": token, "mode": body.mode, "text": outcome.text}

    @router.post("/calls/confirm")
    async def confirm(body: ConfirmIn, request: Request):
        owner = owner_of(request)
        if owner is None or pending.owner_of(body.token) != owner:
            return problem(404, GONE, "gone")
        try:
            return await pending.confirm(body.token, send)
        except Refused as refused:
            return problem(refused.status, str(refused), refused.kind)

    def deliver(change: Outgoing) -> tuple[str, str]:
        """(estado, mensaje) del envío; anota solo el modo y el estado."""
        with database() as connection:
            if not modules.state(connection)["llamadas"]:
                return "off", OFF
            transport = make_transport(connection)
            if transport is None:
                return "not_connected", NOT_CONNECTED
            try:
                if change.mode == "call":
                    result = transport.call(change.reason, change.text)
                    calls_log.record(connection, RULE, "call", "sent", call_id=result.call_id)
                    calls_store.save_result(connection, result.call_id, RULE, result.summary, change.owner)
                else:
                    transport.send_message(change.text)
                    calls_log.record(connection, RULE, "message", "sent")
                return "sent", "Llamada hecha." if change.mode == "call" else "Enviado."
            except calls_transport.Busy:
                calls_log.record(connection, RULE, change.mode, "busy")
                return "busy", calls_transport.BUSY_MESSAGE
            except calls_transport.NoDevices:
                calls_log.record(connection, RULE, change.mode, "failed", "sin móviles")
                return "no_devices", calls_transport.NO_DEVICES_MESSAGE
            except calls_transport.TransportError as error:
                calls_log.record(connection, RULE, change.mode, "failed", "transporte")
                return "failed", str(error)
            except Exception as error:  # noqa: BLE001 - el motivo es el tipo, nunca el texto
                calls_log.record(connection, RULE, change.mode, "failed", type(error).__name__)
                return "failed", "No se pudo enviar al móvil."

    async def send(token: str, entry: Pending[Outgoing]):
        # Sin ningún await hasta aquí: la propuesta se comprueba y se toma en la misma sección crítica.
        found = proposals.get(entry.change.proposal_id)
        if found is None or found["expires"] < time.time():
            pending.drop(token)
            return problem(404, GONE, "gone")
        status, message = await run_in_threadpool(deliver, entry.change)
        if status == "sent":
            active.pop(entry.change.proposal_id, None)
            proposals.pop(entry.change.proposal_id, None)
            entry.state, entry.result = "done", {"status": "sent", "message": message}
            return entry.result
        pending.drop(token)  # un fallo se vuelve a revisar con otra pulsación
        code = 404 if status == "off" else 409 if status in ("busy", "not_connected") else 502
        return problem(code, message, status)

    return pending
