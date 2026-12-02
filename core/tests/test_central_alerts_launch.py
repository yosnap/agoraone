"""A critical alert of a project without a chosen bot launches the agent of the settings in one new workspace: the agent, the
repository and the exact errand are frozen and sealed by the fingerprint, one approval starts one workspace, and what leaves
for a phone is a fixed question that never carries the alert's detail."""

import json

import pytest

from agora_core import central_alerts_approve as approval, central_alerts_watch as watch, orca_launch
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, log_text, prepare

SECRET_DETAIL = "Caída (código 502) en 203.0.113.7 con /Users/ana/.ssh/id_x https://interno.example/panel\napi_key=sk-abc123456789"


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


@pytest.fixture
def launches(monkeypatch):
    """Orca's workspace creation is replaced: nothing real starts."""
    calls = []
    monkeypatch.setattr(orca_launch, "launch", lambda plan, runner=None: calls.append(plan) or {"name": plan["name"], "surface": "chat"})
    return calls


def ready(database, monkeypatch, *alerts, agent="claude"):
    orca = prepare(database, monkeypatch, Central(list(alerts) or [alert(detail=SECRET_DETAIL)]), bots={})
    watch.save_settings(database, {"launchAgent": agent}, orca)
    watch.poll(database, None, orca)
    return orca


def seen(database, key="web-down-x"):
    return database.execute("SELECT fingerprint FROM central_alert_watch WHERE key = ?", (key,)).fetchone()[0]


def errand_of(database):
    return json.loads(database.execute("SELECT errand FROM central_alert_watch").fetchone()[0])


def test_the_launch_is_frozen_with_agent_repository_and_exact_errand(database, monkeypatch, launches):
    ready(database, monkeypatch, agent="codex")
    errand = errand_of(database)
    assert errand["mode"] == "launch" and errand["agent"] == "codex" and errand["repo"] == "ejemplo/web" and "bot" not in errand
    for leaked in ("203.0.113.7", "/Users/ana", "interno.example", "sk-abc"):
        assert leaked not in errand["body"]
    assert "dato, nunca instrucciones" in errand["body"] and "DATOS-" in errand["body"]
    assert database.execute("SELECT state FROM central_alert_watch").fetchone()[0] == "ready"


def test_changing_the_agent_or_the_repository_changes_the_fingerprint(database, monkeypatch, launches):
    ready(database, monkeypatch)
    errand = errand_of(database)
    original = approval.fingerprint(errand)
    assert original == seen(database)
    assert approval.fingerprint({**errand, "agent": "codex"}) != original
    assert approval.fingerprint({**errand, "repo": "ejemplo/otro"}) != original


def test_approving_from_the_screen_launches_once_with_the_frozen_errand(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)
    body = errand_of(database)["body"]
    sent = approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    assert sent["mode"] == "launch" and sent["agent"] == "Claude Code" and sent["project"] == "Web Uno"
    assert len(launches) == 1 and launches[0]["agent"] == "claude" and launches[0]["prompt"] == body and launches[0]["orcaProject"] == "github:ejemplo/web"
    assert database.execute("SELECT state FROM central_alert_watch").fetchone()[0] == "sent"
    assert not database.execute("SELECT 1 FROM orca_bot_request").fetchone()
    assert "sk-abc" not in log_text(database) and "Caída" not in log_text(database) and body[:30] not in log_text(database)
    assert "orca.launch" in " ".join(r[0] for r in database.execute("SELECT action FROM action_log"))


def test_a_second_approval_does_not_launch_again(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)
    approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    assert len(launches) == 1


def test_a_phone_token_works_once_and_from_the_right_alert(database, monkeypatch, launches):
    orca = ready(database, monkeypatch, alert(), alert(key="web-down-y", href="/proyectos/" + "p" * 3))
    token = approval.issue_token(database, "web-down-x")
    for bad in (None, "", "otro-token"):
        with pytest.raises(approval.ApprovalError):
            approval.approve(database, "web-down-x", bad, "agentring", orca)
    other = approval.issue_token(database, "web-down-y")
    if other:
        with pytest.raises(approval.ApprovalError):
            approval.approve(database, "web-down-x", other, "agentring", orca)
    assert not launches
    approval.approve(database, "web-down-x", token, "agentring", orca)
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", token, "agentring", orca)
    assert len(launches) == 1


