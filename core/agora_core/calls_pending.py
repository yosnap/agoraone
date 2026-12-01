"""Lo que espera una confirmación del usuario y la regla «encargos que esperan confirmación» puede avisar al móvil:

- Permisos de Hermes: el servidor de escritorio cuenta las herramientas que esperan «Permitir» y se lo cuenta al núcleo
  (`POST /internal/hermes/pending`, solo el total). Aquí se recuerda desde cuándo hay alguna esperando.
- Propuestas de Watson: las tarjetas (nota, evento, correo, CRMDev, llamada...) que siguen sin confirmar ni descartar;
  su diccionario vive en memoria (`routes_assistant`) y una tarjeta que caduca sigue ahí hasta que se crea otra, así que
  se avisa de toda la que lleve más de 30 minutos, también pasada la hora; cada una se avisa una sola vez.

Al móvil solo salen frases fijas con el número y el tipo, nunca el texto de la herramienta ni de la propuesta."""

import threading
import time

PROPOSAL_SECONDS = 3600  # lo que dura una propuesta: de su caducidad sale cuándo se creó
HERMES_WAIT = 120.0  # un permiso recién pedido no se avisa: lo normal es que el usuario lo vea en segundos
PROPOSAL_WAIT = 1800.0
KINDS = {"note": "nota", "reorg": "reorganización", "event": "evento", "quote": "presupuesto", "issue": "issue", "rule": "regla",
         "chatReply": "respuesta", "cleanup": "limpieza de correo", "call": "llamada", "crmdev": "cambio en CRMDev", "mail": "correo"}

_LOCK = threading.Lock()
_STATE: dict = {"count": 0, "since": None}
_PROPOSALS: dict | None = None


def bind_proposals(proposals: dict) -> None:
    """El diccionario de propuestas de Watson (el mismo objeto: se lee, nunca se cambia)."""
    global _PROPOSALS
    _PROPOSALS = proposals


def set_hermes(count: int, at: float | None = None) -> None:
    """El total de permisos de Hermes que esperan. Si sube, el plazo de gracia empieza de nuevo."""
    at = time.time() if at is None else at
    with _LOCK:
        if count <= 0:
            _STATE.update(count=0, since=None)
        elif count > _STATE["count"] or _STATE["since"] is None:
            _STATE.update(count=count, since=at)
        else:
            _STATE["count"] = count


def hermes_waiting(at: float | None = None) -> tuple[int, float] | None:
    """(cuántos, desde cuándo) si hay permisos esperando más de `HERMES_WAIT`; None si no."""
    at = time.time() if at is None else at
    with _LOCK:
        count, since = _STATE["count"], _STATE["since"]
    return (count, since) if count > 0 and since is not None and at - since >= HERMES_WAIT else None


def reset() -> None:
    global _PROPOSALS
    with _LOCK:
        _STATE.update(count=0, since=None)
    _PROPOSALS = None


def stale_proposals(at: float | None = None) -> list[tuple[str, str]]:
    """(id, tipo) de las propuestas sin confirmar desde hace más de `PROPOSAL_WAIT`, estén o no caducadas."""
    at = time.time() if at is None else at
    found = []
    for proposal_id, proposal in list((_PROPOSALS or {}).items()):
        expires = proposal.get("expires")
        if not isinstance(expires, (int, float)) or at - (expires - PROPOSAL_SECONDS) < PROPOSAL_WAIT:
            continue
        found.append((str(proposal_id), next((label for key, label in KINDS.items() if key in proposal), "propuesta")))
    return found


def hermes_phrase(count: int) -> tuple[str, str]:
    return "Hermes espera tu permiso", f"Hermes espera tu permiso en {count} herramienta{'s' if count != 1 else ''}."


def proposals_phrase(kinds: list[str]) -> tuple[str, str]:
    count = len(kinds)
    names = ", ".join(sorted(set(kinds)))
    noun = "propuestas" if count != 1 else "propuesta"
    return "Watson espera tu confirmación", f"Tienes {count} {noun} de Watson sin confirmar ({names})."
