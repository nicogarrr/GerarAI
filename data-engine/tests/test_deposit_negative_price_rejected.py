"""Un deposito con importe negativo no entra por ninguna ruta manual.

El flujo externo del TWR da por hecho que deposit tiene importe >= 0 (el import
IBKR ya manda lo negativo a withdrawal). Esta prueba fija las dos puertas
manuales: la API de transacciones y el importador de ficheros.
"""
import pytest

from app.services.transaction_import_service import TransactionImportService
from tests.auth_helpers import signed_request
from tests.test_portfolio_cash_route import SECRET, _client

TX = "/api/portfolio/transactions"


@pytest.mark.parametrize("action", ["deposit", "withdrawal"])
def test_api_does_not_accept_deposit_or_withdrawal_actions(monkeypatch, action):
    client, tenant, user = _client(monkeypatch)
    res = signed_request(client, SECRET, tenant, user, "POST", TX, json_body={
        "ticker": "CASH", "action": action, "quantity": 1, "price": 100,
        "trade_date": "2026-11-30", "currency": "EUR"})
    assert res.status_code == 422, res.text


@pytest.mark.parametrize("action", ["cash_misc", "dividend", "interest", "fee"])
def test_api_rejects_negative_cash_amount(monkeypatch, action):
    client, tenant, user = _client(monkeypatch)
    res = signed_request(client, SECRET, tenant, user, "POST", TX, json_body={
        "ticker": "AAPL", "action": action, "quantity": 1, "price": -100,
        "trade_date": "2026-11-30", "currency": "EUR"})
    assert res.status_code == 422, res.text


@pytest.mark.parametrize("verb", ["DEPOSITO", "RETIRADA"])
def test_file_import_never_turns_cash_movements_into_ledger_rows(verb):
    csv = (
        "Fecha,Activo,Operacion,Cantidad,Precio\n"
        f"2026-01-10,SAN.MC,{verb},1,-250\n"
        f"2026-01-10,SAN.MC,{verb},1,250\n"
    ).encode()
    prev = TransactionImportService().preview_import(csv, "caja.csv")
    assert prev.valid_rows_count == 0 and prev.preview_items == []
    assert prev.errors == []
    assert len(prev.warnings) == 2
    assert all(w.field == "action" and "se omite" in w.message for w in prev.warnings)
