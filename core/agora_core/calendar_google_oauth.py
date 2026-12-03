"""Desktop OAuth with a temporary loopback-only browser callback and no URL logging."""
import base64
import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from . import calendar_google_http as google, window_links
from .calendar_google_accounts import GoogleAccounts
from .calendar_store import CalendarError

CALLBACK = "/oauth/google/callback"
LIFETIME = 180
MAX_FLOWS = 8


@dataclass
class _Flow:
    id: str
    owner: str
    account: str | None
    expires: float
    state: str = "waiting"
    message: str | None = None

    def described(self) -> dict:
        return {"id": self.id, "state": self.state, "message": self.message}


class _Listener(HTTPServer):
    def get_request(self):
        request, address = super().get_request()
        request.settimeout(2)
        return request, address

    def handle_error(self, request, client_address):
        pass  # The request line may contain an authorization code.


def _handler(state: str, received: dict):
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            result = None
            if self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}" and len(self.path) <= 8192:
                try:
                    url = urlsplit(self.path)
                    if url.path == CALLBACK and not url.netloc and not url.scheme and not url.fragment:
                        query = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
                        sent = query.get("state", [])
                        code, error = query.get("code", []), query.get("error", [])
                        if len(sent) == 1 and hmac.compare_digest(sent[0].encode(), state.encode()):
                            if len(code) == 1 and 0 < len(code[0]) <= 4096 and not error:
                                result = {"code": code[0]}
                            elif len(error) == 1 and error[0] and not code:
                                result = {"denied": error[0] == "access_denied"}
                except ValueError:
                    pass
            if result is not None:
                received.update(result)
            body = ("Vuelve a AgoraOne para ver el resultado." if result is not None else "Solicitud de autorización no válida.").encode()
            self.send_response(200 if result is not None else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

    return Callback


class GoogleLogin:
    def __init__(self, accounts: GoogleAccounts):
        self.accounts = accounts
        self.lock = threading.Lock()
        self.flows: dict[str, _Flow] = {}
        self.workers: set[threading.Thread] = set()
        self.closed = False

    def state(self, flow_id: str, owner: str) -> dict | None:
        with self.lock:
            flow = self.flows.get(flow_id)
            return flow.described() if flow and flow.owner == owner else None

    def start(self, owner: str, account_id: str | None, label: str, client_id: str, client_secret: str | None) -> dict:
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        received: dict = {}
        now = time.monotonic()
        with self.lock:
            self.flows = {key: f for key, f in self.flows.items() if f.expires + LIFETIME > now}
            if self.closed or len(self.workers) >= MAX_FLOWS:
                raise CalendarError("Hay demasiadas conexiones con Google pendientes. Espera un momento.")
            if any(f.owner == owner and f.state == "waiting" and f.expires > now for f in self.flows.values()):
                raise CalendarError("Ya hay una conexión con Google pendiente en este navegador.")
            try:
                listener = _Listener(("127.0.0.1", 0), _handler(state, received))
            except OSError:
                raise CalendarError("No se pudo abrir la conexión local para la autorización de Google.") from None
            listener.timeout = 0.25
            redirect = f"http://127.0.0.1:{listener.server_port}{CALLBACK}"
            flow = _Flow(secrets.token_urlsafe(24), owner, account_id, now + LIFETIME)
            self.flows[flow.id] = flow
            worker = threading.Thread(target=self._serve, daemon=True,
                                      args=(flow, listener, received, redirect, label, client_id, client_secret, verifier))
            self.workers.add(worker)
            worker.start()
        url = google.AUTH_URL + "?" + urlencode({
            "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "scope": " ".join(google.SCOPES),
            "access_type": "offline", "prompt": "consent select_account", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })
        try:
            opened = window_links.open_in_browser(url)
        except OSError:
            opened = False
        with self.lock:
            if not opened and flow.state == "waiting":
                flow.state, flow.message = "error", "No se pudo abrir el navegador del sistema."
            return flow.described()

    def _waiting(self, flow: _Flow) -> bool:
        with self.lock:
            if flow.state == "waiting" and time.monotonic() >= flow.expires:
                flow.state, flow.message = "expired", "El permiso de Google ha caducado. Vuelve a conectar."
            return flow.state == "waiting"

    def _serve(self, flow, listener, received, redirect, label, client_id, client_secret, verifier):
        try:
            with listener:
                while not received and self._waiting(flow):
                    listener.handle_request()
            if not self._waiting(flow):
                return
            if "code" not in received:
                if received.get("denied"):
                    with self.lock:
                        if flow.state == "waiting":
                            flow.state, flow.message = "denied", "El permiso de Google se ha denegado."
                    return
                raise CalendarError("Google no pudo completar la autorización del calendario.")
            grant = google.token(client_id, client_secret, {"grant_type": "authorization_code", "code": received.pop("code"),
                                                           "redirect_uri": redirect, "code_verifier": verifier})
            primary = self.accounts.identify(grant)
            if not self._waiting(flow):
                return
            self.accounts.save(flow.account, label, client_id, client_secret, grant, primary,
                               still_waiting=lambda: self._waiting(flow))
            with self.lock:
                if flow.state == "waiting":
                    flow.state = "connected"
        except Exception as error:  # noqa: BLE001 - never include an OAuth URL, payload or backend traceback
            with self.lock:
                if flow.state == "waiting":
                    flow.state = "error"
                    flow.message = str(error) if isinstance(error, CalendarError) else "No se pudo completar la conexión con Google."
        finally:
            with self.lock:
                self.workers.discard(threading.current_thread())

    def forget(self, account_id: str) -> None:
        with self.lock:
            for flow in self.flows.values():
                if flow.account == account_id and flow.state == "waiting":
                    flow.state, flow.message = "error", "La cuenta se ha olvidado."
        self.accounts.forget(account_id)

    def close(self) -> None:
        with self.lock:
            self.closed = True
            workers = list(self.workers)
            for flow in self.flows.values():
                if flow.state == "waiting":
                    flow.state = "expired"
        until = time.monotonic() + 3
        for worker in workers:
            worker.join(max(0, until - time.monotonic()))
