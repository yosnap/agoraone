"""Shared stand-ins for the tests of Central's critical alerts: Orca's CLI with one registered project, and Central's API."""

import json
import subprocess

from agora_core import central_api, orca_bots, orca_launch
from agora_core.db import now
from test_orca_bots import FakeOrca

P1 = "p" + "1" * 24
NOW = "2026-12-02T10:00:00.000Z"


class Orca(FakeOrca):
    def __call__(self, argv, **kwargs):
        if argv[1:3] == ["project", "list"]:
            self.calls.append(argv[1:])
            listed = [{"id": "github:ejemplo/web", "displayName": "Web Uno", "sourceRepoIds": ["r1"]}]
            return subprocess.CompletedProcess(argv, 0, json.dumps({"ok": True, "result": {"projects": listed}}), "")
        return super().__call__(argv, **kwargs)


def alert(key="web-down-x", kind="web", level="critical", href=f"/proyectos/{P1}", title="Web Uno", detail="Caída (código 502)"):
    return {"key": key, "kind": kind, "level": level, "title": title, "detail": detail, "href": href, "at": NOW}


RECORD = {"id": P1, "name": "Web Uno", "client": {"id": "c" + "1" * 24, "name": "Cliente Uno"}, "repoUrl": "https://github.com/ejemplo/web"}


class Central:
    """What `central_api.request` answers: the list of alerts and the project's record; every call is kept."""

    def __init__(self, alerts=None, record=RECORD):
        self.alerts, self.record, self.calls = list(alerts or []), record, []

    def __call__(self, target, method, path, params=None, body=None, **kwargs):
        self.calls.append(path)
        if path == "/api/v1/alertas":
            return {"alerts": self.alerts}
        if path.startswith("/api/v1/proyectos/"):
            if self.record is None:
                raise central_api.CentralApiError("unreachable", "no")
            return self.record
        raise AssertionError(path)


def prepare(connection, monkeypatch, central, orca=None, *, enabled=True, central_on=True, bots=None):
    """Central module on, connected, rule on, bots chosen and the mailbox created."""
    from agora_core import central_alerts_watch, modules

    orca = orca or Orca()
    orca_launch._listed.update(at=0.0, projects=None)
    monkeypatch.setattr(orca_launch, "binary", lambda: "/Applications/Orca.app/Contents/Resources/bin/orca")
    monkeypatch.setattr(central_api, "connection_of", lambda c, s: object() if central_on else None)
    monkeypatch.setattr(central_api, "request", central)
    monkeypatch.setattr(modules, "state", lambda c: {"central": central_on})
    orca_bots.create(connection, orca, sleep=lambda _s: None)
    central_alerts_watch.save_settings(connection, {"enabled": enabled, "bots": bots if bots is not None else {"web": "b1"}, "serverBot": "b1"}, orca)
    return orca


def log_text(connection) -> str:
    return " ".join(r["detail"] for r in connection.execute("SELECT detail FROM action_log"))
