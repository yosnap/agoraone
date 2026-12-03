"""The agent that is launched without a bot: «claude» (default) or «codex»; anything else is refused with a 400."""

import pytest
from fastapi.testclient import TestClient

from agora_core import central_alerts_watch as watch
from agora_core.app import SECRET_HEADER, create_app
from agora_core.db import DB_NAME, connect, migrate
from agora_core.keystore import MemoryStore
from agora_core.settings import load_settings

TOKEN = "a" * 64


@pytest.fixture
def client(tmp_path):
    settings = load_settings({"AGORA_CORE_SECRET": TOKEN, "AGORA_CORE_DATA": str(tmp_path / "data")})
    app = create_app(settings, MemoryStore(), scheduler=False)
    with TestClient(app, base_url=f"http://{settings.authority}", raise_server_exceptions=False) as found:
        yield found


@pytest.mark.parametrize("value", ["gemini", "", "CLAUDE", "claude ", "../x"])
def test_an_unknown_agent_is_a_400(client, value):
    response = client.put("/central/alerts-watch/settings", json={"launchAgent": value}, headers={SECRET_HEADER: TOKEN})
    assert response.status_code == 400


def test_the_agent_is_kept_and_defaults_to_claude(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    assert watch.settings(connection)["launchAgent"] == "claude"
    watch.save_settings(connection, {"launchAgent": "codex"})
    assert watch.settings(connection)["launchAgent"] == "codex"
    watch.save_settings(connection, {"minutes": 10})  # another change keeps it
    assert watch.settings(connection)["launchAgent"] == "codex"
    with pytest.raises(ValueError):
        watch.save_settings(connection, {"launchAgent": "otro"})
    assert watch.settings(connection)["launchAgent"] == "codex"
    connection.close()