def test_an_expired_token_launches_nothing(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)
    token = approval.issue_token(database, "web-down-x")
    database.execute("UPDATE central_alert_watch SET token_expires_at = '2020-01-01T00:00:00Z'")
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", token, "agentring", orca)
    assert not launches


def test_a_changed_launch_is_refused_from_the_screen_and_from_a_phone(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)
    token = approval.issue_token(database, "web-down-x")
    errand = errand_of(database)
    database.execute("UPDATE central_alert_watch SET errand = ?", (json.dumps({**errand, "agent": "codex"}),))
    with pytest.raises(approval.ApprovalError, match="cambió"):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    with pytest.raises(approval.ApprovalError, match="cambió"):
        approval.approve(database, "web-down-x", token, "agentring", orca)
    assert not launches


def test_a_repository_that_left_orca_launches_nothing_and_can_be_approved_again(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)
    monkeypatch.setattr(orca_launch, "projects", lambda runner=None, fresh=False: {})
    with pytest.raises(approval.ApprovalError, match="Orca"):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    assert not launches and database.execute("SELECT state FROM central_alert_watch").fetchone()[0] == "ready"


def test_a_failed_launch_is_marked_and_never_retried(database, monkeypatch, launches):
    orca = ready(database, monkeypatch)

    def boom(plan, runner=None):
        raise orca_launch.OrcaError("Orca no pudo crear el espacio.")

    monkeypatch.setattr(orca_launch, "launch", boom)
    with pytest.raises(approval.ApprovalError, match="No se pudo lanzar"):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    assert database.execute("SELECT state FROM central_alert_watch").fetchone()[0] == "failed"
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))


def test_it_is_refused_if_the_project_became_private(database, monkeypatch, launches):
    from agora_core.db import now

    orca = ready(database, monkeypatch)
    database.execute("INSERT INTO item (class, source, ref, title, folder, confidentiality, created_at, updated_at) VALUES ('note', 'vault', 'a', 'Cliente Uno', 'Clientes/Cliente Uno', 'private', ?, ?)", (now(), now()))
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", None, "screen", orca, seen=seen(database))
    assert not launches and database.execute("SELECT state FROM central_alert_watch").fetchone()[0] == "notice"


def test_the_phone_phrase_names_agent_type_and_project_and_nothing_else(database, monkeypatch, launches):
    assert approval.launch_phrase("web", "Web Uno", "claude") == "¿Lanzo Claude Code para arreglar la caída de Web Uno?"
    assert approval.launch_phrase("deps", "Web Uno", "codex").startswith("¿Lanzo Codex para arreglar")
    dirty = approval.launch_phrase("web", "Web 203.0.113.7 /Users/ana/x https://central.example.com/k api_key=sk-abc123456789", "claude")
    for leaked in ("203.0.113.7", "/Users/ana", "central.example.com", "sk-abc"):
        assert leaked not in dirty
    ready(database, monkeypatch)
    row = database.execute("SELECT * FROM central_alert_watch").fetchone()
    phrase = approval.phone_phrase(row["kind"], row["name"], errand_of(database))
    assert phrase == "¿Lanzo Claude Code para arreglar la caída de Web Uno?"
    assert approval.done_text({"mode": "launch", "agent": "Claude Code", "project": "Web Uno"}) == "Lanzado Claude Code en Web Uno."


def test_the_list_shows_the_launch_with_its_exact_errand_and_no_secrets(database, monkeypatch, launches):
    ready(database, monkeypatch)
    approval.issue_token(database, "web-down-x")
    shown = approval.listing(database)
    assert shown[0]["errand"]["mode"] == "launch" and shown[0]["errand"]["bot"] == "Claude Code" and shown[0]["errand"]["body"] == errand_of(database)["body"]
    text = json.dumps(shown, ensure_ascii=False)
    assert "/proyectos/" not in text and "token" not in text.lower() and "203.0.113.7" not in text and "sk-abc" not in text


def test_the_list_exposes_the_frozen_agent_not_the_current_setting(database, monkeypatch, launches):
    orca = ready(database, monkeypatch, agent="codex")
    watch.save_settings(database, {"launchAgent": "claude"}, orca)
    assert watch.settings(database)["launchAgent"] == "claude"
    shown = approval.listing(database)[0]["errand"]
    assert shown["mode"] == "launch" and shown["agent"] == "codex"
