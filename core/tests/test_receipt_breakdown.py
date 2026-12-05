"""A receipt keeps its whole breakdown (number, base, VAT rate and amount, withholding): what Claude reads
reaches the form, and what the user reviews is what the quarterly register uses, without reading the file again."""

import json

import pytest
from fastapi.testclient import TestClient

from agora_core import fiscal, fiscal_excel, receipts, routes_fiscal
from agora_core.app import SECRET_HEADER, create_app
from agora_core.db import DB_NAME, connect
from agora_core.keystore import MemoryStore
from agora_core.settings import load_settings
from tests.test_fiscal_excel import MemorySecrets

SECRET, OWNER = "a" * 64, "b" * 64
PNG = bytes.fromhex("89504e470d0a1a0a") + bytes(64)
H = {SECRET_HEADER: SECRET, "x-agora-owner": OWNER}
REPLY = json.dumps({"docs": [{"n": 1, "emisor": "Bar Pepe", "nif_emisor": "B12345678", "numero": "T-0042", "fecha": "2026-08-12",
                              "base": 20.0, "iva_tipo": 10, "iva_importe": 2.0, "irpf_tipo": 0, "irpf_importe": 0, "total": 22.0, "moneda": "EUR"}]})


@pytest.fixture
def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Trabajo" / "Actividad").mkdir(parents=True)
    monkeypatch.setattr("pathlib.Path.home", lambda: home)
    settings = load_settings({"AGORA_CORE_SECRET": SECRET, "AGORA_CORE_DATA": str(tmp_path / "data")})
    with TestClient(create_app(settings, MemoryStore(), scheduler=False, embedder=None, secrets=MemorySecrets()), base_url=f"http://{settings.authority}") as client:
        client.settings, client.work = settings, home / "Trabajo" / "Actividad"
        yield client


def _receipt(client) -> int:
    c = connect(client.settings.data_dir / DB_NAME)
    try:
        return receipts.save_receipt(c, client.settings.data_dir / "receipts", PNG, "ticket.png")
    finally:
        c.close()


def test_la_lectura_devuelve_el_desglose_completo(client, monkeypatch):
    class Engine:
        name = "claude-code"
    monkeypatch.setattr(routes_fiscal, "usable", lambda engines: [Engine()])

    async def fake(engine, system, text, jpeg):
        return REPLY
    monkeypatch.setattr(routes_fiscal, "ask_with_image", fake)
    monkeypatch.setattr(routes_fiscal.fiscal_scan, "_as_jpeg", lambda path: b"jpeg")
    found = client.post(f"/fiscal/receipts/{_receipt(client)}/read", headers=H).json()
    assert found == {"supplier": "Bar Pepe", "taxId": "B12345678", "issuedOn": "2026-08-12", "number": "T-0042", "base": "20,00", "vatRate": "10",
                     "vat": "2,00", "withholdingRate": "0", "withholding": "0,00", "total": "22,00", "currency": "EUR",
                     "vatLines": [], "warning": None}


def test_archivar_con_iva_y_el_libro_usa_lo_revisado(client):
    folder = client.post("/fiscal/folders", json={"name": "Actividad", "kind": "autonomo", "path": str(client.work)}, headers=H).json()["folders"][0]
    receipt = _receipt(client)
    fields = {"supplier": "Bar Pepe", "taxId": "b12345678", "issuedOn": "2026-08-12", "total": "22,00", "number": "T-0042",
              "base": "20,00", "vatRate": "10", "vat": "", "withholdingRate": "", "withholding": "", "currency": "EUR"}
    filed = client.post(f"/fiscal/receipts/{receipt}/file", json={"folderId": folder["id"], "fields": fields}, headers=H)
    assert filed.status_code == 201
    c = connect(client.settings.data_dir / DB_NAME)
    row = c.execute("SELECT number, base, vat, vat_rate, withholding, withholding_rate FROM invoice").fetchone()
    assert tuple(row) == ("T-0042", "20.00", "2.00", 0.1, None, None)  # the amount follows from base and rate
    c.close()
    quarter = client.get(f"/fiscal/folders/{folder['id']}/quarter", params={"year": 2026, "quarter": 3}, headers=H).json()
    mine = [e for e in quarter["expenses"] if e["supplier"] == "Bar Pepe"]
    assert len(mine) == 1 and mine[0]["number"] == "T-0042" and mine[0]["base"] == "20.00" and mine[0]["vat"] == "2.00" and mine[0]["vatRate"] == 0.1
    assert quarter["reading"] == 0 and not quarter["issues"]  # the filed file is not read again


