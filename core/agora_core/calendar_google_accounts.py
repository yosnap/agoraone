"""Google Calendar authorizations for this installation, with one credential slot per account."""
import json
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from typing import Protocol

from . import calendar_google_http as google, system_words
from .calendar_google_store import GoogleStore
from .calendar_store import CalendarError
from .db import DB_NAME, connect
from .engines import Secrets


class CalendarSecrets(Secrets, Protocol):
    def put(self, account: str, value: str) -> None: ...
    def delete(self, account: str) -> None: ...


def _slot(account_id: str) -> str:
    return f"google-calendar:{account_id}"


def _keyring_error() -> CalendarError:
    return CalendarError(f"No se pudo usar {system_words.KEYSTORE}. Comprueba que esté disponible e inténtalo de nuevo.")


def _expiry(data: dict) -> float:
    seconds = data.get("expires_in")
    return time.monotonic() + (max(0, min(seconds, 3600) - 30) if type(seconds) is int else 0)


class _Session:
    def __init__(self, account_id: str, label: str, client_id: str, secrets: CalendarSecrets):
        self.client_id = client_id
        self.secrets = secrets
        self.slot = _slot(account_id)
        self.lock = threading.Lock()
        self.store = GoogleStore(account_id, label, self.request)
        self.closed = False
        self.reconnect = False
        self.access = ""
        self.until = 0.0

    def _refresh(self) -> None:
        try:
            kept = self.secrets.get(self.slot)
        except Exception:  # noqa: BLE001 - backend errors must not carry keyring values
            raise _keyring_error() from None
        if not kept:
            raise google.Reconnect()
        try:
            credentials = json.loads(kept)
            refresh = credentials["refresh_token"]
            client_secret = credentials.get("client_secret")
            if not isinstance(refresh, str) or not refresh or client_secret is not None and not isinstance(client_secret, str):
                raise ValueError
        except (TypeError, ValueError, KeyError, AttributeError):
            raise google.Reconnect() from None
        response = google.token(self.client_id, client_secret, {"grant_type": "refresh_token", "refresh_token": refresh})
        rotated = response.get("refresh_token")
        if isinstance(rotated, str) and rotated and rotated != refresh:
            try:
                self.secrets.put(self.slot, json.dumps({**credentials, "refresh_token": rotated}))
            except Exception:  # noqa: BLE001
                raise _keyring_error() from None
        self.access, self.until = response["access_token"], _expiry(response)

    def request(self, method, path, **kwargs) -> tuple[int, dict]:
        with self.lock:
            if self.closed:
                raise CalendarError("Esa cuenta de Google Calendar ya no está conectada.")
            if self.reconnect:
                raise google.Reconnect()
            try:
                if time.monotonic() >= self.until:
                    self._refresh()
                status, result = google.calendar(method, path, self.access, **kwargs)
                if status == 401:
                    self.until = 0
                    self._refresh()
                    status, result = google.calendar(method, path, self.access, **kwargs)
                    if status == 401:
                        self.until = 0
                return status, result
            except google.Reconnect:
                self.reconnect, self.access = True, ""
                raise


