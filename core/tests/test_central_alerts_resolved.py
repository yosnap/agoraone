"""Notice of «resuelta» on the channels that announced the alert: only after a poll that came after the closing, once, off by
default, never a call, and with the quiet hours and the daily cap of the original notice."""

from datetime import datetime

import pytest

from agora_core import calls_rules, calls_transport, central_alerts_agentring as phone, central_alerts_telegram as bot, central_alerts_watch as watch, modules
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, log_text, prepare
from test_central_alerts_telegram import CHAT, Fake, USER

DAY = datetime(2026, 12, 2, 12, 0).astimezone()
NIGHT = datetime(2026, 12, 2, 23, 30).astimezone()
DETAIL = "Caída (código 502) en 203.0.113.7 con /Users/ana/.ssh/id_x https://interno.example/panel"


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


class World:
    """Central, Orca and both channels; `announce` sends the original notices, `close` makes Central stop listing the alert."""

    def __init__(self, database, monkeypatch, *, notify_resolved=True, mode="message"):
        self.db, self.central = database, Central([alert(detail=DETAIL)])
        self.orca = prepare(database, monkeypatch, self.central)
        monkeypatch.setattr(modules, "state", lambda c: {"central": True, "telegram": True, "llamadas": True})
        calls_rules.save_settings(database, {"central_alerts": {"on": True, "mode": mode}})
        watch.save_settings(database, {"telegram": True, "notifyResolved": notify_resolved}, self.orca)
        database.execute("UPDATE telegram_link SET chat_id = ?, user_id = ?, paired_at = '2026-12-02T10:00:00Z' WHERE id = 1", (CHAT, USER))
        database.commit()
        self.telegram, self.phone = Fake(), calls_transport.FakeTransport()
        self.polls()

    def polls(self, times=1):
        for _ in range(times):
            watch.poll(self.db, None, self.orca)

    def announce(self, at=DAY):
        bot.notify(self.db, self.telegram, at)
        phone.notify(self.db, self.phone, at)
        self.telegram.sent.clear(), self.phone.messages.clear()

    def close(self, times=1):
        self.central.alerts = []
        self.polls(times)

    def resolved(self, at=DAY) -> tuple[int, int]:
        return bot.notify_resolved(self.db, self.telegram, at), phone.notify_resolved(self.db, self.phone, at)


def test_it_goes_out_only_after_a_poll_that_comes_after_the_closing(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close()  # the poll that closes it
    assert world.resolved() == (0, 0)
    world.polls()  # a later poll still does not list it
    assert world.resolved() == (1, 1)
    message = world.telegram.sent[0]
    assert message["text"] == "Resuelta en Central: caída de · Web Uno" and message["buttons"] is None and message["chat"] == CHAT
    assert world.phone.messages == ["Resuelta en Central: caída de · Web Uno"] and world.phone.calls == []
    for leaked in ("203.0.113.7", "/Users", "interno.example", "502", "http"):
        assert leaked not in message["text"]
    assert {"central.alerta.resuelta-telegram", "central.alerta.resuelta-movil"} <= {r["action"] for r in database.execute("SELECT action FROM action_log")}
    assert "Web Uno" not in log_text(database)


def test_it_does_not_go_out_if_the_alert_comes_back_before_the_confirmation(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close()
    world.central.alerts = [alert(detail=DETAIL)]
    world.polls()  # it is listed again: a new alert replaces the row
    world.central.alerts = []
    assert world.resolved() == (0, 0)
    world.polls(2)
    assert world.resolved() == (0, 0), "the new row was never announced, so there is nothing to say it was resolved"


def test_it_does_not_go_out_if_the_alert_never_reached_the_phone(database, monkeypatch):
    world = World(database, monkeypatch)  # no original notice was sent
    world.close(2)
    assert world.resolved() == (0, 0)
    world2_row = database.execute("SELECT telegram_message_id, phone_sent FROM central_alert_watch").fetchone()
    assert world2_row[0] is None and world2_row[1] == 0


def test_only_the_channel_that_announced_it_is_used(database, monkeypatch):
    world = World(database, monkeypatch)
    bot.notify(database, world.telegram, DAY)  # only Telegram announced it
    world.telegram.sent.clear()
    world.close(2)
    assert world.resolved() == (1, 0) and world.phone.messages == []


def test_it_is_off_by_default(database, monkeypatch):
    assert watch.settings(database)["notifyResolved"] is False
    world = World(database, monkeypatch, notify_resolved=False)
    world.announce()
    world.close(2)
    assert world.resolved() == (0, 0) and world.telegram.sent == [] and world.phone.messages == []


def test_it_goes_out_once(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    assert world.resolved() == (1, 1)
    world.polls(3)
    assert world.resolved() == (0, 0) and len(world.telegram.sent) == 1 and len(world.phone.messages) == 1


def test_it_is_never_a_call_even_if_the_notice_was_one(database, monkeypatch):
    world = World(database, monkeypatch, mode="call")
    world.announce()
    calls_before = len(world.phone.calls)
    world.close(2)
    assert world.resolved() == (1, 1)
    assert len(world.phone.calls) == calls_before and world.phone.messages == ["Resuelta en Central: caída de · Web Uno"]


def test_a_private_alert_says_only_that_one_was_resolved(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    monkeypatch.setattr(bot.routing, "_private", lambda *a, **k: True)
    world.close(2)
    world.resolved()
    assert world.telegram.sent[0]["text"] == "Resuelta en Central." and world.phone.messages == ["Resuelta en Central."]


def test_quiet_hours_wait_and_skip_quiet_lets_it_through(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    assert world.resolved(NIGHT) == (0, 0)
    watch.save_settings(database, {"skipQuiet": True}, world.orca)
    assert world.resolved(NIGHT) == (1, 1)


def test_the_daily_cap_leaves_it_out_and_in_the_log(database, monkeypatch):
    world = World(database, monkeypatch)
    calls_rules.save_settings(database, {"cap": 2})
    world.announce()  # the two original notices use the cap
    world.close(2)
    assert world.resolved() == (0, 0) and world.telegram.sent == [] and world.phone.messages == []
    omitted = [r["motive"] for r in database.execute("SELECT motive FROM calls_log WHERE status = 'omitted'")]
    assert omitted == ["tope diario", "tope diario"]
    steps = {r["action"] for r in database.execute("SELECT action FROM action_log")}
    assert {"central.alerta.resuelta-telegram-omitido", "central.alerta.resuelta-movil-omitido"} <= steps
    assert world.resolved() == (0, 0), "an omitted notice is not retried"


def test_a_failed_send_is_retried_and_then_goes_out(database, monkeypatch):
    from test_central_alerts_telegram import Broken

    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    assert bot.notify_resolved(database, Broken(), DAY) == 0
    assert database.execute("SELECT resolved_telegram_at, resolved_telegram_tries FROM central_alert_watch").fetchone()[:] == (None, 1)
    assert bot.notify_resolved(database, Fake(), DAY) == 1
    assert bot.notify_resolved(database, Fake(), DAY) == 0


def test_the_setting_is_saved_and_only_a_real_true_turns_it_on(database, monkeypatch):
    orca = prepare(database, monkeypatch, Central([]))
    assert watch.save_settings(database, {"notifyResolved": True}, orca)["notifyResolved"] is True
    assert watch.settings(database)["notifyResolved"] is True
    database.execute("UPDATE setting SET value = replace(value, '\"notifyResolved\": true', '\"notifyResolved\": \"si\"') WHERE key = ?", (watch.SETTING,))
    assert watch.settings(database)["notifyResolved"] is False
