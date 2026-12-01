import json

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from agora_core.app import SECRET_HEADER, create_app
from agora_core.keystore import MemoryStore
from agora_core.settings import load_settings

SECRET = "a" * 64
H = {SECRET_HEADER: SECRET}


class Body(BaseModel):
    title: str
    count: int


@pytest.fixture
def client(tmp_path):
    settings = load_settings({"AGORA_CORE_SECRET": SECRET, "AGORA_CORE_DATA": str(tmp_path / "data")})
    app = create_app(settings, MemoryStore(), scheduler=False)

    @app.post("/validate-for-test")
    async def validate(body: Body):
        return {"ok": True}

    with TestClient(app, base_url=f"http://{settings.authority}") as made:
        yield made


def logged(made) -> str:
    return json.dumps(made.get("/logs", headers=H).json()["entries"])


def test_una_ruta_que_no_existe_responde_con_error_legible_y_sin_la_ruta_real(client):
    response = client.get("/no-existe/Cliente Secreto SL", headers=H)
    assert response.status_code == 404
    assert "no tiene esa ruta" in response.json()["error"] and "detail" not in response.json()
    assert "Secreto" not in logged(client)


def test_un_metodo_no_aceptado_responde_con_error_legible(client):
    response = client.delete("/health", headers=H)
    assert response.status_code == 405 and "método" in response.json()["error"]


def test_datos_no_validos_dicen_el_campo_y_nunca_el_valor(client):
    response = client.post("/validate-for-test", headers=H, json={"title": "Texto privado", "count": "no es un número"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert "body.count" in error and "privado" not in error and "número" not in error
    assert "privado" not in logged(client) and "body.count" in logged(client)


def test_sin_secreto_sigue_el_401_del_nucleo(client):
    response = client.get("/no-existe")
    assert response.status_code == 401 and response.json()["error"]
