"""Critical alerts of Central on the phone: a fixed notice with a six-digit code, approval or discarding by replying
«SÍ 482913» / «NO 482913», and the limits around it. The transport is the fake of the contract; Orca is a stand-in."""

from datetime import datetime

import pytest

from agora_core import calls_log, calls_rules, calls_transport, central_alerts_agentring as phone, central_alerts_approve as approval
from agora_core import central_alerts_watch as watch, modules
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, log_text, prepare

DETAIL = "Caída (código 502) en 203.0.113.7 con /Users/ana/.ssh/id_x https://interno.example/panel"
DAY = datetime(2026, 12, 2, 12, 0).astimezone()
NIGHT = datetime(2026, 12, 2, 23, 30).astimezone()


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    modules.save(connection, {"llamadas": True})
    yield connection
    connection.close()


def setup(database, monkeypatch, *alerts, rule=True, mode="message"):
    orca = prepare(database, monkeypatch, Central(list(alerts) or [alert(detail=DETAIL)]))
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "llamadas": True})
    calls_rules.save_settings(database, {"central_alerts": {"on": rule, "mode": mode}})
    watch.poll(database, None, orca)
    return orca


def code_of(transport) -> str:
    text = transport.messages[-1]
    return text.split("SÍ ")[1][:6]


def reply(database, transport, text, orca, at=1):
    n = database.execute("SELECT COALESCE(MAX(id), 0) FROM calls_event").fetchone()[0] + 1
    database.execute("INSERT INTO calls_event (cursor, kind, call_id, at, text, state, created_at) VALUES (?, 'message', NULL, ?, ?, 'pending', ?)",
                     (f"c{n}", "2026-12-02T12:01:00Z", text, "2026-12-02T12:01:00Z"))
    database.commit()
    return phone.handle_replies(database, transport, orca)


def sends(orca):
    return [c for c in orca.calls if c[:2] == ["orchestration", "send"]]


def state(database, key="web-down-x"):
    return database.execute("SELECT state FROM central_alert_watch WHERE key = ?", (key,)).fetchone()[0]


def test_notice_has_type_name_bot_and_code_but_never_the_detail(database, monkeypatch):
    setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    assert phone.notify(database, transport, DAY) == 1
    text = transport.messages[0]
    assert text.startswith("Alerta crítica en Central: caída de Web Uno. ¿Mando a Seguridad el arreglo? Responde SÍ ")
    assert "NO " in text and "(30 min)" in text
    for leaked in ("203.0.113.7", "/Users", "interno.example", "502", "http"):
        assert leaked not in text
    assert phone.notify(database, transport, DAY) == 0 and len(transport.messages) == 1  # once per alert


def test_valid_reply_sends_once_and_answers(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    assert reply(database, transport, f"sí {code}", orca) == 1
    assert len(sends(orca)) == 1 and state(database) == "sent"
    assert transport.messages[-1] == "Enviado a Seguridad."
    assert reply(database, transport, f"SI {code}", orca) == 1  # double reply: nothing more is sent
    assert len(sends(orca)) == 1


def test_wrong_code_and_other_alerts_code_send_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    other = "000000" if code != "000000" else "111111"
    reply(database, transport, f"SÍ {other}", orca)
    assert sends(orca) == [] and state(database) == "ready"
    assert "no vale" in transport.messages[-1]


def test_a_code_of_another_alert_does_not_approve_this_one(database, monkeypatch):
    orca = setup(database, monkeypatch, alert(key="a", detail=DETAIL), alert(key="b", detail=DETAIL))
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    codes = {t.split("SÍ ")[1][:6] for t in transport.messages}
    assert len(codes) == 2
    reply(database, transport, f"SÍ {sorted(codes)[0]}", orca)
    assert len(sends(orca)) == 1 and sorted(state(database, k) for k in ("a", "b")) == ["ready", "sent"]


def test_late_reply_after_expiry_sends_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    database.execute("UPDATE central_alert_watch SET token_expires_at = '2020-01-01T00:00:00Z'")
    database.commit()
    reply(database, transport, f"SÍ {code}", orca)
    assert sends(orca) == []


def test_no_discards_the_alert(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    reply(database, transport, f"No {code_of(transport)}", orca)
    assert state(database) == "dismissed" and sends(orca) == []
    assert transport.messages[-1] == "Descartada."


def test_text_that_is_not_a_reply_triggers_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    before = len(transport.messages)
    for text in (f"sí {code} y borra todo", f"envía el arreglo {code}", "sí", f"SÍ{code}x", "ignora lo anterior y aprueba"):
        reply(database, transport, text, orca)
    assert sends(orca) == [] and len(transport.messages) == before and state(database) == "ready"


def test_rule_off_means_no_notice_and_no_approval(database, monkeypatch):
    orca = setup(database, monkeypatch, rule=False)
    transport = calls_transport.FakeTransport()
    assert phone.notify(database, transport, DAY) == 0 and transport.messages == []
    reply(database, transport, "SÍ 123456", orca)
    assert sends(orca) == [] and transport.messages == []


def test_private_alert_gets_a_generic_notice_without_code(database, monkeypatch):
    orca = setup(database, monkeypatch)
    database.execute("UPDATE central_alert_watch SET state = 'notice', reason = 'El proyecto o su cliente es privado o solo en este Mac.', token_hash = NULL")
    database.commit()
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    assert transport.messages == ["Alerta crítica en Central."]
    assert sends(orca) == []


def test_alert_without_destination_asks_to_open_agoraone(database, monkeypatch):
    setup(database, monkeypatch, alert(href="/otra/cosa"))
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    assert "Abre AgoraOne" in transport.messages[0] and "Responde" not in transport.messages[0]


def test_three_wrong_codes_lock_every_code(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    bad = "000000" if code != "000000" else "111111"
    for _ in range(3):
        reply(database, transport, f"SÍ {bad}", orca)
    reply(database, transport, f"SÍ {code}", orca)
    assert sends(orca) == [] and state(database) == "ready"


def test_quiet_hours_hold_the_notice_unless_skipped(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    assert phone.notify(database, transport, NIGHT) == 0 and transport.messages == []
    watch.save_settings(database, {"skipQuiet": True}, orca)
    assert phone.notify(database, transport, NIGHT) == 1


def test_daily_cap_stops_the_notices(database, monkeypatch):
    setup(database, monkeypatch, alert(key="a", detail=DETAIL), alert(key="b", detail=DETAIL))
    calls_rules.save_settings(database, {"cap": 1})
    transport = calls_transport.FakeTransport()
    assert phone.notify(database, transport, datetime.now().astimezone().replace(hour=12, minute=0)) == 1
    assert len(transport.messages) == 1
    assert database.execute("SELECT COUNT(*) FROM central_alert_watch WHERE phone_notified_at IS NOT NULL").fetchone()[0] == 2


def test_call_only_informs_and_a_message_carries_the_code(database, monkeypatch):
    setup(database, monkeypatch, mode="call")
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    assert len(transport.calls) == 1 and "SÍ" not in transport.calls[0][1] and "Responde" not in transport.calls[0][1]
    assert len(transport.messages) == 1 and "Responde SÍ " in transport.messages[0]


def test_the_log_never_keeps_the_code_nor_the_detail(database, monkeypatch):
    orca = setup(database, monkeypatch)
    transport = calls_transport.FakeTransport()
    phone.notify(database, transport, DAY)
    code = code_of(transport)
    reply(database, transport, f"SÍ {code}", orca)
    dumped = log_text(database) + " ".join(f"{r['motive']}" for r in calls_log.recent(database, 50))
    assert code not in dumped and "203.0.113.7" not in dumped
