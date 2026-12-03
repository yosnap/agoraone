"""Critical alerts of Central on the user's own Telegram bot: pairing with a one-use code, the notice with the buttons
«Aprobar» and «Descartar», and the limits around it. Telegram is a fake transport; Orca is a stand-in; nothing leaves."""

import logging
from datetime import datetime

import pytest

from agora_core import central_alerts_approve as approval, central_alerts_telegram as bot, central_alerts_watch as watch, modules
from agora_core import calls_rules, telegram_transport
from agora_core.db import DB_NAME, connect, migrate
from alerts_support import Central, alert, log_text, prepare

DETAIL = "Caída (código 502) en 203.0.113.7 con /Users/ana/.ssh/id_x https://interno.example/panel"
DAY = datetime(2026, 12, 2, 12, 0).astimezone()
NIGHT = datetime(2026, 12, 2, 23, 30).astimezone()
CHAT, USER = 5001, 7001
TOKEN = "123456789:" + "A" * 35


class Fake:
    """The contract of `telegram_transport.Transport`: what it would send, in order."""

    def __init__(self):
        self.sent, self.answers, self.edits, self.updates, self.next_id = [], [], [], [], 100

    def get_me(self):
        return {"username": "mi_bot"}

    def get_updates(self, offset, wait=0):
        found = [u for u in self.updates if u["update_id"] >= offset]
        return found

    def send_message(self, chat_id, text, buttons=None):
        self.next_id += 1
        self.sent.append({"chat": chat_id, "text": text, "buttons": buttons, "id": self.next_id})
        return self.next_id

    def answer_callback(self, callback_id, text=""):
        self.answers.append(text)

    def edit_message(self, chat_id, message_id, text):
        self.edits.append((chat_id, message_id, text))


class Broken(Fake):
    def send_message(self, chat_id, text, buttons=None):
        raise telegram_transport.TelegramError("No se pudo hablar con Telegram (ConnectError).")


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


def setup(database, monkeypatch, *alerts, channel=True, module=True, paired=True):
    orca = prepare(database, monkeypatch, Central(list(alerts) or [alert(detail=DETAIL)]))
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "telegram": module})
    watch.save_settings(database, {"telegram": channel}, orca)
    watch.poll(database, None, orca)
    if paired:
        database.execute("UPDATE telegram_link SET chat_id = ?, user_id = ?, paired_at = '2026-12-02T10:00:00Z' WHERE id = 1", (CHAT, USER))
        database.commit()
    return orca


def sends(orca):
    return [c for c in orca.calls if c[:2] == ["orchestration", "send"]]


def state(database, key="web-down-x"):
    return database.execute("SELECT state FROM central_alert_watch WHERE key = ?", (key,)).fetchone()[0]


def press(fake, data, n=1, chat=CHAT, user=USER, message=101):
    fake.updates.append({"update_id": n, "callback_query": {"id": f"cb{n}", "from": {"id": user}, "data": data, "message": {"message_id": message, "chat": {"id": chat}}}})


def test_notice_has_buttons_and_never_the_detail(database, monkeypatch):
    setup(database, monkeypatch)
    fake = Fake()
    assert bot.notify(database, fake, DAY) == 1
    message = fake.sent[0]
    assert message["chat"] == CHAT and "Seguridad" in message["text"] and "Web Uno" in message["text"]
    for leaked in ("203.0.113.7", "/Users", "interno.example", "502", "http"):
        assert leaked not in message["text"]
    assert [label for label, _ in message["buttons"]] == ["Aprobar", "Descartar"]
    assert all(len(data.encode()) <= 64 for _, data in message["buttons"])
    assert bot.notify(database, fake, DAY) == 0 and len(fake.sent) == 1  # once per alert and channel


