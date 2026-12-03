"""The Agenda reads from the available sources and writes to the one explicitly chosen."""
from collections.abc import Callable, Iterable
from datetime import datetime

from .calendar_google_http import RECONNECT_MESSAGE, Reconnect
from .calendar_store import GOOGLE_PREFIX, CalendarError, CalendarStore


class CompositeStore:
    def __init__(self, native: CalendarStore, google: Callable[[], Iterable[tuple[str, CalendarStore | None]]]):
        self.native = native
        self.google = google

    def status(self) -> dict:
        native = self.native.status()
        google = dict(self.google())
        accounts = sum(source is not None for source in google.values())
        return {**native, "events": "granted" if accounts else native["events"],
                "nativeEvents": native["events"], "googleAccounts": accounts, "googleReconnect": accounts < len(google)}

    def request(self) -> dict:
        status = self.status()
        if status["googleAccounts"] and status["nativeEvents"] != "granted":
            return status
        return self.request_native()

    def request_native(self) -> dict:
        if self.native.status()["events"] != "unavailable":
            self.native.request()
        return self.status()

    def _read(self, action, *, include_reminders=False):
        grants = self.native.status()
        google = list(self.google())
        sources = [(account, source) for account, source in google if source is not None]
        if grants["events"] == "granted" or (include_reminders and grants["reminders"] == "granted"):
            sources.insert(0, ("", self.native))
        found, problems, done = [], [RECONNECT_MESSAGE] if any(source is None for _, source in google) else [], 0
        for account, store in sources:
            try:
                items, notices = action(store, bool(account))
                found.extend(items)
                problems.extend(notices)
                done += 1
            except CalendarError as error:
                problems.append(str(error))
            except Exception:  # noqa: BLE001 - EventKit errors must not block connected Google accounts
                problems.append("No se pudo leer Google Calendar." if account else "No se pudo leer el calendario de macOS.")
        if problems and not done:
            raise CalendarError(problems[0])
        return found, list(dict.fromkeys(problems))

    def read_calendars(self) -> tuple[list[dict], list[str]]:
        return self._read(lambda store, remote: ([{**c, "source": "google" if remote else "native"} for c in store.calendars()], []),
                          include_reminders=True)

    def calendars(self) -> list[dict]:
        return self.read_calendars()[0]

    def read_events(self, start: datetime, end: datetime) -> tuple[list[dict], list[str]]:
        def events(store, _remote):
            read = getattr(store, "read_events", None)
            return read(start, end) if read is not None else (store.events(start, end), [])

        return self._read(events)

    def events(self, start: datetime, end: datetime) -> list[dict]:
        return self.read_events(start, end)[0]

    def _source(self, resource_id: str | None) -> CalendarStore:
        if resource_id and resource_id.startswith(GOOGLE_PREFIX):
            account, separator, _ = resource_id[len(GOOGLE_PREFIX):].partition(":")
            google = dict(self.google())
            if not separator or account not in google:
                raise CalendarError("Esa cuenta de Google Calendar ya no está conectada.")
            source = google[account]
            if source is None:
                raise Reconnect()
            return source
        if self.native.status()["events"] != "granted":
            raise CalendarError("Elige un calendario conectado para el evento.")
        return self.native

    def detail(self, event_id: str) -> dict:
        return self._source(event_id).detail(event_id)

    def update(self, event_id: str, changes: dict, expected: str) -> None:
        self._source(event_id).update(event_id, changes, expected)

    def create_event(self, calendar_id, title, start, end, all_day, location, notes) -> str:
        return self._source(calendar_id).create_event(calendar_id, title, start, end, all_day, location, notes)

    def reminders(self, until: datetime) -> list[dict]:
        return self.native.reminders(until) if self.native.status()["reminders"] == "granted" else []

    def create_reminder(self, calendar_id, title, due, notes) -> str:
        if (calendar_id and calendar_id.startswith(GOOGLE_PREFIX)) or self.native.status()["reminders"] != "granted":
            raise CalendarError("Recordatorios no está disponible en ese calendario.")
        return self.native.create_reminder(calendar_id, title, due, notes)
