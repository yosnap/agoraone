"""La clave de Gemini de las llamadas de voz (decisión del usuario, 01/12/2026): agentring genera la voz con Gemini Live
de Google y su herramienta `call` exige `GEMINI_API_KEY`. La clave vive solo en el Llavero, nunca vuelve al cliente (solo
«guardada» o «falta») y solo la recibe el entorno del proceso hijo; nunca va a un `.env` en disco ni al registro."""

import logging
import re

ACCOUNT = "agentring-gemini"
ENV_NAME = "GEMINI_API_KEY"
KEY_PATTERN = re.compile(r"[A-Za-z0-9_\-]{20,200}")
MISSING_KEY = "Falta la clave de Gemini: añádela en Conectores › agentring."
MISSING_VOICE = "Falta agentring[voice] en este equipo: reinstala agentring con esa opción (la orden está en Conectores › agentring)."
GENERIC = "agentring no pudo hacer la llamada."
LOG_LIMIT = 500
_TOKENS = re.compile(r"(AIza[A-Za-z0-9_\-]{10,}|ak_[A-Za-z0-9_\-]{8,})")
log = logging.getLogger("agora.agentring")


def valid(key: object) -> bool:
    return isinstance(key, str) and KEY_PATTERN.fullmatch(key) is not None


def read(secrets) -> str | None:
    """La clave guardada, o None si falta o el almacén no responde."""
    try:
        key = secrets.get(ACCOUNT)
    except Exception:  # noqa: BLE001 - el Llavero lanza sus propias clases por sistema; ninguna lleva la clave
        return None
    return key if isinstance(key, str) and key else None


def scrub(text: str, *secrets: str | None) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return _TOKENS.sub("***", text)


def explain(text: str, *secrets: str | None) -> str:
    """El mensaje para la tarjeta de un fallo de `call`: dice qué falta si se sabe; si no, deja el texto de agentring
    saneado en el registro del núcleo y devuelve el mensaje genérico."""
    if ENV_NAME in text:
        return MISSING_KEY
    if "voice support is not installed" in text.lower():
        return MISSING_VOICE
    clean = " ".join(scrub(text, *secrets).split())[:LOG_LIMIT]
    if clean:
        log.warning("agentring no pudo hacer la llamada: %s", clean)
    return GENERIC