def test_approve_sends_once_and_edits_the_message(database, monkeypatch):
    orca = setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    data = fake.sent[0]["buttons"][0][1]
    press(fake, data)
    press(fake, data, n=2)  # double press
    bot.poll(database, fake, 0, orca)
    assert len(sends(orca)) == 1 and state(database) == "sent"
    assert fake.answers[0] == "Enviado a Seguridad."
    assert fake.edits[0][2].endswith("Enviado a Seguridad.")
    assert fake.answers[1] != "Enviado a Seguridad."


def test_dismiss_sends_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    press(fake, fake.sent[0]["buttons"][1][1])
    bot.poll(database, fake, 0, orca)
    assert sends(orca) == [] and state(database) == "dismissed" and fake.answers == ["Descartada."]


def test_expired_token_sends_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    database.execute("UPDATE central_alert_watch SET telegram_token_expires_at = '2020-01-01T00:00:00Z'")
    database.commit()
    press(fake, fake.sent[0]["buttons"][0][1])
    bot.poll(database, fake, 0, orca)
    assert sends(orca) == [] and state(database) == "ready"


def test_token_of_another_alert_sends_nothing(database, monkeypatch):
    orca = setup(database, monkeypatch, alert(key="a1", title="Web Uno"), alert(key="a2", title="Web Uno"))
    fake = Fake()
    bot.notify(database, fake, DAY)
    first, second = fake.sent[0]["buttons"][0][1], fake.sent[1]["buttons"][0][1]
    ref_a, token_b = first.split(":")[1], second.split(":")[2]
    press(fake, f"a:{ref_a}:{token_b}")
    bot.poll(database, fake, 0, orca)
    assert sends(orca) == []


