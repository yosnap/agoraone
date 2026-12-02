"""agentring and Telegram on the same alert: each channel keeps its own token, one approval is one sending, and the
Telegram worker neither polls for nothing nor fills the log with a stranger's messages."""

from datetime import datetime

import pytest

from agora_core import calls_rules, calls_transport, central_alerts_agentring as phone, central_alerts_approve as approval
from agora_core import central_alerts_telegram as bot, central_alerts_watch as watch, modules
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, prepare
from test_central_alerts_telegram import CHAT, USER, Fake, Broken, press

DAY = datetime(2026, 12, 2, 12, 0).astimezone()


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    bot._LAST.clear()
    yield connection
    connection.close()


def both(database, monkeypatch):
    orca = prepare(database, monkeypatch, Central([alert(detail="x")]))
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "llamadas": True, "telegram": True})
    calls_rules.save_settings(database, {"central_alerts": {"on": True, "mode": "message"}})
    watch.save_settings(database, {"telegram": True}, orca)
    watch.poll(database, None, orca)
    phone.handle_replies(database, calls_transport.FakeTransport(), orca)
    database.execute("UPDATE telegram_link SET chat_id = ?, user_id = ?, paired_at = '2026-12-02T10:00:00Z' WHERE id = 1", (CHAT, USER))
    database.commit()
    return orca


def sends(orca):
    return [c for c in orca.calls if c[:2] == ["orchestration", "send"]]


def reply(database, transport, text, orca):
    n = database.execute("SELECT COALESCE(MAX(id), 0) FROM calls_event").fetchone()[0] + 1
    database.execute("INSERT INTO calls_event (cursor, kind, call_id, at, text, state, created_at) VALUES (?, 'message', NULL, ?, ?, 'pending', ?)",
                     (f"c{n}", "2026-12-02T12:01:00Z", text, "2026-12-02T12:01:00Z"))
    database.commit()
    return phone.handle_replies(database, transport, orca)


def announce(database):
    sms, fake = calls_transport.FakeTransport(), Fake()
    phone.notify(database, sms, DAY)
    bot.notify(database, fake, DAY)
    return sms, fake, sms.messages[-1].split("SÍ ")[1][:6]


def test_both_channels_hold_a_valid_token_at_once(database, monkeypatch):
    orca = both(database, monkeypatch)
    sms, fake, code = announce(database)
    row = database.execute("SELECT token_hash, telegram_token_hash FROM central_alert_watch").fetchone()
    assert row[0] and row[1] and row[0] != row[1]
    reply(database, sms, f"SÍ {code}", orca)
    assert len(sends(orca)) == 1


def test_the_button_still_works_after_the_phone_announced_last(database, monkeypatch):
    orca = both(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    phone.notify(database, calls_transport.FakeTransport(), DAY)  # the phone issues its token after Telegram's
    press(fake, fake.sent[0]["buttons"][0][1])
    bot.poll(database, fake, 0, orca)
    assert len(sends(orca)) == 1


def test_approving_by_one_channel_leaves_the_other_without_effect(database, monkeypatch):
    orca = both(database, monkeypatch)
    sms, fake, code = announce(database)
    press(fake, fake.sent[0]["buttons"][0][1])
    bot.poll(database, fake, 0, orca)
    reply(database, sms, f"SÍ {code}", orca)
    assert len(sends(orca)) == 1
    row = database.execute("SELECT token_hash, telegram_token_hash FROM central_alert_watch").fetchone()
    assert row[0] is None and row[1] is None


def test_a_failed_telegram_send_keeps_the_phone_code(database, monkeypatch):
    orca = both(database, monkeypatch)
    sms = calls_transport.FakeTransport()
    phone.notify(database, sms, DAY)
    bot.notify(database, Broken(), DAY)
    assert database.execute("SELECT telegram_token_hash FROM central_alert_watch").fetchone()[0] is None
    reply(database, sms, f"SÍ {sms.messages[-1].split('SÍ ')[1][:6]}", orca)
    assert len(sends(orca)) == 1


def test_wrong_phone_codes_do_not_touch_the_telegram_token(database, monkeypatch):
    orca = both(database, monkeypatch)
    sms, fake, code = announce(database)
    bad = "000000" if code != "000000" else "111111"
    for _ in range(3):
        reply(database, sms, f"SÍ {bad}", orca)
    assert database.execute("SELECT telegram_token_hash FROM central_alert_watch").fetchone()[0]
    press(fake, fake.sent[0]["buttons"][0][1])
    bot.poll(database, fake, 0, orca)
    assert len(sends(orca)) == 1


def test_approve_validates_the_channel(database, monkeypatch):
    orca = both(database, monkeypatch)
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", "x", "carrier-pigeon", orca)
    token = approval.issue_token(database, "web-down-x", "telegram")
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "llamadas": True, "telegram": False})
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", token, "telegram", orca)
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "llamadas": True, "telegram": True})
    watch.save_settings(database, {"telegram": False}, orca)
    with pytest.raises(approval.ApprovalError):
        approval.approve(database, "web-down-x", token, "telegram", orca)
    assert sends(orca) == []


def test_no_polling_without_a_paired_chat_or_a_code(database, monkeypatch):
    orca = both(database, monkeypatch)
    database.execute("UPDATE telegram_link SET chat_id = NULL, user_id = NULL")
    database.commit()

    class Spy(Fake):
        def get_updates(self, offset, wait=0):
            raise AssertionError("must not call Telegram")

    assert bot.poll(database, Spy(), 0, orca) == 0
    assert bot._listening(database) is False
    bot.new_code(database)
    assert bot._listening(database) is True


def test_strangers_write_one_log_row_per_chat_and_hour(database, monkeypatch):
    orca = both(database, monkeypatch)
    fake = Fake()
    for n in range(1, 31):
        fake.updates.append({"update_id": n, "message": {"chat": {"id": 999, "type": "private"}, "from": {"id": 999}, "text": f"hola {n}"}})
    fake.updates.append({"update_id": 40, "message": {"chat": {"id": 998, "type": "private"}, "from": {"id": 998}, "text": "otro"}})
    bot.poll(database, fake, 0, orca)
    rows = database.execute("SELECT COUNT(*) FROM action_log WHERE action = 'central.alerta.telegram-mensaje-ajeno'").fetchone()[0]
    assert rows == 2
    for key in list(bot._LAST):
        bot._LAST[key] -= bot.STRANGER_WINDOW + 1  # an hour later
    bot.poll(database, fake, 0, orca)  # the same updates are not read again, so add a new one
    fake.updates.append({"update_id": 50, "message": {"chat": {"id": 999, "type": "private"}, "from": {"id": 999}, "text": "otra vez"}})
    bot.poll(database, fake, 0, orca)
    assert database.execute("SELECT COUNT(*) FROM action_log WHERE action = 'central.alerta.telegram-mensaje-ajeno'").fetchone()[0] == 3


def test_the_transport_is_reused_until_the_token_changes_and_closed_after(monkeypatch):
    from agora_core import telegram_transport as tt

    closed, tokens = [], ["uno"]

    class Client:
        def __init__(self, name):
            self.name = name

        def close(self):
            closed.append(self.name)

    monkeypatch.setattr(tt, "read", lambda secrets: tokens[0])
    monkeypatch.setattr(tt.httpx, "Client", lambda **kw: Client(tokens[0]))
    build = tt.make(None)
    first = build()
    assert build() is first and closed == []
    tokens[0] = "dos"
    second = build()
    assert second is not first and closed == ["uno"]
    build.close()
    assert closed == ["uno", "dos"]
