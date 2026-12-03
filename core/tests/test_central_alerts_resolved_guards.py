"""The notice of «resuelta» does not flood, does not lie, does not take room from a new critical alert and survives transient failures."""

import sqlite3
from datetime import UTC, datetime, timedelta

from agora_core import calls_log, calls_rules, calls_transport, central_alerts_agentring as phone, central_alerts_telegram as bot, central_alerts_watch as watch, db
from alerts_support import alert
from test_central_alerts_resolved import DAY, World, database  # noqa: F401 - the fixture is shared
from test_central_alerts_telegram import Broken, Fake


def _ago(hours: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(database, key="web-down-x"):
    return database.execute("SELECT * FROM central_alert_watch WHERE key = ?", (key,)).fetchone()


def test_the_migration_marks_what_was_already_closed(tmp_path, monkeypatch):
    connection = db.connect(tmp_path / db.DB_NAME)
    every = db.available_migrations()
    monkeypatch.setattr(db, "available_migrations", lambda: [m for m in every if m[0] < 51])
    db.migrate(connection)
    for key, closed in (("old", _ago(1)), ("open", None)):
        connection.execute("INSERT INTO central_alert_watch (key, kind, name, first_seen_at, last_seen_at, state, closed_at, telegram_message_id) VALUES (?, 'web', 'x', ?, ?, 'closed', ?, 7)",
                           (key, _ago(2), _ago(2), closed))
    connection.commit()
    monkeypatch.setattr(db, "available_migrations", lambda: every)
    db.migrate(connection)
    old, still_open = _row(connection, "old"), _row(connection, "open")
    assert old["resolved_telegram_at"] and old["resolved_phone_at"] and old["private"] == 0
    assert still_open["resolved_telegram_at"] is None and still_open["resolved_phone_at"] is None
    connection.close()


def test_switching_it_on_does_not_announce_what_closed_before(database, monkeypatch):
    world = World(database, monkeypatch, notify_resolved=False)
    world.announce()
    world.close(2)
    database.execute("UPDATE central_alert_watch SET closed_at = ?", (_ago(1),))
    database.commit()
    watch.save_settings(database, {"notifyResolved": True}, world.orca)
    assert watch.resolved_since(database) is not None and "notifyResolvedSince" not in watch.settings(database)
    assert world.resolved() == (0, 0)
    since = watch.resolved_since(database)
    watch.save_settings(database, {"notifyResolved": True, "notifyResolvedSince": "2000-01-01T00:00:00Z"}, world.orca)
    assert watch.resolved_since(database) == since, "the moment is never editable from outside"


def test_only_the_last_24_hours_are_announced(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    database.execute("UPDATE central_alert_watch SET closed_at = ?", (_ago(25),))
    database.commit()
    assert world.resolved() == (0, 0)


def test_a_drop_to_warning_is_not_a_resolution(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.central.alerts = [alert(level="warning")]
    world.polls(3)
    row = _row(database)
    assert row["closed_at"] is not None and row["resolved_confirmed_at"] is None
    assert world.resolved() == (0, 0)


def test_a_malformed_answer_closes_and_confirms_nothing(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.central.alerts = None
    world.polls(3)
    assert _row(database)["closed_at"] is None


def test_everything_vanishing_at_once_is_closed_but_not_confirmed(database, monkeypatch):
    world = World(database, monkeypatch)
    world.central.alerts = [alert(key="a"), alert(key="b"), alert(key="c")]
    world.polls()
    world.announce()
    world.central.alerts = [alert(key="b"), alert(key="c")]
    world.polls()  # «a» is closed
    world.central.alerts = []
    world.polls()  # «b» and «c» vanish together: closed, and «a» is not confirmed in this pass
    assert all(_row(database, k)["closed_at"] for k in "abc") and _row(database, "a")["resolved_confirmed_at"] is None
    world.polls()
    assert all(_row(database, k)["resolved_confirmed_at"] for k in "abc")


def test_a_private_alert_is_flagged_when_frozen_and_never_named(database, monkeypatch):
    monkeypatch.setattr(bot.routing, "_private", lambda *a, **k: True)
    world = World(database, monkeypatch)
    world.announce()
    assert _row(database)["private"] == 1
    monkeypatch.setattr(bot.routing, "_private", lambda *a, **k: False)
    database.execute("UPDATE central_alert_watch SET reason = 'otra cosa'")
    database.commit()
    world.close(2)
    world.resolved()
    assert world.telegram.sent[0]["text"] == "Resuelta en Central." and world.phone.messages == ["Resuelta en Central."]


def test_a_sending_or_dismissed_alert_is_not_announced(database, monkeypatch):
    for state in ("sending", "dismissed"):
        world = World(database, monkeypatch)
        world.announce()
        world.close(2)
        database.execute("UPDATE central_alert_watch SET state = ?", (state,))
        database.commit()
        assert world.resolved() == (0, 0)
        database.execute("DELETE FROM central_alert_watch")
        database.commit()


def test_the_notices_respect_the_cap_but_do_not_spend_it(database, monkeypatch):
    world = World(database, monkeypatch)
    calls_rules.save_settings(database, {"cap": 3})
    world.announce()
    spent = calls_log.sent_today(database, DAY)
    world.close(2)
    assert world.resolved() == (1, 1), "two original notices leave room for both"
    assert calls_log.sent_today(database, DAY) == spent, "the notices of «resuelta» are not counted"


def test_a_failing_phone_is_retried_three_times_then_logged_as_failed(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    world.phone.devices = 0
    for _ in range(3):
        assert phone.notify_resolved(database, world.phone, DAY) == 0
    row = _row(database)
    assert row["resolved_phone_at"] is not None and row["resolved_phone_tries"] == 2
    assert "central.alerta.resuelta-movil-fallida" in {r["action"] for r in database.execute("SELECT action FROM action_log")}
    world.phone.devices = 1
    assert phone.notify_resolved(database, world.phone, DAY) == 0 and world.phone.messages == []


def test_a_phone_that_recovers_gets_the_notice(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    world.phone.devices = 0
    assert phone.notify_resolved(database, world.phone, DAY) == 0
    assert _row(database)["resolved_phone_at"] is None
    world.phone.devices = 1
    assert phone.notify_resolved(database, world.phone, DAY) == 1


def test_three_failed_telegram_sends_end_the_retries(database, monkeypatch):
    world = World(database, monkeypatch)
    world.announce()
    world.close(2)
    for _ in range(3):
        assert bot.notify_resolved(database, Broken(), DAY) == 0
    assert _row(database)["resolved_telegram_at"] is not None
    assert "central.alerta.resuelta-telegram-fallida" in {r["action"] for r in database.execute("SELECT action FROM action_log")}
    assert bot.notify_resolved(database, Fake(), DAY) == 0


def test_a_failure_of_the_notice_does_not_stop_the_telegram_cycle(database, monkeypatch, tmp_path, capsys):
    import threading

    own, steps = threading.Event(), []
    monkeypatch.setattr(bot, "_listening", lambda c: True)
    monkeypatch.setattr(bot, "notify", lambda c, t: steps.append("notify"))
    monkeypatch.setattr(bot, "notify_resolved", lambda c, t: (_ for _ in ()).throw(RuntimeError("texto secreto de la alerta")))
    monkeypatch.setattr(bot, "poll", lambda *a, **k: steps.append("poll") or own.set() or 0)
    bot.run(own, lambda: sqlite3.connect(":memory:"), lambda: object())
    assert steps == ["notify", "poll"]
    assert "texto secreto" not in capsys.readouterr().err


def test_a_failure_of_the_notice_does_not_break_the_calls_cycle(tmp_path, monkeypatch, caplog):
    import threading

    connection = db.connect(tmp_path / db.DB_NAME)
    db.migrate(connection)
    calls_rules.save_settings(connection, {"central_alerts": {"on": True}})
    connection.close()
    own, steps = threading.Event(), []
    monkeypatch.setattr(calls_rules, "tick", lambda c, t: steps.append("tick"))
    monkeypatch.setattr(phone, "notify", lambda c, t: steps.append("notify"))
    monkeypatch.setattr(phone, "notify_resolved", lambda c, t: (_ for _ in ()).throw(RuntimeError("texto secreto de la alerta")))
    calls_rules.run(own, tmp_path, lambda: own.set() or calls_transport.FakeTransport(), seconds=0)
    assert steps == ["tick", "notify"] and "texto secreto" not in caplog.text and "RuntimeError" in caplog.text
