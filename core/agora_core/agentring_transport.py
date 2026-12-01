"""Primer transporte del módulo Llamadas: agentring (relé propio o alojado en agentring.io). Solo este archivo, el
proceso `agentring_process` y la tarjeta del conector conocen a agentring; el resto usa `calls_transport`.

La clave `ak_…` vive solo en el almacén de secretos del sistema. «Probar» hace únicamente `GET /v1/status` con la
clave en la cabecera Authorization y devuelve nombre, conexión, móviles y versión: nunca la clave. Se exige https
salvo en este equipo o en una red privada (un relé propio en la red local)."""

import json

from . import calls_transport, web_api
from .web_api import Connection, WebApiError

SECRET = "agentring-api-key"
SETTING = "agentring.connection"
EXAMPLE_URL = "https://agentring.io/t/tu-espacio"
PATH = "/v1/"
PINNED = "v0.2.0"  # la versión probada, fijada por etiqueta: agentring no está en PyPI
INSTALL = f"uv tool install 'agentring[voice] @ git+https://github.com/mutonby/agentring@{PINNED}#subdirectory=daemon'"
ODD = "agentring devolvió una respuesta que no se entiende."

SPEC = web_api.WebApiSpec(
    secret=SECRET, setting=SETTING, key_pattern=r"ak_[A-Za-z0-9_-]{16,128}", key_hint="empieza por «ak_»",
    key_source="el relé de agentring (su panel o `agentring keys`)", example_url=EXAMPLE_URL, name="agentring",
    path_prefix=PATH, private_http=True)


def status(target: Connection) -> calls_transport.TransportStatus:
    answer = web_api.request(SPEC, target, "GET", "/v1/status")
    online, devices = answer.get("agent_online"), answer.get("device_count")
    if not isinstance(online, bool) or not isinstance(devices, int) or isinstance(devices, bool):
        raise WebApiError("error", ODD)
    name, version = answer.get("agent_name"), answer.get("version")
    return calls_transport.TransportStatus(name[:80] if isinstance(name, str) else None, online, devices,
                                           version[:40] if isinstance(version, str) else None)


def probe(target: Connection) -> dict:
    """«Probar»: lo que el relé dice de sí, sin la clave."""
    found = status(target)
    return {"version": found.version, "agentName": found.name, "agentOnline": found.online, "deviceCount": found.devices}


MESSAGE_LIMIT = 4000
MESSAGE_PATH = "/v1/messages"


def _id_of(answer: dict, *keys: str) -> str | None:
    for key in keys:
        value = answer.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value):
            return str(value)[:80]
    return None


class AgentringTransport:
    """El contrato `calls_transport.Transport` sobre agentring: mensajes por REST y llamadas por `agentring mcp`."""

    def __init__(self, target: Connection, data_dir):
        self.target = target
        self.data_dir = data_dir

    def status(self) -> calls_transport.TransportStatus:
        return status(self.target)

    def send_message(self, text: str) -> calls_transport.SendResult:
        # Sin móviles emparejados el relé acepta el mensaje igualmente: se comprueba antes para no decir «Enviado» en falso.
        if self.status().devices == 0:
            raise calls_transport.NoDevices(calls_transport.NO_DEVICES_MESSAGE)
        with web_api.session(SPEC, 30) as (client, deadline):
            code, _, raw = web_api.exchange(SPEC, self.target, "POST", MESSAGE_PATH, None, {"text": text[:MESSAGE_LIMIT]}, client, deadline,
                                            web_api.MAX_BYTES, "application/json", 30)
        body = raw.decode("utf-8", errors="replace")
        # POST /v1/messages responde 201 con `msg_id`; 409 y no_devices son de /v1/calls, no de aquí.
        if code in (400, 404, 422) and "no_devices" in body:
            raise calls_transport.NoDevices(calls_transport.NO_DEVICES_MESSAGE)
        try:
            web_api.refuse(SPEC, code, body, self.target.key)
        except WebApiError as error:
            raise calls_transport.TransportError(str(error)) from None
        return calls_transport.SendResult(_id_of(web_api.json_object(SPEC, body), "msg_id", "message_id", "id"))

    def call(self, reason: str, context: str) -> calls_transport.CallResult:
        from . import agentring_mcp

        result = agentring_mcp.call_tool(self.target, self.data_dir, "call", {"reason": reason, "context": context})
        text = " ".join(part.get("text", "") for part in result.get("content", []) if isinstance(part, dict) and isinstance(part.get("text"), str))
        if "no_devices" in text:
            raise calls_transport.NoDevices(calls_transport.NO_DEVICES_MESSAGE)
        lowered = text.lower()
        if result.get("isError") and ("busy" in lowered or "already on a call" in lowered):
            raise calls_transport.Busy(calls_transport.BUSY_MESSAGE)
        if result.get("isError"):
            raise calls_transport.TransportError("agentring no pudo hacer la llamada.")
        call_id = None
        try:
            parsed = json.loads(text)
            call_id = _id_of(parsed, "call_id", "id") if isinstance(parsed, dict) else None
        except ValueError:
            pass
        return calls_transport.CallResult(call_id, text[:2000] or None)

    def events(self, since: str | None = None) -> list[calls_transport.Event]:
        return []


def transport_of(connection, secrets, data_dir) -> "AgentringTransport | None":
    """El transporte con la conexión guardada (dirección y clave), o None si el conector no está configurado."""
    target = web_api.connection_of(SPEC, connection, secrets)
    return AgentringTransport(target, data_dir) if target else None
