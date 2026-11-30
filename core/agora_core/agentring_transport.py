"""Primer transporte del módulo Llamadas: agentring (relé propio o alojado en agentring.io). Solo este archivo, el
proceso `agentring_process` y la tarjeta del conector conocen a agentring; el resto usa `calls_transport`.

La clave `ak_…` vive solo en el almacén de secretos del sistema. «Probar» hace únicamente `GET /v1/status` con la
clave en la cabecera Authorization y devuelve nombre, conexión, móviles y versión: nunca la clave. Se exige https
salvo en este equipo o en una red privada (un relé propio en la red local)."""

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
