"""Herramientas de Watson del módulo Llamadas: solo proponen. Nada sale al móvil hasta que el usuario pulsa «Enviar al
móvil» o «Llamarme ahora» en la tarjeta, viendo el texto exacto (`calls_confirm`); un «sí» en el chat no envía nada.

La propuesta se guarda con su dueño y su conversación igual que las demás tarjetas de Watson, y pasa antes por el
filtro de salida (`agentring_outbound`): lo «solo en este Mac», lo privado y las líneas con pinta de clave no llegan
ni a la tarjeta."""

import json
import secrets as random
import time

from . import agentring_outbound

NAMES = ("avisar_por_telefono", "llamarme")
PROPOSAL_SECONDS = 3600
CARD = "Está en su pantalla, esperando que lo revise. No se ha enviado nada: solo sale si pulsa el botón de la tarjeta."

SPECS = [
    {"name": "avisar_por_telefono", "description": "Propone un aviso de texto al móvil del usuario. Solo abre la tarjeta con el texto exacto; "
     "él decide enviarlo. Solo texto normal: nunca claves ni nada marcado como «solo en este Mac» o privado.",
     "schema": {"type": "object", "required": ["texto"], "properties": {
         "texto": {"type": "string", "description": "El aviso, claro y corto (hasta 4000 caracteres)."},
         "motivo": {"type": "string", "description": "Por qué avisar, en pocas palabras."}}}},
    {"name": "llamarme", "description": "Propone una llamada de voz al móvil del usuario. Solo abre la tarjeta; él decide pulsar «Llamarme ahora». "
     "Úsala solo para algo que no puede esperar.",
     "schema": {"type": "object", "required": ["motivo"], "properties": {
         "motivo": {"type": "string", "description": "Lo que se dirá al descolgar, en una frase (hasta 500 caracteres)."},
         "contexto": {"type": "string", "description": "Detalle que el agente de voz puede usar durante la llamada."}}}},
]


def _error(message: str) -> str:
    return json.dumps({"error": message}, ensure_ascii=False)


async def call(toolbox, name: str, args: dict) -> str:
    if toolbox.owner is None:
        return _error("Proponer avisos al móvil no está disponible con este motor.")
    if name == "llamarme":
        reason, text = str(args.get("motivo") or ""), str(args.get("contexto") or args.get("motivo") or "")
        mode = "call"
    else:
        text, reason = str(args.get("texto") or ""), str(args.get("motivo") or "")
        mode = "message"
    outcome = agentring_outbound.check(text, reason)
    if mode == "call" and outcome.ok and not outcome.reason:
        outcome = agentring_outbound.check(text, text[:agentring_outbound.REASON_LIMIT])
    if not outcome.ok:
        return _error(f"No se puede proponer: {outcome.motive}.")
    now = time.time()
    for key in [k for k, v in toolbox.proposals.items() if v["expires"] < now]:
        del toolbox.proposals[key]
    proposal_id = random.token_urlsafe(12)
    card = {"mode": mode, "text": outcome.text, "reason": outcome.reason}
    toolbox.proposals[proposal_id] = {"owner": toolbox.owner, "conversation_id": toolbox.conversation_id, "call": card, "expires": now + PROPOSAL_SECONDS}
    toolbox._record({"tool": "call_proposal", "id": proposal_id, "proposal": card})
    return json.dumps({"propuesta": {"modo": mode, "caracteres": len(outcome.text)}, "aviso": CARD}, ensure_ascii=False)
