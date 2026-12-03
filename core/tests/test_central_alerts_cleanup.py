"""The update that removes the alerts left as «solo aviso» from before the destinations by steps; nothing sent or in progress is touched."""

import sqlite3

from agora_core import db

ROW = "INSERT INTO central_alert_watch (key, kind, name, first_seen_at, last_seen_at, state, closed_at, screen_only) VALUES (?, 'web', 'n', 't', 't', ?, ?, ?)"


def test_old_notices_are_removed_and_the_rest_kept(monkeypatch):
    connection = sqlite3.connect(":memory:")
    every = db.available_migrations()
    monkeypatch.setattr(db, "available_migrations", lambda: [m for m in every if m[0] < 52])
    db.migrate(connection)
    rows = [("old", "notice", None, 0), ("assigned", "notice", None, 1), ("gone", "closed", "t", 0), ("ready", "ready", None, 0), ("sent", "sent", None, 0), ("unsure", "unsure", None, 0)]
    connection.executemany(ROW, rows)
    connection.commit()
    monkeypatch.setattr(db, "available_migrations", lambda: every)
    assert 52 in db.migrate(connection)
    left = {r[0] for r in connection.execute("SELECT key FROM central_alert_watch")}
    assert left == {"assigned", "gone", "ready", "sent", "unsure"}


def test_a_removed_notice_that_reached_the_phone_is_not_notified_again(monkeypatch):
    from agora_core import central_alerts_watch as watch
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    every = db.available_migrations()
    monkeypatch.setattr(db, "available_migrations", lambda: [m for m in every if m[0] < 52])
    db.migrate(connection)
    connection.executemany(ROW, [("told", "notice", None, 0), ("quiet", "notice", None, 0)])
    connection.execute("UPDATE central_alert_watch SET phone_notified_at = 't' WHERE key = 'told'")
    connection.commit()
    monkeypatch.setattr(db, "available_migrations", lambda: every)
    db.migrate(connection)
    assert [tuple(r) for r in connection.execute("SELECT key, phone, telegram FROM central_alert_quiet")] == [("told", 1, 0)]
    monkeypatch.setattr(watch.routing, "route", lambda *a: {"mode": "notice", "reason": "sin destino"})
    for key in ("told", "quiet"):
        assert watch._freeze(connection, None, {"kind": "web", "key": key, "title": "Web"}, {}, None)
    got = {r["key"]: (r["phone_notified_at"] is not None, r["telegram_notified_at"] is not None) for r in connection.execute("SELECT * FROM central_alert_watch")}
    assert got == {"told": (True, False), "quiet": (False, False)}
    assert connection.execute("SELECT COUNT(*) FROM central_alert_quiet").fetchone()[0] == 0
