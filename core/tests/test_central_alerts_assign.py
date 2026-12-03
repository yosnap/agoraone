"""Assigning an alert of Central by hand: any destination, notices on the screen only, private refused, settings untouched."""

import json
import subprocess

import pytest
from alerts_support import Central, Orca, alert, prepare
from test_orca_bots import FakeOrca  # noqa: F401 - keeps the fake importable for the shared support

from agora_core import central_alerts_approve as approval, central_alerts_assign as assigning, central_alerts_local as local, central_alerts_telegram as telegram, central_alerts_watch as watch
from agora_core import github_issues, orca_launch
from agora_core.db import DB_NAME, connect, migrate

NOTICE = alert(key="ssl-soon-x", kind="ssl", level="warning", title="Certificado de Web Uno", detail="Caduca en 10 días")


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


def start(database, monkeypatch, *alerts, bots=None):
    return prepare(database, monkeypatch, Central(list(alerts) or [alert(), NOTICE]), bots=bots if bots is not None else {})


def test_a_notice_is_assigned_to_a_bot_only_on_screen_and_never_reaches_the_phone(database, monkeypatch):
    orca = start(database, monkeypatch)
    bot = watch.settings(database)  # noqa: F841
    chosen = orca_launch_bot(orca)
    shown = assigning.assign(database, object(), "ssl-soon-x", f"bot:{chosen}", orca)
    assert shown["screenOnly"] and shown["state"] == "ready" and shown["errand"]["body"].startswith("Aviso de Central")
    assert database.execute("SELECT screen_only FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == 1
    assert approval.issue_token(database, "ssl-soon-x", "telegram") is None and approval.issue_token(database, "ssl-soon-x") is None
    pending = database.execute("SELECT key FROM central_alert_watch WHERE state IN ('ready', 'notice') AND closed_at IS NULL AND screen_only = 0").fetchall()
    assert pending == []


def orca_launch_bot(orca):
    from agora_core import orca_bots

    return next(b["id"] for b in orca_bots.bots(orca) if not b["paused"])


def test_assigning_does_not_change_the_settings(database, monkeypatch):
    orca = start(database, monkeypatch)
    before = watch.settings(database)
    assigning.assign(database, object(), "web-down-x", "agent:codex", orca)
    assert watch.settings(database) == before
    assert json.loads(database.execute("SELECT errand FROM central_alert_watch").fetchone()[0])["agent"] == "codex"


def test_an_invalid_destination_is_a_400(database, monkeypatch):
    orca = start(database, monkeypatch)
    for bad in ("", "agent:gemini", "bot:", "bot:a b", "rm -rf", "vscode;ls"):
        with pytest.raises(assigning.AssignError) as caught:
            assigning.assign(database, object(), "web-down-x", bad, orca)
        assert caught.value.status == 400


def test_a_private_project_cannot_be_assigned_and_stays_a_notice(database, monkeypatch):
    from agora_core.db import now

    orca = start(database, monkeypatch)
    watch.poll(database, None, orca)
    database.execute("INSERT INTO item (class, source, ref, title, folder, confidentiality, created_at, updated_at) VALUES ('note', 'vault', 'a', 'Cliente Uno', 'Clientes/Cliente Uno', 'private', ?, ?)", (now(), now()))
    with pytest.raises(assigning.AssignError) as caught:
        assigning.assign(database, object(), "web-down-x", "agent:claude", orca)
    assert caught.value.status == 409
    assert database.execute("SELECT state FROM central_alert_watch WHERE key = 'web-down-x'").fetchone()[0] == "notice"


def test_a_sent_alert_cannot_be_assigned_again(database, monkeypatch):
    orca = start(database, monkeypatch)
    watch.poll(database, None, orca)
    database.execute("UPDATE central_alert_watch SET state = 'sent' WHERE key = 'web-down-x'")
    with pytest.raises(assigning.AssignError) as caught:
        assigning.assign(database, object(), "web-down-x", "agent:claude", orca)
    assert caught.value.status == 409


def test_a_notice_is_closed_when_central_stops_listing_it(database, monkeypatch):
    orca = start(database, monkeypatch)
    assigning.assign(database, object(), "ssl-soon-x", "issue", orca)
    watch.poll(database, None, orca)
    assert database.execute("SELECT closed_at FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] is None
    from agora_core import central_api

    monkeypatch.setattr(central_api, "request", Central([alert()]))
    watch.poll(database, None, orca)
    assert database.execute("SELECT closed_at FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] is not None


def test_create_issue_goes_through_gh_with_the_frozen_errand(database, monkeypatch):
    orca = start(database, monkeypatch)
    shown = assigning.assign(database, object(), "ssl-soon-x", "issue", orca)
    assert shown["errand"]["mode"] == "issue" and shown["errand"]["bot"] == "Crear issue"
    made = []
    monkeypatch.setattr(github_issues, "create", lambda issue, runner=None: made.append(issue) or "https://github.com/ejemplo/web/issues/7")
    done = approval.approve(database, "ssl-soon-x", None, "screen", orca, seen=shown["fingerprint"])
    assert done["url"].endswith("/issues/7") and made[0]["repo"] == "ejemplo/web" and "DATOS-" in made[0]["body"]
    assert database.execute("SELECT state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == "sent"


def test_vscode_without_code_installed_is_a_clear_error_and_runs_nothing(database, monkeypatch):
    orca = start(database, monkeypatch)
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    monkeypatch.setattr(local, "code_binary", lambda: None)
    calls = []
    with pytest.raises(approval.ApprovalError, match="code"):
        approval.approve(database, "ssl-soon-x", None, "screen", lambda *a, **k: calls.append(a), seen=shown["fingerprint"])
    assert calls == [] and database.execute("SELECT state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == "ready"


def test_vscode_opens_the_folder_with_an_argument_list_and_copies_the_errand(database, monkeypatch, tmp_path):
    orca = start(database, monkeypatch)
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    (tmp_path / ".git").mkdir()
    monkeypatch.setattr(local, "code_binary", lambda: "/usr/bin/code")
    monkeypatch.setattr(local, "_folder", lambda connection, errand, runner: ("ejemplo/web", str(tmp_path)))
    monkeypatch.setattr(local, "_copy", lambda text, runner: True)
    calls = []

    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "", "")

    done = approval.approve(database, "ssl-soon-x", None, "screen", runner, seen=shown["fingerprint"])
    assert done["copied"] and calls[0][0] == ["/usr/bin/code", str(tmp_path)] and not calls[0][1].get("shell")


def test_a_local_errand_reaches_the_phone_only_as_a_plain_notice(database, monkeypatch):
    orca = start(database, monkeypatch)
    watch.poll(database, None, orca)
    assigning.assign(database, object(), "web-down-x", "issue", orca)
    row = database.execute("SELECT * FROM central_alert_watch WHERE key = 'web-down-x'").fetchone()
    text, buttons = telegram._texts(database, row)
    assert buttons is False and approval.issue_token(database, "web-down-x", "telegram") is None


def test_a_failed_alert_is_not_reopened_by_assigning(database, monkeypatch):
    orca = start(database, monkeypatch)
    watch.poll(database, None, orca)
    database.execute("UPDATE central_alert_watch SET state = 'failed', reason = 'timeout' WHERE key = 'web-down-x'")
    before = tuple(database.execute("SELECT * FROM central_alert_watch WHERE key = 'web-down-x'").fetchone())
    with pytest.raises(assigning.AssignError) as caught:
        assigning.assign(database, object(), "web-down-x", "agent:claude", orca)
    assert caught.value.status == 409
    assert tuple(database.execute("SELECT * FROM central_alert_watch WHERE key = 'web-down-x'").fetchone()) == before


def test_a_screen_only_notice_is_refused_on_any_phone_channel(database, monkeypatch):
    orca = start(database, monkeypatch)
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    for channel in ("agentring", "telegram"):
        with pytest.raises(approval.ApprovalError, match="pantalla"):
            approval.approve(database, "ssl-soon-x", "token", channel, lambda *a, **k: None, seen=shown["fingerprint"])
    assert database.execute("SELECT state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == "ready"


def test_vscode_failing_to_open_leaves_the_alert_ready(database, monkeypatch, tmp_path):
    orca = start(database, monkeypatch)
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    monkeypatch.setattr(local, "code_binary", lambda: "/usr/bin/code")
    monkeypatch.setattr(local, "_folder", lambda connection, errand, runner: ("ejemplo/web", str(tmp_path)))
    monkeypatch.setattr(local, "_copy", lambda text, runner: True)
    with pytest.raises(approval.ApprovalError, match="error"):
        approval.approve(database, "ssl-soon-x", None, "screen", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "boom"), seen=shown["fingerprint"])
    assert database.execute("SELECT state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == "ready"


def test_reassigning_an_alert_that_became_a_notice_keeps_it_on_the_screen(database, monkeypatch):
    orca = start(database, monkeypatch)
    database.execute("INSERT INTO central_alert_watch (key, kind, name, first_seen_at, last_seen_at, state, closed_at, screen_only) "
                     "VALUES ('ssl-soon-x', 'ssl', 'antes', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'closed', '2026-12-01T00:00:00Z', 0)")
    database.commit()
    assigning.assign(database, object(), "ssl-soon-x", f"bot:{orca_launch_bot(orca)}", orca)
    row = database.execute("SELECT screen_only, name, state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()
    assert row["screen_only"] == 1 and row["name"] == "Certificado de Web Uno" and row["state"] == "ready"
    assert approval.issue_token(database, "ssl-soon-x") is None and approval.issue_token(database, "ssl-soon-x", "telegram") is None
