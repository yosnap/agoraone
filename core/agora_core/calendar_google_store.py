"""One Google Calendar account, from wire data to the Agenda's existing shapes."""
import base64
import binascii
import hashlib
import re
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

from .calendar_google_http import Reconnect
from .calendar_store import GOOGLE_PREFIX, CalendarError, StaleEvent, _iso, revision

WRITABLE = {"writer", "owner"}
_KEY = re.compile(r"[0-9a-f]{32}")
_EVENT = re.compile(r"[A-Za-z0-9_-]{1,1024}")
_ENCODED = re.compile(r"[A-Za-z0-9_-]{1,1366}")
_NOT_FOUND = "Ese evento ya no está en el calendario."
_STALE = "El evento ha cambiado desde que lo abriste: vuelve a abrirlo para ver cómo está."


def calendar_key(raw_id: str) -> str:
    return hashlib.sha256(raw_id.encode()).hexdigest()[:32]


def _encoded(value: str) -> str:
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def _decoded_event(value: str) -> str:
    if _ENCODED.fullmatch(value):
        try:
            decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()
        except (binascii.Error, UnicodeError):
            pass
        else:
            if _EVENT.fullmatch(decoded) and _encoded(decoded) == value:
                return decoded
    raise CalendarError(_NOT_FOUND)


def _calendar_path(raw_id: str) -> str:
    if not raw_id or raw_id in (".", "..") or raw_id == "primary":
        raise CalendarError("Identificador de Google Calendar no válido.")
    return f"/calendars/{quote(raw_id, safe='')}/events"


def _instant(value: dict) -> tuple[str, bool]:
    if "date" in value:
        # A date belongs to the day as displayed in the Agenda, regardless of the account's time zone.
        return _iso(datetime.combine(date.fromisoformat(value["date"]), datetime.min.time()).astimezone()), True
    moment = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo(value["timeZone"]))
    return _iso(moment), False


def _person(person: dict) -> dict:
    return {"name": person.get("displayName"), "email": person.get("email"), "me": person.get("self") is True,
            "status": person.get("responseStatus") if person.get("responseStatus") in ("accepted", "tentative", "declined") else "pending"}


def _payload(title, start, end, all_day, location, notes, *, previous_all_day: bool | None = None) -> dict:
    begins: dict[str, str | None]
    ends: dict[str, str | None]
    if all_day:
        first = start.astimezone().date()
        last = max(end.astimezone().date(), first + timedelta(days=1))
        begins, ends = {"date": first.isoformat()}, {"date": last.isoformat()}
    else:
        begins, ends = {"dateTime": start.isoformat()}, {"dateTime": end.isoformat()}
    if previous_all_day is not None and previous_all_day != all_day:
        # Google merges the nested values in PATCH. Clear the old date field when switching kinds.
        previous_field = "date" if previous_all_day else "dateTime"
        begins[previous_field] = ends[previous_field] = None
    return {"summary": title, "start": begins, "end": ends, "location": location or "", "description": notes or ""}