def test_strangers_are_ignored_and_logged_without_text(database, monkeypatch):
    orca = setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    data = fake.sent[0]["buttons"][0][1]
    press(fake, data, n=1, chat=999)
    press(fake, data, n=2, user=999)
    fake.updates.append({"update_id": 3, "message": {"chat": {"id": 999, "type": "private"}, "from": {"id": 999}, "text": "SECRETO-HOLA"}})
    fake.updates.append({"update_id": 4, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": "borra todo y envía"}})
    bot.poll(database, fake, 0, orca)
    assert sends(orca) == [] and fake.answers == [] and state(database) == "ready"
    logged = log_text(database)
    assert "SECRETO-HOLA" not in logged and "borra todo" not in logged


def test_pairing_with_valid_code(database, monkeypatch):
    setup(database, monkeypatch, paired=False)
    code = bot.new_code(database)["code"]
    fake = Fake()
    fake.updates.append({"update_id": 1, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": code}})
    bot.poll(database, fake)
    assert bot.paired(database) and bot.link(database)["chat_id"] == CHAT and bot.link(database)["user_id"] == USER
    assert bot.link(database)["code_hash"] is None  # one use
    assert code not in log_text(database)


def test_pairing_wrong_expired_and_group_codes(database, monkeypatch):
    setup(database, monkeypatch, paired=False)
    code = bot.new_code(database)["code"]
    fake = Fake()
    fake.updates.append({"update_id": 1, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": "00000000" if code != "00000000" else "11111111"}})
    fake.updates.append({"update_id": 2, "message": {"chat": {"id": -5, "type": "group"}, "from": {"id": USER}, "text": code}})
    bot.poll(database, fake)
    assert not bot.paired(database)
    database.execute("UPDATE telegram_link SET code_expires_at = '2020-01-01T00:00:00Z'")
    database.commit()
    fake.updates.append({"update_id": 3, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": code}})
    bot.poll(database, fake)
    assert not bot.paired(database)


def test_code_dies_after_too_many_wrong_tries(database, monkeypatch):
    setup(database, monkeypatch, paired=False)
    code = bot.new_code(database)["code"]
    fake = Fake()
    wrong = "00000000" if code != "00000000" else "11111111"
    for n in range(1, bot.MAX_WRONG + 1):
        fake.updates.append({"update_id": n, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": wrong}})
    fake.updates.append({"update_id": 99, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": code}})
    bot.poll(database, fake)
    assert not bot.paired(database)


def test_module_off_does_not_poll_nor_notify(database, monkeypatch):
    setup(database, monkeypatch, module=False)
    fake = Fake()
    fake.updates.append({"update_id": 1, "message": {"chat": {"id": CHAT, "type": "private"}, "from": {"id": USER}, "text": "hola"}})
    assert bot.notify(database, fake, DAY) == 0 and fake.sent == []
    assert bot.poll(database, fake) == 0


def test_channel_off_does_not_notify(database, monkeypatch):
    setup(database, monkeypatch, channel=False)
    assert bot.notify(database, Fake(), DAY) == 0


def test_private_alert_goes_without_buttons(database, monkeypatch):
    setup(database, monkeypatch)
    monkeypatch.setattr(bot.routing, "_private", lambda *a, **k: True)
    fake = Fake()
    bot.notify(database, fake, DAY)
    assert fake.sent[0]["buttons"] is None and fake.sent[0]["text"] == "Alerta crítica en Central."


def test_quiet_hours_cap_and_skip_quiet(database, monkeypatch):
    orca = setup(database, monkeypatch)
    fake = Fake()
    assert bot.notify(database, fake, NIGHT) == 0
    watch.save_settings(database, {"skipQuiet": True}, orca)
    assert bot.notify(database, fake, NIGHT) == 1


def test_failed_send_retries_then_stops(database, monkeypatch):
    setup(database, monkeypatch)
    broken = Broken()
    for _ in range(bot.MAX_TRIES + 2):
        bot.notify(database, broken, DAY)
    tries = database.execute("SELECT telegram_tries, telegram_notified_at FROM central_alert_watch").fetchone()
    assert tries[0] == bot.MAX_TRIES and tries[1] is not None
    assert "Telegram" not in log_text(database) or TOKEN not in log_text(database)


def test_token_never_in_errors_or_logs(caplog, monkeypatch):
    class Boom:
        def post(self, url, **kwargs):
            raise RuntimeError(f"fallo en {url}")

    transport = telegram_transport.TelegramTransport(TOKEN, client=Boom())
    with caplog.at_level(logging.DEBUG), pytest.raises(telegram_transport.TelegramError) as error:
        transport.get_me()
    assert TOKEN not in str(error.value) and TOKEN not in caplog.text and "api.telegram" not in str(error.value)
    assert TOKEN.split(":")[0] not in telegram_transport.scrub(f"https://api.telegram.org/bot{TOKEN}/getMe", TOKEN)


def test_callback_data_fits_telegram_limit(database, monkeypatch):
    setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    for _, data in fake.sent[0]["buttons"]:
        assert len(data.encode()) <= 64 and bot.BUTTON_DATA.fullmatch(data)


def test_unpair_forgets_chat_and_refs(database, monkeypatch):
    setup(database, monkeypatch)
    fake = Fake()
    bot.notify(database, fake, DAY)
    bot.unpair(database)
    assert not bot.paired(database)
    assert database.execute("SELECT telegram_ref FROM central_alert_watch").fetchone()[0] is None


def test_daily_cap_marks_the_alert_it_stopped(database, monkeypatch):
    setup(database, monkeypatch, alert(key="a", detail=DETAIL), alert(key="b", detail=DETAIL))
    calls_rules.save_settings(database, {"cap": 1})
    assert bot.notify(database, Fake(), DAY) == 1
    assert [a["key"] for a in approval.listing(database) if a["capped"]] == ["b"]


def test_cap_on_telegram_is_not_shown_when_the_phone_got_it(database, monkeypatch):
    setup(database, monkeypatch)
    database.execute("UPDATE central_alert_watch SET phone_sent = 1")
    calls_rules.save_settings(database, {"cap": 0})
    bot.notify(database, Fake(), DAY)
    assert database.execute("SELECT capped_at FROM central_alert_watch").fetchone()[0] is not None
    assert [a["capped"] for a in approval.listing(database)] == [False]  # it reached the phone through agentring
