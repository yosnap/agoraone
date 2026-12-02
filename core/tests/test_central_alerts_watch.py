"""The watcher of Central's critical alerts: only critical ones, new by key, closed when Central stops listing them, new
again if they come back, and no question to Central with the rule or the module off."""

import json
import sys

import pytest

from agora_core import central_alerts_watch as watch
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, prepare


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


def states(connection):
    return {r["key"]: (r["state"], r["closed_at"] is not None) for r in connection.execute("SELECT key, state, closed_at FROM central_alert_watch")}


def test_everything_is_off_by_default(database):
    assert watch.settings(database) == {"enabled": False, "minutes": 5, "bots": {}, "serverBot": None, "skipQuiet": False, "telegram": False, "notifyResolved": False, "launchAgent": "claude"}


def test_only_critical_alerts_are_kept_and_freeze_an_errand(database, monkeypatch):
    central = Central([alert(), alert(key="otra", level="warning")])
    orca = prepare(database, monkeypatch, central)
    assert watch.poll(database, None, orca) == 1
    assert states(database) == {"web-down-x": ("ready", False)}
    assert watch.poll(database, None, orca) == 0, "la misma clave no es nueva"


def test_an_alert_that_disappears_is_closed_and_one_that_returns_is_new(database, monkeypatch):
    central = Central([alert()])
    orca = prepare(database, monkeypatch, central)
    watch.poll(database, None, orca)
    central.alerts = []
    watch.poll(database, None, orca)
    assert states(database) == {"web-down-x": ("closed", True)}
    central.alerts = [alert()]
    assert watch.poll(database, None, orca) == 1
    assert states(database) == {"web-down-x": ("ready", False)}


def test_with_the_rule_off_central_is_not_asked(database, monkeypatch):
    central = Central([alert()])
    orca = prepare(database, monkeypatch, central, enabled=False)
    assert watch.poll(database, None, orca) == 0 and central.calls == []


def test_with_the_module_off_or_not_connected_central_is_not_asked(database, monkeypatch):
    central = Central([alert()])
    orca = prepare(database, monkeypatch, central, central_on=False)
    assert watch.poll(database, None, orca) == 0 and central.calls == []


def test_an_alert_without_a_destination_is_only_a_notice(database, monkeypatch):
    central = Central([alert(href="https://malo.example/x")])
    orca = prepare(database, monkeypatch, central)
    watch.poll(database, None, orca)
    assert states(database) == {"web-down-x": ("notice", False)}


def test_the_interval_has_a_minimum_and_bots_must_exist(database, monkeypatch):
    orca = prepare(database, monkeypatch, Central())
    assert watch.save_settings(database, {"minutes": 1}, orca)["minutes"] == 2
    with pytest.raises(ValueError, match="no existe"):
        watch.save_settings(database, {"bots": {"web": "inventado"}}, orca)
    assert watch.settings(database)["bots"] == {"web": "b1"}


def test_saving_one_bot_keeps_the_others(database, monkeypatch):
    orca = prepare(database, monkeypatch, Central(), bots={"web": "b1", "ssl": "b1"})
    watch.save_settings(database, {"bots": {"deps": "b1"}}, orca)
    assert watch.settings(database)["bots"] == {"web": "b1", "ssl": "b1", "deps": "b1"}
    watch.save_settings(database, {"bots": {"ssl": None}}, orca)
    assert watch.settings(database)["bots"] == {"web": "b1", "deps": "b1"}


def test_a_poisoned_alert_does_not_break_the_cycle(database, monkeypatch, capsys):
    central = Central([alert(key="largo", kind="k" * 80), alert(key="roto"), alert(key="web-ok", title="Web Dos")])
    orca = prepare(database, monkeypatch, central)
    real = watch._freeze

    def freeze(connection, target, found, config, runner):
        if found["key"] == "roto":
            raise RuntimeError("texto secreto de Central")
        return real(connection, target, found, config, runner)

    monkeypatch.setattr(watch, "_freeze", freeze)
    assert watch.poll(database, None, orca) == 1
    assert set(states(database)) == {"web-ok"}
    assert "secreto" not in capsys.readouterr().err
    central.alerts = [alert(key="web-ok", title="Web Dos")]
    watch.poll(database, None, orca)  # the ones that disappear are still closed
    assert states(database) == {"web-ok": ("ready", False)}


def test_an_alert_that_returns_while_sending_does_not_touch_its_row(database, monkeypatch):
    central = Central([alert()])
    orca = prepare(database, monkeypatch, central)
    watch.poll(database, None, orca)
    database.execute("UPDATE central_alert_watch SET state = 'sending', closed_at = '2026-12-02T10:00:00Z'")
    before = tuple(database.execute("SELECT * FROM central_alert_watch").fetchone())
    assert watch.poll(database, None, orca) == 0
    assert tuple(database.execute("SELECT * FROM central_alert_watch").fetchone()) == before


def test_the_worker_rereads_the_rule_each_minute_and_respects_the_interval(database, monkeypatch, tmp_path):
    orca = prepare(database, monkeypatch, Central(), enabled=False)
    watch.save_settings(database, {"minutes": 240}, orca)
    asked, clock, state = [], {"t": 1000.0}, {}
    monkeypatch.setattr(watch, "poll", lambda connection, secrets, runner=None: asked.append(clock["t"]) or 0)
    now_ = lambda: clock["t"]  # noqa: E731
    watch.tick(tmp_path, None, state, now_)
    assert asked == []  # rule off: nothing is asked
    watch.save_settings(database, {"enabled": True}, orca)
    watch.tick(tmp_path, None, state, now_)
    assert asked == [1000.0]  # switched on: the next wake-up asks, it does not wait 240 minutes
    clock["t"] += 60
    watch.tick(tmp_path, None, state, now_)
    assert asked == [1000.0]  # the interval has not elapsed
    clock["t"] += 240 * 60
    watch.tick(tmp_path, None, state, now_)
    assert len(asked) == 2
