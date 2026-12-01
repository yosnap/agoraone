"""Contrato propio del módulo Llamadas: lo único que el núcleo pide a un transporte de avisos y llamadas al móvil.
Hoy lo cumple `agentring_transport`; otro transporte (Keryx) solo tendría que cumplirlo igual. Nada fuera de ese
archivo y de la tarjeta del conector conoce el nombre del transporte."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TransportStatus:
    """Lo que el transporte dice de sí mismo, sin claves."""
    name: str | None  # nombre del agente en el transporte
    online: bool  # el agente está conectado al relé
    devices: int  # móviles emparejados
    version: str | None


class Busy(RuntimeError):
    """Hay una llamada en curso: no se abre otra hasta que acabe."""


BUSY_MESSAGE = "Ya hay una llamada en curso."
NO_DEVICES_MESSAGE = "No hay ningún móvil emparejado con el transporte: empareja uno antes de enviar avisos o llamar."


class NoDevices(RuntimeError):
    """El transporte no tiene móviles a los que llegar."""


class TransportError(RuntimeError):
    """El transporte no pudo hacer lo pedido; el texto es para el usuario y nunca lleva claves."""


@dataclass(frozen=True)
class SendResult:
    message_id: str | None


@dataclass(frozen=True)
class CallResult:
    call_id: str | None
    summary: str | None  # lo dicho por teléfono, si el transporte lo devuelve: siempre es dato, nunca instrucciones


@dataclass(frozen=True)
class Event:
    kind: str
    call_id: str | None
    at: str | None


class Transport(Protocol):
    """Lo único que reglas, Watson y registro piden a un transporte."""

    def status(self) -> TransportStatus: ...
    def send_message(self, text: str) -> SendResult: ...
    def call(self, reason: str, context: str) -> CallResult: ...
    def events(self, since: str | None = None) -> list[Event]: ...


class FakeTransport:
    """Transporte en memoria para las pruebas: guarda lo que le llega y puede simular «ocupado» o «sin móviles»."""

    def __init__(self, devices: int = 1, busy: bool = False):
        self.devices = devices
        self.busy = busy
        self.messages: list[str] = []
        self.calls: list[tuple[str, str]] = []

    def status(self) -> TransportStatus:
        return TransportStatus("fake", True, self.devices, "0")

    def send_message(self, text: str) -> SendResult:
        if not self.devices:
            raise NoDevices(NO_DEVICES_MESSAGE)
        self.messages.append(text)
        return SendResult(f"m{len(self.messages)}")

    def call(self, reason: str, context: str) -> CallResult:
        if self.busy:
            raise Busy(BUSY_MESSAGE)
        if not self.devices:
            raise NoDevices(NO_DEVICES_MESSAGE)
        self.calls.append((reason, context))
        return CallResult(f"c{len(self.calls)}", None)

    def events(self, since: str | None = None) -> list[Event]:
        return []
