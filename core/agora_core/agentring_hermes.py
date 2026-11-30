"""«Conectar con Hermes» desde la tarjeta del conector de Llamadas (decisión del usuario, 30/11/2026).

`agentring connect hermes` escribe en `~/.hermes` (config.yaml, .env y skills/agentring) y en `~/.agentring`. Por eso aquí:
1. se pide a agentring lo que cambiaría (`--dry-run --json --no-consult`) y se enseña tal cual al usuario;
2. solo si el usuario confirma ese mismo resultado (huella) se hace una copia previa de lo que existe en
   `profile-backups` y después se ejecuta `agentring connect hermes --no-consult`, sin shell;
3. `--no-consult` va siempre: el agente de voz no tiene herramientas.
Nunca se toca `~/.hermes/hermes-agent`."""

import hashlib
import json
import re
import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path

from .agentring_process import MISSING, child_env
from .hermes_tasks import hermes_root
from .web_api import Connection

TIMEOUT_SECONDS = 60
MAX_OUTPUT = 20000
_connecting = threading.Lock()
BASE = ("connect", "hermes", "--no-consult")
BACKED_UP = ("config.yaml", ".env", "skills/agentring")
_KEYS = re.compile(r"\bak_[A-Za-z0-9_-]{8,}|((?:KEY|TOKEN|SECRET|PASS)[A-Z_]*[\"']?\s*[=:]\s*)[\"']?[^\s\"',}]+[\"']?", re.IGNORECASE)
_SECRET_NAME = re.compile(r"key|token|secret|pass", re.IGNORECASE)


class HermesConnectError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _clean(text: str) -> str:
    """Sin claves: lo que agentring cuente de sus archivos nunca saca un valor secreto."""
    return _KEYS.sub(lambda m: (m.group(1) or "") + "***", text)[:MAX_OUTPUT]


def _scrub(value):
    if isinstance(value, str):
        return _clean(value)
    if isinstance(value, list):
        return [_scrub(item) for item in value[:200]]
    if isinstance(value, dict):
        return {str(key)[:100]: "***" if _SECRET_NAME.search(str(key)) and not isinstance(item, (dict, list)) else _scrub(item)
                for key, item in list(value.items())[:200]}
    return value


def _run(binary: str, args: tuple[str, ...], target: Connection, data_dir: Path) -> str:
    env = child_env(target, data_dir)
    env["HERMES_HOME"] = str(hermes_root())
    try:
        done = subprocess.run([binary, *args], env=env, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
                              check=False, shell=False)
    except (OSError, subprocess.SubprocessError):
        raise HermesConnectError(502, "No se pudo ejecutar agentring.") from None
    if done.returncode != 0:
        reason = " ".join(_clean(done.stderr or done.stdout).split())[:300]
        raise HermesConnectError(502, f"agentring no pudo hacerlo: {reason}" if reason else "agentring no pudo hacerlo.")
    return done.stdout


def _dry_run(binary: str, target: Connection, data_dir: Path) -> dict:
    out = _run(binary, (*BASE, "--dry-run", "--json"), target, data_dir)
    try:
        data = json.loads(out)
    except ValueError:
        raise HermesConnectError(502, "agentring devolvió una respuesta que no se entiende.") from None
    return {"changes": _scrub(data), "digest": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()}


def _require(binary: str | None, target: Connection | None) -> tuple[str, Connection]:
    if binary is None:
        raise HermesConnectError(409, MISSING)
    if target is None:
        raise HermesConnectError(409, "Conecta primero el relé de agentring en Conectores.")
    return binary, target


def preview(binary: str | None, target: Connection | None, data_dir: Path) -> dict:
    """Lo que cambiaría, sin escribir nada."""
    binary, target = _require(binary, target)
    found = _dry_run(binary, target, data_dir)
    return {**found, "hermesHome": str(hermes_root()), "willBackUp": [name for name in BACKED_UP if (hermes_root() / name).exists()]}


def backup(data_dir: Path) -> Path | None:
    """Copia lo que `connect hermes` puede tocar en `profile-backups`; None si no había nada que guardar."""
    root = hermes_root()
    found = [name for name in BACKED_UP if (root / name).exists()]
    if not found:
        return None
    folder = data_dir / "profile-backups" / f"agentring-hermes-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
    for name in found:
        source, destination = root / name, folder / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, destination, symlinks=True)
        else:
            shutil.copy2(source, destination)
    return folder


def connect(binary: str | None, target: Connection | None, data_dir: Path, confirmed: bool, digest: object) -> dict:
    """Solo con la confirmación del usuario sobre lo que se le enseñó: copia previa y después el cambio."""
    binary, target = _require(binary, target)
    if confirmed is not True:
        raise HermesConnectError(400, "Hace falta confirmar los cambios que se te han enseñado.")
    if not _connecting.acquire(blocking=False):
        raise HermesConnectError(409, "Ya hay una conexión en curso.")
    try:
        if _dry_run(binary, target, data_dir)["digest"] != digest:
            raise HermesConnectError(409, "Lo que cambiaría ya no es lo que viste: vuelve a revisarlo.")
        folder = backup(data_dir)
        _run(binary, BASE, target, data_dir)
        return {"done": True, "backup": folder.name if folder else None}
    finally:
        _connecting.release()