def test_importes_y_porcentajes_mal_escritos_se_rechazan(client):
    folder = client.post("/fiscal/folders", json={"name": "Actividad", "kind": "autonomo", "path": str(client.work)}, headers=H).json()["folders"][0]
    base = {"supplier": "X", "issuedOn": "2026-08-12", "total": "22,00"}
    for extra in ({"vatRate": "250"}, {"base": "abc"}, {"withholding": "xx"}):
        refused = client.post(f"/fiscal/receipts/{_receipt(client)}/file", json={"folderId": folder["id"], "fields": {**base, **extra}}, headers=H)
        assert refused.status_code == 422, extra
    assert fiscal.read_for_form({"total": 7.1, "vatRate": 0.105})["vatRate"] == "10,5"


MIXED = json.dumps({"docs": [{"n": 1, "emisor": "Bar Pepe", "numero": "T-7", "fecha": "2026-08-12", "base": 30.0, "iva_tipo": None, "iva_importe": 4.0,
                              "total": 34.1, "moneda": "EUR", "iva_desglose": [{"tipo": 10, "base": 20.0, "cuota": 2.0}, {"tipo": 21, "base": 10.0, "cuota": 2.1}]}]})


def _read(client, monkeypatch, reply):
    class Engine:
        name = "claude-code"
    monkeypatch.setattr(routes_fiscal, "usable", lambda engines: [Engine()])

    async def fake(engine, system, text, jpeg):
        return reply
    monkeypatch.setattr(routes_fiscal, "ask_with_image", fake)
    monkeypatch.setattr(routes_fiscal.fiscal_scan, "_as_jpeg", lambda path: b"jpeg")
    return client.post(f"/fiscal/receipts/{_receipt(client)}/read", headers=H).json()


def test_un_ticket_mixto_se_lee_con_una_linea_por_tipo(client, monkeypatch):
    found = _read(client, monkeypatch, MIXED)
    assert found["base"] == "30,00" and found["vat"] == "4,10" and found["vatRate"] == "" and found["total"] == "34,10"
    assert found["vatLines"] == [{"rate": "10", "base": "20,00", "vat": "2,00"}, {"rate": "21", "base": "10,00", "vat": "2,10"}]


def test_si_las_lineas_no_cuadran_con_el_total_se_avisa_y_no_se_usan(client, monkeypatch):
    bad = json.loads(MIXED)
    bad["docs"][0]["total"] = 50.0
    found = _read(client, monkeypatch, json.dumps(bad))
    assert found["vatLines"] == [] and found["warning"]


def test_el_libro_y_el_excel_separan_los_tipos_de_iva_del_mismo_ticket(client):
    from io import BytesIO

    from openpyxl import load_workbook
    folder = client.post("/fiscal/folders", json={"name": "Actividad", "kind": "autonomo", "path": str(client.work)}, headers=H).json()["folders"][0]
    fields = {"supplier": "Bar Pepe", "issuedOn": "2026-08-12", "total": "34,10", "number": "T-7", "currency": "EUR",
              "vatLines": [{"rate": "10", "base": "20,00", "vat": ""}, {"rate": "21", "base": "10,00", "vat": "2,10"}]}
    assert client.post(f"/fiscal/receipts/{_receipt(client)}/file", json={"folderId": folder["id"], "fields": fields}, headers=H).status_code == 201
    quarter = client.get(f"/fiscal/folders/{folder['id']}/quarter", params={"year": 2026, "quarter": 3}, headers=H).json()
    mine = [e for e in quarter["expenses"] if e["supplier"] == "Bar Pepe"][0]
    assert mine["base"] == "30.00" and mine["vat"] == "4.10" and len(mine["vatLines"]) == 2
    book = load_workbook(BytesIO(fiscal_excel.build(2026, 3, "Titular", [], quarter["expenses"], [])))
    rows = [r for r in book["Gastos"].iter_rows(min_row=5, values_only=True) if r[3] == "Bar Pepe"]
    assert [(r[6], r[7], r[8], r[9]) for r in rows] == [(20.0, 0.1, 2.0, 34.1), (10.0, 0.21, 2.1, None)]
