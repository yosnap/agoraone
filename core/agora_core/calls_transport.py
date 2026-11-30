"""Contrato propio del módulo Llamadas: lo único que el núcleo pide a un transporte de avisos y llamadas al móvil.
Hoy lo cumple `agentring_transport`; otro transporte (Keryx) solo tendría que cumplirlo igual. Nada fuera de ese
archivo y de la tarjeta del conector conoce el nombre del transporte."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TransportStatus:
    """Lo que el transporte dice de sí mismo, sin claves."""
    name: str | None  # nombre del agente en el transporte
    online: bool  # el agente está conectado al relé
    devices: int  # móviles emparejados
    version: str | None


class Busy(RuntimeError):
    """Hay una llamada en curso: no se abre otra hasta que acabe."""