class GoogleAccounts:
    def __init__(self, data_dir, secrets: CalendarSecrets):
        self.path = data_dir / DB_NAME
        self.secrets = secrets
        self.lock = threading.RLock()
        self.sessions: dict[str, _Session] = {}

    def _rows(self) -> list:
        with closing(connect(self.path)) as db:
            return db.execute("SELECT id, label, client_id, primary_key FROM google_calendar_account ORDER BY label, id").fetchall()

    def _session(self, row) -> _Session:
        account_id = row["id"]
        session = self.sessions.get(account_id)
        if session is None:
            session = self.sessions[account_id] = _Session(account_id, row["label"], row["client_id"], self.secrets)
        return session

    def _state(self, session: _Session) -> str:
        try:
            return "reconnect" if session.reconnect or not self.secrets.get(session.slot) else "connected"
        except Exception:  # noqa: BLE001
            return "unavailable"

    def sources(self) -> list[tuple[str, GoogleStore | None]]:
        with self.lock:
            sessions = [(row["id"], self._session(row)) for row in self._rows()]
            return [(account_id, session.store if self._state(session) == "connected" else None)
                    for account_id, session in sessions]

    def list(self) -> list[dict]:
        with self.lock:
            described = []
            for row in self._rows():
                session = self._session(row)
                described.append({"id": row["id"], "label": row["label"], "clientId": row["client_id"],
                                  "state": self._state(session)})
            return described

    def identify(self, grant: dict) -> str:
        # The grant identifies the account through its primary calendar, using only Calendar scopes.
        access = grant["access_token"]
        checking = GoogleStore("", "", lambda method, path, **kwargs: google.calendar(method, path, access, **kwargs))
        primary = next((key for key, row in checking.catalog().items() if row.get("primary") is True), None)
        if primary is None:
            raise CalendarError("Google no devolvió el calendario principal. Comprueba qué cuenta autorizaste.")
        return primary

    def save(self, account_id: str | None, label: str, client_id: str, client_secret: str | None, grant: dict, primary: str,
             *, still_waiting: Callable[[], bool]) -> None:
        refresh = grant.get("refresh_token")
        if not isinstance(refresh, str) or not refresh:
            raise CalendarError("Google no dio permiso para mantener la cuenta conectada. Vuelve a autorizarla.")
        new_id = account_id or uuid.uuid4().hex
        candidate = _Session(new_id, label, client_id, self.secrets)
        candidate.access, candidate.until = grant["access_token"], _expiry(grant)

        with self.lock, closing(connect(self.path)) as db:
            current = db.execute("SELECT id, label, client_id, primary_key FROM google_calendar_account WHERE id = ?", (new_id,)).fetchone()
            if account_id and (current is None or current["primary_key"] != primary):
                raise CalendarError("Autoriza la misma cuenta de Google que quieres volver a conectar.")
            if db.execute("SELECT 1 FROM google_calendar_account WHERE primary_key = ? AND id <> ?", (primary, new_id)).fetchone():
                raise CalendarError("Esa cuenta de Google Calendar ya está añadida. Puedes volver a conectarla desde su ficha.")
            previous = self._session(current) if current else candidate
            with previous.lock:
                # Check after waiting for in-flight requests. Forget serializes its deletion with this write.
                if not still_waiting():
                    return
                try:
                    prior = self.secrets.get(candidate.slot)
                    self.secrets.put(candidate.slot, json.dumps({"refresh_token": refresh, "client_secret": client_secret}))
                except Exception:  # noqa: BLE001
                    raise _keyring_error() from None
                try:
                    db.execute("INSERT INTO google_calendar_account (id, label, client_id, primary_key) VALUES (?, ?, ?, ?) "
                               "ON CONFLICT(id) DO UPDATE SET label = excluded.label, client_id = excluded.client_id",
                               (new_id, label, client_id, primary))
                    db.commit()
                except Exception:  # noqa: BLE001
                    try:
                        if prior is None:
                            self.secrets.delete(candidate.slot)
                        else:
                            self.secrets.put(candidate.slot, prior)
                    except Exception:  # noqa: BLE001
                        raise _keyring_error() from None
                    raise CalendarError("No se pudo guardar esa cuenta de Google Calendar.") from None
                if current:
                    previous.closed, previous.access = True, ""
                self.sessions[new_id] = candidate

    def forget(self, account_id: str) -> None:
        with self.lock, closing(connect(self.path)) as db:
            row = db.execute("SELECT id, label, client_id FROM google_calendar_account WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                return
            session = self._session(row)
            with session.lock:
                try:
                    self.secrets.delete(session.slot)
                    if self.secrets.get(session.slot) is not None:
                        raise _keyring_error()
                except Exception:  # noqa: BLE001
                    raise _keyring_error() from None
                session.closed, session.access = True, ""
                db.execute("DELETE FROM google_calendar_account WHERE id = ?", (account_id,))
                # Privacy choices stay scoped to the old account ID, which is not reused.
                db.commit()
            self.sessions.pop(account_id, None)
