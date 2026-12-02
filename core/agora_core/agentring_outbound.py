"""Filtro único de salida del módulo Llamadas: lo que va al móvil (aviso o llamada) pasa siempre por aquí.

Solo sale texto de nivel normal: nunca lo «solo en este Mac», lo privado ni el historial de llamadas del Mac. Tampoco
una línea con pinta de clave. El motivo de una llamada cabe en 500 caracteres y el texto de un aviso en 4000. Lo que no
pasa se omite entero y se anota el motivo, nunca el texto."""

from dataclasses import dataclass

from . import brain_tools, search

REASON_LIMIT = 500
TEXT_LIMIT = 4000
CALLS_OF_THE_MAC = "calls"  # nivel de lo que viene del historial de llamadas del Mac
BLOCKED_LEVELS = frozenset(search.AUDIENCES["external"]) | {CALLS_OF_THE_MAC}


@dataclass(frozen=True)
class Outcome:
    ok: bool
    text: str = ""
    reason: str = ""
    motive: str | None = None  # por qué se omitió, sin el texto


def _clean(text: str) -> str:
    return "\n".join(line.rstrip() for line in str(text or "").strip().splitlines())


def check(text: str, reason: str = "", level: str = "normal") -> Outcome:
    if level in BLOCKED_LEVELS:
        return Outcome(False, motive=f"nivel {level}")
    body, why = _clean(text), " ".join(str(reason or "").split())
    if not body:
        return Outcome(False, motive="sin texto")
    if brain_tools.SECRET_LINE.search(body) or brain_tools.SECRET_LINE.search(why):
        return Outcome(False, motive="línea con pinta de clave")
    if len(why) > REASON_LIMIT:
        return Outcome(False, motive="motivo demasiado largo")
    if len(body) > TEXT_LIMIT:
        return Outcome(False, motive="texto demasiado largo")
    return Outcome(True, body, why)


KIND_WORDS = {"web": "caída de", "ssl": "certificado de", "deps": "dependencias de", "server": "servidor", "patches": "parches de"}
GENERIC_ALERT = "Alerta crítica en Central"
CODE_MINUTES = 30


def central_alert_notice(kind: str, name: str, bot: str | None = None, code: str | None = None, private: bool = False, question: str | None = None) -> str:
    """The fixed phrase of a critical alert of Central: type, name, bot and code, never its detail, an address or a path.
    A private alert says only that there is one; without a destination it asks to open AgoraOne."""
    if private:
        return GENERIC_ALERT + "."
    head = f"{GENERIC_ALERT}: {KIND_WORDS.get(kind, 'alerta de')} {name}."
    if question and code:  # a launch: the fixed question replaces the bot's one
        return f"{head} {question} Responde SÍ {code} o NO {code} ({CODE_MINUTES} min)."
    if bot and code:
        return f"{head} ¿Mando a {bot} el arreglo? Responde SÍ {code} o NO {code} ({CODE_MINUTES} min)."
    if bot or question:  # a destination without code: the approval is made in AgoraOne
        return f"{head} Apruébala en AgoraOne."
    return f"{head} Abre AgoraOne para verla."
