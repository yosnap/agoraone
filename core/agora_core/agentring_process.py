"""El proceso hijo `agentring mcp` del módulo Llamadas (decisión del usuario, 30/11/2026).

Segunda excepción a que AgoraOne no arranca complementos, tras Mi fábrica: el núcleo lanza `agentring mcp` sin shell,
solo con el módulo encendido y el conector configurado; la dirección y la clave van únicamente por el entorno
(`AGENTRING_RELAY_URL`, `AGENTRING_API_KEY`), nunca por argumentos ni al registro, y `AGENTRING_HOME` apunta a una carpeta
propia dentro de los datos de AgoraOne. Se para con SIGTERM (y SIGKILL si no obedece) al apagar el módulo, olvidar el
conector o cerrar AgoraOne. El PID queda anotado: si una sesión anterior murió sin parar al hijo, el siguiente arranque
lo limpia, sin dejar huérfanos. Si `agentring` no está instalado solo se avisa, con la orden; no se instala nada."""

import os
import shutil
import signal
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from . import modules, web_api
from .agentring_transport import INSTALL, SPEC
from .db import DB_NAME, connect
from .web_api import Connection

BINARY = "agentring"
GRACE_SECONDS = 5.0
POLL_SECONDS = 2.0
RETRY_SECONDS = 30.0
MISSING = f"agentring no está instalado en este equipo (necesita Python 3.11 o superior). Instálalo tú con: {INSTALL}"


def agentring_home(data_dir: Path) -> Path:
    return data_dir / "agentring"


def find_binary() -> str | None:
    return shutil.which(BINARY)


def child_env(target: Connection, data_dir: Path) -> dict[str, str]:
    """El entorno del hijo: el del núcleo más lo suyo. La clave solo viaja aquí."""
    home = agentring_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    return {**os.environ, "AGENTRING_RELAY_URL": target.url, "AGENTRING_API_KEY": target.key, "AGENTRING_HOME": str(home)}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _is_agentring(pid: int) -> bool:
    """Que el PID anotado siga siendo de agentring y no de otro proceso que heredó el número."""
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return BINARY in out.stdout


def stop_process(process: subprocess.Popen, grace: float = GRACE_SECONDS) -> None:
    """SIGTERM, y SIGKILL si no acaba a tiempo; siempre lo recoge para no dejar zombis."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    if process.stdin:
        try:
            process.stdin.close()
        except OSError:
            pass


class Supervisor:
    def __init__(self, data_dir: Path, secrets, binary: Callable[[], str | None] = find_binary, grace: float = GRACE_SECONDS,
                 poll: float = POLL_SECONDS):
        self.data_dir, self.secrets, self.binary, self.grace, self.poll = data_dir, secrets, binary, grace, poll
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._note: str | None = None

    @property
    def pid_file(self) -> Path:
        return agentring_home(self.data_dir) / "agentring.pid"

    def clean_leftover(self) -> None:
        """Para al hijo de una sesión anterior que siguiera vivo y borra su PID anotado."""
        try:
            pid = int(self.pid_file.read_text().strip())
        except (OSError, ValueError):
            pid = 0
        if pid > 1 and pid != os.getpid() and _alive(pid) and _is_agentring(pid):
            try:
                os.kill(pid, signal.SIGTERM)
                for _ in range(int(self.grace * 10)):
                    if not _alive(pid):
                        break
                    threading.Event().wait(0.1)
                else:
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.pid_file.unlink(missing_ok=True)

    def status(self) -> dict:
        with self._lock:
            process, note = self._process, self._note
        running = process is not None and process.poll() is None
        installed = self.binary() is not None
        return {"installed": installed, "running": running, "pid": process.pid if running else None,
                "message": MISSING if not installed else note, "install": INSTALL}

    def _target(self) -> Connection | None:
        database = connect(self.data_dir / DB_NAME)
        try:
            return web_api.connection_of(SPEC, database, self.secrets)
        finally:
            database.close()

    def _start(self, binary: str, target: Connection) -> subprocess.Popen:
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        log = open(agentring_home(self.data_dir) / "agentring.log", "ab")  # noqa: SIM115 - lo cierra el hijo al heredarlo
        try:
            process = subprocess.Popen([binary, "mcp"], env=child_env(target, self.data_dir), stdin=subprocess.PIPE,
                                       stdout=subprocess.DEVNULL, stderr=log, start_new_session=True, shell=False)
        finally:
            log.close()
        self.pid_file.write_text(str(process.pid))
        return process

    def _end(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is not None:
            stop_process(process, self.grace)
        self.pid_file.unlink(missing_ok=True)

    def shutdown(self) -> None:
        """Al cerrar AgoraOne: para al hijo en el acto, sin esperar al siguiente repaso."""
        self._end()

    def run(self, own: threading.Event) -> None:
        """Mientras `own` no se active: mantiene un hijo con la conexión guardada y lo cambia si esta cambia."""
        self.clean_leftover()
        launched: Connection | None = None
        retry_at = 0.0
        elapsed = 0.0
        while not own.is_set():
            try:
                target = self._target()
            except Exception:  # noqa: BLE001 - base o almacén no disponibles un momento: se deja todo como está
                target = launched
            binary = self.binary()
            with self._lock:
                process = self._process
            alive = process is not None and process.poll() is None
            if alive and (target is None or target != launched):
                self._end()
                alive = False
            if not alive and process is not None:
                self._end()
                with self._lock:
                    self._note = "agentring se detuvo; se reintenta en unos segundos."
                retry_at = elapsed + RETRY_SECONDS
            if not alive:
                if binary is None:
                    with self._lock:
                        self._note = MISSING
                elif target is None:
                    with self._lock:
                        self._note = "Falta conectar el relé en Conectores."
                elif elapsed >= retry_at:
                    try:
                        started = self._start(binary, target)
                    except OSError:
                        with self._lock:
                            self._note = "No se pudo arrancar agentring."
                        retry_at = elapsed + RETRY_SECONDS
                    else:
                        with self._lock:
                            self._process, self._note = started, None
                        launched = target
            own.wait(self.poll)
            elapsed += self.poll
        self._end()
