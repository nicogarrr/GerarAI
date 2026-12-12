"""Cableado post-import del commit CSV/extracto (A22 cableado).

Importar debe nutrir lo mismo que el alta manual y el import IBKR: semilla
de fundamentales, backfill de precios, tesis seguida y enlace con el
diario, además de la señal DCA que ya existía. La respuesta conserva su
contrato de 5 claves (las internas se retiran en la ruta) y reimportar
(imported_count=0) no encola nada.
"""
from __future__ import annotations

from app.api.routes import portfolio as portfolio_module
from app.services.transaction_import_service import TransactionImportService
from tests.auth_helpers import signed_request
from tests.test_portfolio_import_ibkr_xml_route import SECRET, _client

BODY = {
    "transactions": [
        {
            "row_number": 1,
            "date": "2026-10-01",
            "ticker": "AAPL",
            "action": "buy",
            "quantity": 1,
            "price": 10,
            "currency": "USD",
        }
    ]
}


def _spies(monkeypatch):
    calls = {"seed": [], "journal": [], "backfill": [], "thesis": [], "dca": []}
    monkeypatch.setattr(
        "app.services.fundamentals_seed_service.enqueue_fundamentals_seed",
        lambda db, ticker: calls["seed"].append(ticker) or True,
    )
    monkeypatch.setattr(
        "app.services.journal_trade_link.auto_link_journal_trades_best_effort",
        lambda db, ids: calls["journal"].append(set(ids)),
    )
    monkeypatch.setattr(
        "app.services.market_close_sync.enqueue_price_backfills",
        lambda db, ids, tenant_id=None, user_id=None: calls["backfill"].append(list(ids)) or 1,
    )
    monkeypatch.setattr(
        portfolio_module,
        "enqueue_tracked_analysis",
        lambda db, ticker: calls["thesis"].append(ticker),
    )
    monkeypatch.setattr(
        "app.services.dca_on_add.enqueue_dca_for_new_tracked",
        lambda db: calls["dca"].append(True) or 1,
    )
    return calls


def test_import_commit_encola_cableado_post_import(monkeypatch):
    client, tenant, user, _tenant_id = _client(monkeypatch)
    calls = _spies(monkeypatch)

    def fake_commit(self, db, txs, source_filename=None):
        from app.models import Company

        company = Company(
            ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
            company_type="stock", valuation_model="dcf",
        )
        db.add(company)
        db.commit()
        return {
            "success": True,
            "message": "ok",
            "imported_count": 1,
            "duplicates_skipped": 0,
            "import_batch": "b1",
            "inserted_buy_company_ids": [company.id],
            "inserted_trade_company_ids": [company.id],
            "inserted_tickers": ["AAPL"],
        }

    monkeypatch.setattr(TransactionImportService, "commit_import", fake_commit)
    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/import/commit", json_body=BODY
    )
    assert res.status_code == 200, res.text
    assert set(res.json()) == {
        "success", "message", "imported_count", "duplicates_skipped", "import_batch",
    }
    assert calls["seed"] == ["AAPL"]
    assert len(calls["journal"]) == 1 and len(calls["journal"][0]) == 1
    assert len(calls["backfill"]) == 1 and len(calls["backfill"][0]) == 1
    assert calls["thesis"] == ["AAPL"]
    assert calls["dca"] == [True]


def test_reimportar_sin_insertos_no_encola_nada(monkeypatch):
    client, tenant, user, _tenant_id = _client(monkeypatch)
    calls = _spies(monkeypatch)
    monkeypatch.setattr(
        TransactionImportService,
        "commit_import",
        lambda self, db, txs, source_filename=None: {
            "success": True,
            "message": "ok",
            "imported_count": 0,
            "duplicates_skipped": 1,
            "import_batch": "b1",
            "inserted_buy_company_ids": [],
            "inserted_trade_company_ids": [],
            "inserted_tickers": [],
        },
    )
    res = signed_request(
        client, SECRET, tenant, user, "POST", "/api/portfolio/import/commit", json_body=BODY
    )
    assert res.status_code == 200, res.text
    assert calls == {"seed": [], "journal": [], "backfill": [], "thesis": [], "dca": []}
