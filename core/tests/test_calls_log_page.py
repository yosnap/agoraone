"""Registro de Llamadas paginado de 10 en 10: orden, páginas, fuera de rango y módulo apagado."""

from fastapi.testclient import TestClient

from agora_core import calls_log
from agora_core.db import DB_NAME, connect, migrate


def fill(tmp_path, count: int) -> None:
    connection = connect(tmp_path / DB_NAME)
    for number in range(count):
        calls_log.record(connection, "meetings", "message", "sent", f"n{number}")
    connection.close()


def test_pagina_de_25_filas_en_tres_paginas(tmp_path):
    from test_assistant import MemorySecrets
    from test_central_api import HEADERS, app_with

    settings, app = app_with(tmp_path, MemorySecrets())
    with TestClient(app, base_url=f"http://{settings.authority}") as client:
        assert client.get("/calls/log", headers=HEADERS).status_code == 404, "con el módulo apagado"
        client.put("/modules", json={"modules": {"llamadas": True}}, headers=HEADERS)
        fill(settings.data_dir, 25)
        sizes = []
        for number in (1, 2, 3):
            body = client.get(f"/calls/log?page={number}", headers=HEADERS).json()
            sizes.append(len(body["rows"]))
            assert body["page"] == number and body["pages"] == 3 and body["total"] == 25
            assert set(body["rows"][0]) == {"at", "rule", "kind", "status", "motive"}
        assert sizes == [10, 10, 5]
        first = client.get("/calls/log", headers=HEADERS).json()["rows"]
        assert [r["motive"] for r in first] == [f"n{n}" for n in range(24, 14, -1)], "más reciente primero"
        last = client.get("/calls/log?page=3", headers=HEADERS).json()["rows"]
        assert last[-1]["motive"] == "n0"
        beyond = client.get("/calls/log?page=99", headers=HEADERS).json()
        assert beyond["page"] == 3 and beyond["pages"] == 3 and len(beyond["rows"]) == 5
        assert client.get("/calls/log?page=0", headers=HEADERS).status_code == 422
        assert client.get("/calls/log?page=x", headers=HEADERS).status_code == 422
        settings_log = client.get("/calls/settings", headers=HEADERS).json()
        assert len(settings_log["log"]) == 10 and settings_log["logPages"] == 3 and settings_log["logTotal"] == 25


def test_registro_vacio_tiene_una_pagina(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    assert calls_log.page(connection, 1) == {"rows": [], "page": 1, "pages": 1, "total": 0}
    connection.close()
