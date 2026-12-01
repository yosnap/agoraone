"""El proceso hijo `agentring mcp` del módulo Llamadas (decisión del usuario, 30/11/2026).

Segunda excepción a que AgoraOne no arranca complementos, tras Mi fábrica: el núcleo lanza `agentring mcp` sin shell,
solo con el módulo encendido y el conector configurado; la dirección y la clave van únicamente por el entorno
(`AGENTRING_RELAY_URL`, `AGENTRING_API_KEY`), nunca por argumentos ni al registro, y `AGENTRING_HOME` apunta a una carpeta
propia dentro de los datos de AgoraOne. Se para con SIGTERM (y SIGKILL si no obedece) al apagar el módulo, olvidar el
conector o cerrar AgoraOne. El PID queda anotado: si una sesión anterior murió sin parar al hijo, el siguiente arranque
lo limpia, sin dejar huérfanos. Si `agentring` no está instalado solo se avisa, con la orden; no se instala nada."""

import os
import shlex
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
MAX_LOG_BYTES = 1_000_000
IS_WINDOWS = os.name == "nt"
_ENV_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "USERPROFILE", "APPDATA")
MISSING = f"agentring no está instalado en este equipo (necesita Python 3.11 o superior). Instálalo tú con: {INSTALL}"


def agentring_home(data_dir: Path) -> Path:
    return data_dir / "agentring"


def find_binary() -> str | None:
    return shutil.which(BINARY)


def child_env(target: Connection, data_dir: Path, gemini_key: str | None = None) -> dict[str, str]:
    """El entorno del hijo: solo lo imprescindible del núcleo más lo suyo; las demás claves del núcleo no pasan.
    Las claves de agentring y de Gemini (esta solo si existe) solo viajan aquí."""
    home = agentring_home(data_dir)
    home.mkdir(parents=True, exist_ok=True)
    env = {name: os.environ[name] for name in _ENV_KEEP if name in os.environ}
    env["AGENTRING_RELAY_URL"] = target.url
    env["AGENTRING_API_KEY"] = target.key
    env["AGENTRING_HOME"] = str(home)
    if gemini_key:
        env["GEMINI_API_KEY"] = gemini_key
    return env


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _ps(pid: int, field: str) -> str:
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", f"{field}="], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return " ".join(out.stdout.split())


def _is_agentring_command(command: str, sub: str = "mcp") -> bool:
    """argv exacto de agentring: `<binario> mcp` (o el subcomando `sub`), con o sin el intérprete delante (los scripts de pipx lo llevan)."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return 2 <= len(tokens) <= 3 and tokens[-1] == sub and os.path.basename(tokens[-2]) == BINARY


def process_identity(pid: int) -> str:
    """Hora de inicio y comando del proceso, para reconocerlo después aunque el número de PID se recicle."""
    if IS_WINDOWS:
        return ""
    return f"{_ps(pid, 'lstart')}\n{_ps(pid, 'command')}"


def _signal_group(pid: int, sig: int) -> None:
    """Señal a todo el grupo del hijo (es líder de su sesión); si no lo es, solo a él."""
    try:
        if not IS_WINDOWS and os.getpgid(pid) == pid:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except OSError:
        pass


def _kill_signal() -> int:
    return getattr(signal, "SIGKILL", signal.SIGTERM)


def stop_process(process: subprocess.Popen, grace: float = GRACE_SECONDS) -> None:
    """SIGTERM al grupo y SIGKILL si no acaba a tiempo; siempre lo recoge para no dejar zombis."""
    if process.poll() is None:
        if IS_WINDOWS:
            process.terminate()
        else:
            _signal_group(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            if IS_WINDOWS:
                process.kill()
            else:
                _signal_group(process.pid, _kill_signal())
            process.wait()
    elif not IS_WINDOWS:
        _signal_group(process.pid, _kill_signal())  # restos del grupo si el principal ya había salido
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
        self._closed = False

    @property
    def pid_file(self) -> Path:
        return agentring_home(self.data_dir) / "agentring.pid"

    def clean_leftover(self) -> None:
        """Para al hijo de una sesión anterior que siguiera vivo y borra su PID anotado. Solo si el PID, su hora de
        inicio y su comando coinciden con lo anotado y es `agentring mcp`; en Windows no se puede verificar y no se mata."""
        try:
            lines = self.pid_file.read_text().splitlines()
            pid = int(lines[0].strip())
            noted = "\n".join(lines[1:3])
        except (OSError, ValueError, IndexError):
            pid, noted = 0, ""
        if not IS_WINDOWS and pid > 1 and pid != os.getpid() and _alive(pid) and noted:
            current = process_identity(pid)
            if current == noted and _is_agentring_command(noted.split("\n", 1)[-1]):
                _signal_group(pid, signal.SIGTERM)
                for _ in range(int(self.grace * 10)):
                    if not _alive(pid):
                        break
                    threading.Event().wait(0.1)
                else:
                    _signal_group(pid, _kill_signal())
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

    def _open_log(self):
        path = agentring_home(self.data_dir) / "agentring.log"
        try:
            if path.stat().st_size > MAX_LOG_BYTES:
                path.write_bytes(path.read_bytes()[-MAX_LOG_BYTES // 2:])
        except OSError:
            pass
        return os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "ab")

    def _start(self, binary: str, target: Connection) -> subprocess.Popen:
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if self._closed:
                raise OSError("AgoraOne se está cerrando")
            log = self._open_log()
            options = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if IS_WINDOWS else {"start_new_session": True}
            try:
                process = subprocess.Popen([binary, "mcp"], env=child_env(target, self.data_dir), stdin=subprocess.PIPE,
                                           stdout=subprocess.DEVNULL, stderr=log, shell=False, **options)
            finally:
                log.close()
            try:
                self.pid_file.write_text(f"{process.pid}\n{process_identity(process.pid)}")
                os.chmod(self.pid_file, 0o600)
            except OSError:
                stop_process(process, self.grace)
                raise
        return process

    def _end(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process is not None:
            stop_process(process, self.grace)
        self.pid_file.unlink(missing_ok=True)

    def shutdown(self) -> None:
        """Al cerrar AgoraOne: para al hijo en el acto, sin esperar al siguiente repaso, y ya no arranca más."""
        with self._lock:
            self._closed = True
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
