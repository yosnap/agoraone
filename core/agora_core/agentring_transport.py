"""Primer transporte del módulo Llamadas: agentring (relé propio o alojado en agentring.io). Solo este archivo, el
proceso `agentring_process` y la tarjeta del conector conocen a agentring; el resto usa `calls_transport`.

La clave `ak_…` vive solo en el almacén de secretos del sistema. «Probar» hace únicamente `GET /v1/status` con la
clave en la cabecera Authorization y devuelve nombre, conexión, móviles y versión: nunca la clave. Se exige https
salvo en este equipo o en una red privada (un relé propio en la red local)."""

import json

from . import agentring_gemini, calls_transport, web_api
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

    def __init__(self, target: Connection, data_dir, secrets=None):
        self.target = target
        self.data_dir = data_dir
        self.secrets = secrets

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

        try:  # la clave de Gemini se lee aquí, al llamar, y solo aquí: el sondeo no toca el Llavero
            gemini_key = agentring_gemini.read(self.secrets) if self.secrets is not None else None
        except WebApiError as error:
            raise calls_transport.TransportError(str(error)) from None
        result = agentring_mcp.call_tool(self.target, self.data_dir, "call", {"reason": reason, "context": context},
                                         gemini_key=gemini_key)
        text = " ".join(part.get("text", "") for part in result.get("content", []) if isinstance(part, dict) and isinstance(part.get("text"), str))
        if "no_devices" in text:
            raise calls_transport.NoDevices(calls_transport.NO_DEVICES_MESSAGE)
        lowered = text.lower()
        if result.get("isError") and ("busy" in lowered or "already on a call" in lowered):
            raise calls_transport.Busy(calls_transport.BUSY_MESSAGE)
        if result.get("isError"):
            raise calls_transport.TransportError(agentring_gemini.explain(text, self.target.key, gemini_key))
        call_id = None
        try:
            parsed = json.loads(text)
            call_id = _id_of(parsed, "call_id", "id") if isinstance(parsed, dict) else None
        except ValueError:
            pass
        return calls_transport.CallResult(call_id, text[:20000] or None)

    def events(self, since: str | None = None) -> list[calls_transport.Event]:
        """Eventos del relé tras `since` (su `seq`), solo los que importan a la Bandeja: perdida, rechazo, fin y mensajes del móvil."""
        found: list[calls_transport.Event] = []
        reasons: dict[str, str] = {}
        after = since if since and since.isdigit() else "0"
        for _ in range(5):  # un sondeo no se come el relé: como mucho cinco páginas
            answer = web_api.request(SPEC, self.target, "GET", f"/v1/events?after_seq={after}&limit=100")
            rows = answer.get("events")
            if not isinstance(rows, list):
                raise WebApiError("error", ODD)
            for row in rows:
                if isinstance(row, dict):
                    seq = row.get("seq")
                    event = _event_of(row, reasons)
                    if isinstance(seq, int) and not isinstance(seq, bool):
                        after = str(max(int(after), seq))
                        if event:
                            found.append(event)
            if answer.get("has_more") is not True or not rows:
                break
        # Una perdida sin motivo en el relé lo recibe del detalle de la llamada; si no, queda sin motivo.
        return [_with_reason(self, e) if e.kind == "missed" and not e.reason else e for e in found] + (
            [calls_transport.Event("cursor", None, None, after)] if after != (since or "0") else [])

    def call_detail(self, call_id: str) -> "calls_transport.CallDetail | None":
        from urllib.parse import quote
        try:
            answer = web_api.request(SPEC, self.target, "GET", f"/v1/calls/{quote(call_id, safe='')}")
        except WebApiError:
            return None
        state, reason = answer.get("state") or answer.get("status"), answer.get("reason")
        return calls_transport.CallDetail(state[:40] if isinstance(state, str) else None, reason[:200] if isinstance(reason, str) else None)


def _event_of(row: dict, reasons: dict[str, str]) -> "calls_transport.Event | None":
    kind, seq, data = row.get("type"), str(row.get("seq")), row.get("data") if isinstance(row.get("data"), dict) else row
    call_id = _id_of(data, "call_id")
    ts = row.get("ts")
    at = None
    if isinstance(ts, int) and not isinstance(ts, bool) and ts > 0:  # el relé da milisegundos desde 1970
        from datetime import UTC, datetime
        at = datetime.fromtimestamp(ts / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    reason = data.get("reason") if isinstance(data.get("reason"), str) else None
    if kind == "call.invite" and call_id and reason:
        reasons[call_id] = reason[:200]  # el motivo de una llamada perdida viene de su invitación
        return None
    if kind in ("call.missed", "call.decline", "call.end"):
        mapped = {"call.missed": "missed", "call.decline": "declined", "call.end": "ended"}[kind]
        return calls_transport.Event(mapped, call_id, at, seq, (reason[:200] if reason else reasons.get(call_id or "")))
    if kind == "msg.new" and data.get("from") == "user" and isinstance(data.get("text"), str):
        return calls_transport.Event("message", call_id, at, seq, None, data["text"][:4000])
    return None


def _with_reason(transport: "AgentringTransport", event: "calls_transport.Event") -> "calls_transport.Event":
    detail = transport.call_detail(event.call_id) if event.call_id else None
    if not detail or not detail.reason:
        return event
    return calls_transport.Event(event.kind, event.call_id, event.at, event.cursor, detail.reason)


def transport_of(connection, secrets, data_dir) -> "AgentringTransport | None":
    """El transporte con la conexión guardada (dirección y clave), o None si el conector no está configurado."""
    target = web_api.connection_of(SPEC, connection, secrets)
    return AgentringTransport(target, data_dir, secrets) if target else None
