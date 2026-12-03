"""The bot token travels in the Telegram URL; no log record (httpx, httpcore or ours) may carry it."""

import logging

import httpx

from agora_core import app_log, telegram_transport

TOKEN = "123456789:" + "Ab3_-" * 7


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.text = []

    def emit(self, record):
        self.text.append(record.getMessage() + " " + str(record.args))


def run_call(monkeypatch=None):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"ok": True, "result": {"username": "mi_bot"}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert telegram_transport.TelegramTransport(TOKEN, client).get_me() == {"username": "mi_bot", "name": None}
    return seen


def test_token_never_reaches_a_log_record():
    root, capture = logging.getLogger(), Capture()
    saved = {n: logging.getLogger(n).level for n in ("", "httpx", "httpcore")}
    root.addHandler(capture)
    root.setLevel(logging.DEBUG)
    try:
        app_log.quiet_http_loggers()  # what the core's startup does; importing the transport already did it too
        seen = run_call()
    finally:
        root.removeHandler(capture)
        for name, level in saved.items():
            logging.getLogger(name).setLevel(level)
    assert TOKEN in seen[0]  # the request did carry it
    assert not any(TOKEN in line for line in capture.text)
