"""The card of the Telegram bot in «Conectores»: only the token of the user's own bot (BotFather), kept in the system
keychain and never returned. The pairing (chat) is managed by `central_alerts_telegram` and `routes_telegram`."""

import sqlite3

from . import central_alerts_telegram, telegram_transport, web_api
from .connectors import ConnectorError, _state as state_of

BAD_TOKEN = "El token de Telegram no tiene el formato de BotFather (números, dos puntos y letras)."
NO_TOKEN = "Escribe el token del bot que te dio BotFather."


class TelegramAdapter:
    hint = None

    def state(self, connection: sqlite3.Connection, secrets) -> dict:
        try:
            has_key, store = telegram_transport.read(secrets) is not None, None
        except web_api.WebApiError as error:
            has_key, store = False, str(error)
        link = central_alerts_telegram.state(connection)
        configured = {"hasKey": has_key, **link}
        return state_of("saved" if has_key else "not_configured", configured, None, store)

    def save(self, connection: sqlite3.Connection, secrets, body: dict) -> None:
        token = body.get("key")
        if token is None:
            if "key" in body:
                self.forget(connection, secrets)
            return
        if not isinstance(token, str) or not telegram_transport.valid(token.strip()):
            raise ConnectorError(BAD_TOKEN)
        previous = None
        try:
            previous = telegram_transport.read(secrets)
            secrets.put(telegram_transport.ACCOUNT, token.strip())
        except Exception:  # noqa: BLE001 - the keychain's own classes never carry the token
            raise ConnectorError("No se pudo guardar en el Llavero.", 503) from None
        if previous != token.strip():
            central_alerts_telegram.unpair(connection)  # another bot: the old chat is not paired with it

    def test(self, connection: sqlite3.Connection, secrets, body: dict) -> dict:
        token = body.get("key")
        try:
            token = token.strip() if isinstance(token, str) else telegram_transport.read(secrets)
        except web_api.WebApiError as error:
            raise ConnectorError(str(error), 503) from None
        if not token:
            raise ConnectorError(NO_TOKEN)
        if not telegram_transport.valid(token):
            raise ConnectorError(BAD_TOKEN)
        try:
            me = telegram_transport.TelegramTransport(token).get_me()
        except telegram_transport.TelegramError as error:
            raise ConnectorError(telegram_transport.scrub(str(error), token), 502, "unreachable") from None
        username = me.get("username") if isinstance(me, dict) else None
        return {"status": "ok", "bot": username if isinstance(username, str) else None}

    def forget(self, connection: sqlite3.Connection, secrets) -> None:
        try:
            secrets.put(telegram_transport.ACCOUNT, None)
        except Exception:  # noqa: BLE001
            raise ConnectorError("No se pudo olvidar del Llavero.", 503) from None
        central_alerts_telegram.unpair(connection)
