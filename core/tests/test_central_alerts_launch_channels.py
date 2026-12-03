"""A launch on the phone: the fixed question names the agent, the type and the project and nothing else; the reply says what was
started. Orca's workspace creation is replaced, so nothing real runs."""

from datetime import datetime

import pytest

from agora_core import calls_rules, calls_transport, central_alerts_agentring as phone, central_alerts_telegram as bot, central_alerts_watch as watch
from agora_core import modules, orca_launch
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, prepare
from test_central_alerts_agentring import code_of, reply
from test_central_alerts_telegram import CHAT, USER, Fake, press

DETAIL = "Caída (código 502) en 203.0.113.7 con /Users/ana/.ssh/id_x https://interno.example/panel"
DAY = datetime(2026, 12, 2, 12, 0).astimezone()


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    modules.save(connection, {"llamadas": True})
    yield connection
    connection.close()


@pytest.fixture
def launches(monkeypatch):
    calls = []
    monkeypatch.setattr(orca_launch, "launch", lambda plan, runner=None: calls.append(plan) or {"name": plan["name"], "surface": "chat"})
    return calls


def state(database):
    return database.execute("SELECT state FROM central_alert_watch").fetchone()[0]


def test_telegram_asks_the_fixed_question_and_launches_once(database, monkeypatch, launches):
    orca = prepare(database, monkeypatch, Central([alert(detail=DETAIL)]), bots={})
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "telegram": True})
    watch.save_settings(database, {"telegram": True, "launchAgent": "codex"}, orca)
    watch.poll(database, None, orca)
    database.execute("UPDATE telegram_link SET chat_id = ?, user_id = ?, paired_at = '2026-12-02T10:00:00Z' WHERE id = 1", (CHAT, USER))
    database.commit()
    fake = Fake()
    assert bot.notify(database, fake, DAY) == 1
    text = fake.sent[0]["text"]
    assert "¿Lanzo Codex para arreglar la caída de Web Uno?" in text
    for leaked in ("203.0.113.7", "/Users", "interno.example", "502", "http"):
        assert leaked not in text
    assert [label for label, _ in fake.sent[0]["buttons"]] == ["Aprobar", "Descartar"]
    data = fake.sent[0]["buttons"][0][1]
    press(fake, data)
    press(fake, data, n=2)
    bot.poll(database, fake, 0, orca)
    assert len(launches) == 1 and launches[0]["agent"] == "codex" and state(database) == "sent"
    assert fake.answers[0] == "Lanzado Codex en Web Uno."


def test_agentring_asks_the_fixed_question_and_launches_once(database, monkeypatch, launches):
    orca = prepare(database, monkeypatch, Central([alert(detail=DETAIL)]), bots={})
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "llamadas": True})
    calls_rules.save_settings(database, {"central_alerts": {"on": True, "mode": "message"}})
    watch.poll(database, None, orca)
    phone.handle_replies(database, calls_transport.FakeTransport(), orca)
    transport = calls_transport.FakeTransport()
    assert phone.notify(database, transport, DAY) == 1
    text = transport.messages[0]
    assert "¿Lanzo Claude Code para arreglar la caída de Web Uno? Responde SÍ " in text
    for leaked in ("203.0.113.7", "/Users", "interno.example", "502", "http"):
        assert leaked not in text
    code = code_of(transport)
    reply(database, transport, f"SÍ {code}", orca)
    assert transport.messages[-1] == "Lanzado Claude Code en Web Uno."
    reply(database, transport, f"SÍ {code}", orca)
    assert len(launches) == 1 and state(database) == "sent"
