"""Network boundary for Google OAuth and Calendar v3."""
import httpx

from . import tls
from .calendar_store import CalendarError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
SCOPES = (
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events",
)
MISSING_SCOPES_MESSAGE = ("Google no concedió todos los permisos necesarios. "
                          "Conecta la cuenta de nuevo y marca todas las casillas de Google Calendar.")
RECONNECT_MESSAGE = "Vuelve a conectar la cuenta de Google Calendar en Ajustes › Calendarios."


class Reconnect(CalendarError):
    """The account's Google authorization is missing or can no longer be used."""

    def __init__(self):
        super().__init__(RECONNECT_MESSAGE)


def _client() -> httpx.Client:
    return httpx.Client(verify=tls.client_context(), timeout=6, follow_redirects=False)


def _send(method: str, url: str, **kwargs) -> tuple[int, dict]:
    try:
        with _client() as client:
            response = client.request(method, url, **kwargs)
    except httpx.HTTPError:
        if method in ("POST", "PATCH") and url.startswith(API):
            raise CalendarError("Google no confirmó la escritura. Comprueba el calendario antes de volver a intentarlo.") from None
        raise CalendarError("No se pudo contactar con Google Calendar.") from None
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        if 200 <= response.status_code < 300:
            if method in ("POST", "PATCH") and url.startswith(API):
                raise CalendarError("Google no confirmó la escritura. Comprueba el calendario antes de volver a intentarlo.")
            raise CalendarError("Google Calendar dio una respuesta no válida.")
        data = {}
    return response.status_code, data


def token(client_id: str, client_secret: str | None, fields: dict[str, str]) -> dict:
    data = {"client_id": client_id, **fields}
    if client_secret:
        data["client_secret"] = client_secret
    status, result = _send("POST", TOKEN_URL, data=data)
    error = result.get("error")
    if error in ("invalid_grant", "invalid_client"):
        if error == "invalid_grant" and "refresh_token" in fields:
            raise Reconnect()
        raise CalendarError("Google no aceptó el permiso o las credenciales del cliente OAuth de escritorio.")
    if not 200 <= status < 300 or not isinstance(result.get("access_token"), str) or not result["access_token"]:
        raise CalendarError("Google no pudo completar la autorización del calendario.")
    if "scope" in result and (not isinstance(result["scope"], str) or not set(SCOPES).issubset(result["scope"].split())):
        if fields.get("grant_type") == "authorization_code":
            # First connection: there is no account to reconnect yet, so say what Google left out.
            raise CalendarError(MISSING_SCOPES_MESSAGE)
        raise Reconnect()
    return result


def calendar(method: str, path: str, access: str, *, params=None, payload=None, etag=None) -> tuple[int, dict]:
    # The only writes are POST to the collection and PATCH to one event. No action takes a method or URL from the UI.
    parts = path.split("/")
    collection = len(parts) == 4 and parts[:2] == ["", "calendars"] and parts[-1] == "events"
    event = len(parts) == 5 and parts[:2] == ["", "calendars"] and parts[-2] == "events"
    if ((method, path) != ("GET", "/users/me/calendarList")
            and not (collection and method in ("GET", "POST"))
            and not (event and (method == "GET" or method == "PATCH" and etag))):
        raise CalendarError("Operación de calendario no permitida.")
    headers = {"Authorization": f"Bearer {access}"}
    if etag:
        headers["If-Match"] = etag
    return _send(method, API + path, headers=headers, params=params, json=payload)