class GoogleStore:
    def __init__(self, account_id: str, label: str, request: Callable[..., tuple[int, dict]]):
        self.account_id = account_id
        self.label = label
        self.request_google = request
        self._catalog: dict[str, dict] = {}
        self._catalog_until = 0.0

    @property
    def prefix(self) -> str:
        return f"{GOOGLE_PREFIX}{self.account_id}:"

    def _request(self, method, path, **kwargs) -> dict:
        status, data = self.request_google(method, path, **kwargs)
        if 200 <= status < 300:
            return data
        if status in (404, 410):
            raise CalendarError(_NOT_FOUND)
        if status == 412 and method == "PATCH":
            raise StaleEvent(_STALE)
        if status == 401:
            raise CalendarError("Google Calendar no aceptó la autorización. Vuelve a intentarlo.")
        errors = data.get("error", {})
        reasons = errors.get("errors", []) if isinstance(errors, dict) else []
        limited = isinstance(reasons, list) and any(isinstance(reason, dict) and reason.get("reason") in
                                                   ("rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded") for reason in reasons)
        if status == 429 or limited:
            raise CalendarError("Google Calendar ha alcanzado su límite de consultas. Vuelve a intentarlo más tarde.")
        if status in (400, 422):
            raise CalendarError("Google Calendar rechazó la solicitud por datos no válidos.")
        if status == 403:
            raise CalendarError("Google Calendar no dio permiso para esta operación.")
        if status >= 500 and method in ("POST", "PATCH"):
            raise CalendarError("Google no confirmó la escritura. Comprueba el calendario antes de volver a intentarlo.")
        raise CalendarError("Google Calendar no permitió esta operación.")

    def _pages(self, path: str, params: dict) -> list[dict]:
        found, seen = [], set()
        for _ in range(50):
            page = self._request("GET", path, params=params)
            items = page.get("items", [])
            if not isinstance(items, list):
                break
            found.extend(item for item in items if isinstance(item, dict))
            token = page.get("nextPageToken")
            if not token:
                return found
            if not isinstance(token, str) or token in seen:
                break
            seen.add(token)
            params = {**params, "pageToken": token}
        raise CalendarError("Google Calendar no completó la lectura.")

    def catalog(self, *, fresh=False) -> dict[str, dict]:
        if fresh or time.monotonic() >= self._catalog_until:
            items = self._pages("/users/me/calendarList", {"maxResults": 250, "showHidden": "true"})
            self._catalog = {calendar_key(c["id"]): c for c in items
                             if isinstance(c.get("id"), str) and c["id"] and c["id"] not in (".", "..", "primary")}
            self._catalog_until = time.monotonic() + 60
        return self._catalog

    def status(self) -> dict:
        return {"events": "granted", "reminders": "unavailable"}

    def request(self) -> dict:
        return self.status()

    def calendars(self) -> list[dict]:
        return [{"id": self.prefix + key, "title": c.get("summaryOverride") or c.get("summary") or "Calendario",
                 "kind": "event", "account": self.label, "source": "google", "writable": c.get("accessRole") in WRITABLE}
                for key, c in self.catalog().items()]

    def _shape(self, key: str, item: dict) -> dict:
        raw_id = item.get("id")
        if not isinstance(raw_id, str) or not _EVENT.fullmatch(raw_id):
            raise ValueError("ID de Google Calendar no válido")
        start, all_day = _instant(item["start"])
        end, _ = _instant(item["end"])
        calendar_id = self.prefix + key
        return {"id": f"{calendar_id}:{_encoded(raw_id)}", "calendarId": calendar_id, "title": item.get("summary") or "",
                "start": start, "end": end, "allDay": all_day, "location": item.get("location") or None}

    def read_events(self, start: datetime, end: datetime) -> tuple[list[dict], list[str]]:
        params = {"timeMin": _iso(start), "timeMax": _iso(end), "singleEvents": "true", "showDeleted": "false", "maxResults": 2500}
        found, problems, read = [], [], 0
        for key, calendar in self.catalog().items():
            if calendar.get("accessRole") not in {"reader", *WRITABLE}:
                continue
            try:
                items = self._pages(_calendar_path(calendar["id"]), params)
            except Reconnect:
                raise
            except CalendarError as error:
                problems.append(str(error))
                continue
            read += 1
            for item in items:
                if item.get("status") != "cancelled":
                    try:
                        found.append(self._shape(key, item))
                    except (KeyError, TypeError, ValueError):
                        problems.append("Google devolvió un evento con datos no válidos.")
        if not read and problems:
            raise CalendarError(problems[0])
        return found, list(dict.fromkeys(problems))

    def events(self, start: datetime, end: datetime) -> list[dict]:
        return self.read_events(start, end)[0]

    def _calendar(self, calendar_id: str, *, fresh=False) -> tuple[str, dict]:
        key = calendar_id.removeprefix(self.prefix)
        if not calendar_id.startswith(self.prefix) or not _KEY.fullmatch(key):
            raise CalendarError("Ese calendario no pertenece a esta cuenta de Google.")
        found = self.catalog(fresh=fresh).get(key)
        if found is None:
            raise CalendarError("Ese calendario ya no está en esta cuenta de Google.")
        return key, found

    def _detail(self, event_id: str, *, fresh=False) -> tuple[str, str | None, dict]:
        calendar_id, separator, encoded = event_id.rpartition(":")
        if not separator:
            raise CalendarError(_NOT_FOUND)
        raw_event = _decoded_event(encoded)
        key, calendar = self._calendar(calendar_id, fresh=fresh)
        path = f"{_calendar_path(calendar['id'])}/{quote(raw_event, safe='')}"
        item = self._request("GET", path)
        if item.get("id") != raw_event or item.get("status") == "cancelled" or item.get("recurrence"):
            raise CalendarError(_NOT_FOUND)
        try:
            detail = self._shape(key, item)
        except (KeyError, TypeError, ValueError):
            raise CalendarError("Google devolvió un evento con datos no válidos.") from None
        organizer = item.get("organizer")
        etag = item.get("etag") or None
        person = _person(organizer) if isinstance(organizer, dict) else None
        writable = calendar.get("accessRole") in WRITABLE and isinstance(etag, str) and bool(etag)
        if person is not None:
            # Google's 'self' describes the calendar copy, which may be on a calendar shared by someone else.
            address = person["email"]
            owns_calendar = calendar.get("accessRole") == "owner"
            is_primary = isinstance(address, str) and self._catalog.get(calendar_key(address), {}).get("primary") is True
            person["me"] = (person["me"] and owns_calendar) or is_primary
        else:
            writable = False
        detail.update(notes=item.get("description") or None, url=item.get("hangoutLink") or item.get("htmlLink"),
                      attendees=[_person(p) for p in (item.get("attendees") or []) if isinstance(p, dict)],
                      organizer=person, recurring=bool(item.get("recurringEventId")), modified=etag or item.get("updated"),
                      writable=writable)
        return path, etag, detail

    def detail(self, event_id: str) -> dict:
        return self._detail(event_id)[2]

    def update(self, event_id: str, changes: dict, expected: str) -> None:
        path, etag, detail = self._detail(event_id, fresh=True)
        if revision(detail) != expected:
            raise StaleEvent(_STALE)
        if not detail["writable"] or not detail["organizer"]["me"] or not etag:
            raise CalendarError("Ese evento de Google Calendar no admite cambios.")
        self._request("PATCH", path, etag=etag, params={"sendUpdates": "all"},
                      payload=_payload(changes["title"], changes["startAt"], changes["endAt"], changes["allDay"],
                                       changes["location"], changes["notes"], previous_all_day=detail["allDay"]))

    def create_event(self, calendar_id, title, start, end, all_day, location, notes) -> str:
        key, calendar = self._calendar(calendar_id or "", fresh=True)
        if calendar.get("accessRole") not in WRITABLE:
            raise CalendarError("Ese calendario de Google no admite cambios.")
        made = self._request("POST", _calendar_path(calendar["id"]), payload=_payload(title, start, end, all_day, location, notes))
        raw_id = made.get("id")
        if not isinstance(raw_id, str) or not _EVENT.fullmatch(raw_id):
            raise CalendarError("Google no confirmó el alta. Comprueba el calendario antes de volver a intentarlo.")
        return f"{self.prefix}{key}:{_encoded(raw_id)}"

    def reminders(self, until: datetime) -> list[dict]:
        return []

    def create_reminder(self, calendar_id, title, due, notes) -> str:
        raise CalendarError("Recordatorios no está disponible en Google Calendar.")
