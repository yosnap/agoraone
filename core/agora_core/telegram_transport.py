"""El bot de Telegram del usuario (decisión del usuario, 02/12/2026): único módulo que nombra la API de Telegram. La red solo
va a `https://api.telegram.org`, por sondeo largo saliente (`getUpdates`), sin webhooks ni puertos. El token de BotFather vive
solo en el Llavero: nunca sale de este módulo, ni en un registro, ni en un error (la URL lo lleva, así que toda excepción se
enmascara), ni en una respuesta de la API local."""

import logging
import re
from collections.abc import Callable
from typing import Protocol

import httpx

from . import tls, web_api
from .web_api import WebApiError

ACCOUNT = "telegram-bot"
HOST = "https://api.telegram.org"
TOKEN_PATTERN = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,60}")
_MASK = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{20,}")
POLL_SECONDS = 25
TIMEOUT = 10.0
log = logging.getLogger("agora.telegram")
for _name in ("httpx", "httpcore"):  # their INFO line carries the full URL, token included
    logging.getLogger(_name).setLevel(logging.WARNING)


class TelegramError(RuntimeError):
    """Un fallo de Telegram; el mensaje ya va sin el token."""


def valid(token: object) -> bool:
    return isinstance(token, str) and TOKEN_PATTERN.fullmatch(token) is not None


def scrub(text: str, token: str | None = None) -> str:
    if token:
        text = text.replace(token, "***")
    return _MASK.sub("***", text)


def read(secrets) -> str | None:
    """El token guardado, o None si falta; un almacén que no responde levanta el mismo error que `web_api.read_key`."""
    try:
        token = secrets.get(ACCOUNT)
    except Exception:  # noqa: BLE001 - el Llavero lanza sus propias clases por sistema; ninguna lleva el token
        raise WebApiError("config", web_api.NO_STORE) from None
    return token if isinstance(token, str) and token else None


class Transport(Protocol):
    """Lo que el núcleo usa de Telegram; las pruebas lo sustituyen por un falso, sin red."""

    def get_me(self) -> dict: ...

    def get_updates(self, offset: int, wait: int = 0) -> list[dict]: ...

    def send_message(self, chat_id: int, text: str, buttons: list[tuple[str, str]] | None = None) -> int: ...

    def answer_callback(self, callback_id: str, text: str = "") -> None: ...

    def edit_message(self, chat_id: int, message_id: int, text: str) -> None: ...


class TelegramTransport:
    def __init__(self, token: str, client: httpx.Client | None = None):
        self._token = token
        self._client = client or httpx.Client(timeout=TIMEOUT + POLL_SECONDS, follow_redirects=False, verify=tls.client_context())

    def close(self) -> None:
        self._client.close()

    def _call(self, method: str, payload: dict | None = None, timeout: float = TIMEOUT):
        try:
            response = self._client.post(f"{HOST}/bot{self._token}/{method}", json=payload or {}, timeout=timeout)
            data = response.json()
        except Exception as error:  # noqa: BLE001 - httpx lleva la URL (con el token) en su texto
            raise TelegramError(f"No se pudo hablar con Telegram ({type(error).__name__}).") from None
        if not isinstance(data, dict) or data.get("ok") is not True:
            code = data.get("error_code") if isinstance(data, dict) else None
            raise TelegramError(f"Telegram rechazó la petición ({code if isinstance(code, int) else response.status_code}).")
        return data.get("result")

    def get_me(self) -> dict:
        found = self._call("getMe")
        return {"username": found.get("username"), "name": found.get("first_name")} if isinstance(found, dict) else {}

    def get_updates(self, offset: int, wait: int = 0) -> list[dict]:
        found = self._call("getUpdates", {"offset": offset, "timeout": wait, "limit": 50, "allowed_updates": ["message", "callback_query"]}, timeout=wait + TIMEOUT)
        return [u for u in found if isinstance(u, dict)] if isinstance(found, list) else []

    def send_message(self, chat_id: int, text: str, buttons: list[tuple[str, str]] | None = None) -> int:
        payload: dict = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in buttons]]}
        found = self._call("sendMessage", payload)
        return int(found["message_id"]) if isinstance(found, dict) and isinstance(found.get("message_id"), int) else 0

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:180]})

    def edit_message(self, chat_id: int, message_id: int, text: str) -> None:
        self._call("editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": {"inline_keyboard": []}})


def make(secrets) -> Callable[[], Transport | None]:
    """Fábrica para los hilos: devuelve el transporte si hay token; None si falta."""
    held: dict = {"token": None, "transport": None}

    def close() -> None:
        if held["transport"] is not None:
            held["transport"].close()
        held["token"] = held["transport"] = None

    def build() -> Transport | None:
        """Reuses the client while the token is the same; a changed or removed token closes the old one."""
        token = read(secrets)
        if token != held["token"]:
            close()
            if token:
                held["token"], held["transport"] = token, TelegramTransport(token)
        return held["transport"]
    build.close = close
    return build
