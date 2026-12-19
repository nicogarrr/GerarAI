"""Finanzas personales (0196): contrato, cálculos y aislamiento por tenant.

Datos de captura de prueba, no reales. Cubre: colchón/disponible, Sankey
sin doble conteo de la inversión, pendiente del periodo en curso frente al
gap acumulado, kind aportación/retirada en neto y export, FX honesto sin
paridad inventada, historial único con filtros/paginación/ISIN, privacidad
(export y purga por tenant) y la migración aditiva tras 0195.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session

import main
from app.core import auth as auth_module
from app.core.database import Base, SessionLocal, init_db
from app.core.local_date import local_today
from app.models import Company, Portfolio, Tenant, Transaction
from app.services.investment_plan_service import InvestmentPlanService
from app.services.personal_finance_service import PersonalFinanceService
from app.services.portfolio_history_service import PortfolioHistoryService
from app.services.privacy_service import PrivacyService, _tenant_scoped_tables
from tests.auth_helpers import auth_settings, signed_request

SECRET = "personal-finance-test-secret"


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _tenant_session(engine, external_id: str) -> tuple[Session, Tenant]:
    db = Session(engine)
    tenant = Tenant(external_id=external_id, name=external_id)
    db.add(tenant)
    db.commit()
    db.info["tenant_id"] = tenant.id
    return db, tenant


def _seed_plan_and_finance(db: Session) -> None:
    """Plan 300/mes desde 2026-01-01 y finanzas con números redondos."""
    plan = InvestmentPlanService()
    plan.upsert_plan(
        db,
        monthly_contribution=Decimal("300"),
        monthly_contribution_currency="EUR",
        start_date=date(2026, 1, 1),
        horizon_years=30,
        target_allocations=[],
    )
    # Adelanto acumulado en enero; febrero neto 200; abril neto 50.
    plan.add_contribution(db, date_=date(2026, 1, 5), amount=Decimal("900"))
    plan.add_contribution(db, date_=date(2026, 2, 3), amount=Decimal("300"))
    plan.add_contribution(
        db, date_=date(2026, 2, 10), amount=Decimal("100"), kind="withdrawal"
    )
    plan.add_contribution(db, date_=date(2026, 4, 2), amount=Decimal("100"))
    plan.add_contribution(
        db, date_=date(2026, 4, 3), amount=Decimal("50"), kind="withdrawal"
    )
    pf = PersonalFinanceService()
    pf.upsert_settings(
        db,
        outside_broker_balance=Decimal("2500"),
        currency="EUR",
        balance_date=date(2026, 4, 1),
        essential_monthly=Decimal("1000"),
        cushion_months=3,
    )
    pf.create_entry(
        db, kind="income", category="Nómina", essential=False,
        amount=Decimal("2000"), currency="EUR", date_=date(2026, 2, 1), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Alquiler", essential=True,
        amount=Decimal("800"), currency="EUR", date_=date(2026, 2, 2), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Ocio", essential=False,
        amount=Decimal("200"), currency="EUR", date_=date(2026, 2, 5), note="",
    )


def test_overview_cushion_sankey_and_no_double_counting(engine):
    db, _ = _tenant_session(engine, "pf-a")
    _seed_plan_and_finance(db)
    # Una compra dentro del bróker en febrero no es gasto personal ni
    # cambia el resumen: la inversión ya contó como aportación neta.
    company = Company(
        ticker="ACME", name="Acme", exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="I", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    db.add(Transaction(
        company_id=company.id, trade_date=date(2026, 2, 4), action="buy",
        quantity=Decimal("10"), price=Decimal("30"), fees=Decimal("1"),
        currency="EUR", raw_payload={},
    ))
    db.commit()

    out = PersonalFinanceService().overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 4, 15),
    )
    assert out["settings"] == {
        "outside_broker_balance": 2500.0, "currency": "EUR",
        "balance_date": "2026-04-01", "essential_monthly": 1000.0,
        "cushion_months": 3, "pending_reviewed": False,
    }
    summary = out["summary"]
    assert summary["income"] == 2000.0
    assert summary["expenses"] == 1000.0
    assert summary["essential_expenses"] == 800.0
    assert summary["nonessential_expenses"] == 200.0
    assert summary["savings"] == 1000.0
    assert summary["cushion_target"] == 3000.0  # 1000 x 3 meses
    assert summary["available_to_invest"] is None  # el saldo del 1 no sirve el día 15
    assert summary["contributions"] == 300.0
    assert summary["withdrawals"] == 100.0
    assert summary["net_contributions"] == 200.0
    assert summary["remainder"] == 800.0  # ahorro 1000 - neto 200
    assert summary["currency"] == "EUR"
    # Pendiente del periodo en curso (abril): cuota 300 - neto 50.
    assert summary["plan_pending_current_period"] == 250.0
    assert summary["shortfall"] is None  # no comparar el plan con un saldo antiguo

    assert out["monthly"] == [{
        "month": "2026-02", "income": 2000.0, "expenses": 1000.0,
        "essential_expenses": 800.0, "nonessential_expenses": 200.0,
        "savings": 1000.0, "contributions": 300.0, "withdrawals": 100.0,
        "net": 800.0,
    }]
    links = {(link["source"], link["target"]): link["value"]
             for link in out["sankey"]["links"]}
    # Reparto exacto de los ingresos, sin doble conteo: el retenido (800)
    # se parte en colchón hasta el hueco (3000-2500=500) y resto (300).
    assert links == {
        ("income", "essential"): 800.0,
        ("income", "nonessential"): 200.0,
        ("income", "cushion"): 500.0,
        ("income", "contributions"): 200.0,
        ("income", "remainder"): 300.0,
    }
    assert sum(links.values()) == summary["income"]
    assert [entry["category"] for entry in out["entries"]] == [
        "Nómina", "Alquiler", "Ocio",
    ]
    db.close()


def test_sankey_deficit_balances_without_claiming_its_source(engine):
    # Gastos (1300) por encima de ingresos (1000): hay un déficit de 300,
    # pero los movimientos no dicen cómo se financió. El diagrama cuadra
    # sin atribuir el importe a un saldo de apertura.
    db, _ = _tenant_session(engine, "pf-deficit")
    pf = PersonalFinanceService()
    pf.create_entry(
        db, kind="income", category="Nómina", essential=False,
        amount=Decimal("1000"), currency="EUR", date_=date(2026, 2, 1), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Alquiler", essential=True,
        amount=Decimal("900"), currency="EUR", date_=date(2026, 2, 2), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Ocio", essential=False,
        amount=Decimal("400"), currency="EUR", date_=date(2026, 2, 5), note="",
    )
    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 4, 15),
    )
    assert out["summary"]["remainder"] == -300.0
    deficit_node = next(node for node in out["sankey"]["nodes"] if node["id"] == "deficit")
    assert deficit_node == {"id": "deficit", "label": "Déficit del periodo (origen no identificado)", "kind": "deficit"}
    links = {(link["source"], link["target"]): link["value"]
             for link in out["sankey"]["links"]}
    assert links == {
        ("deficit", "income"): 300.0,
        ("income", "essential"): 900.0,
        ("income", "nonessential"): 400.0,
    }
    sources = out["summary"]["income"] + links[("deficit", "income")]
    destinations = sum(
        value for (source, _), value in links.items() if source == "income"
    )
    assert sources == destinations == 1300.0
    db.close()

    # Sin ingresos en el periodo el diagrama tampoco se esconde: el gasto
    # no tiene un origen identificado por estos datos.
    db, _ = _tenant_session(engine, "pf-deficit-zero")
    pf.create_entry(
        db, kind="expense", category="Alquiler", essential=True,
        amount=Decimal("500"), currency="EUR", date_=date(2026, 2, 2), note="",
    )
    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 4, 15),
    )
    assert out["summary"]["income"] == 0.0
    assert out["summary"]["remainder"] == -500.0
    links = {(link["source"], link["target"]): link["value"]
             for link in out["sankey"]["links"]}
    assert links == {
        ("deficit", "income"): 500.0,
        ("income", "essential"): 500.0,
    }
    db.close()


def test_pending_is_current_period_not_accumulated_gap(engine):
    db, _ = _tenant_session(engine, "pf-pending")
    _seed_plan_and_finance(db)
    metrics = InvestmentPlanService().plan_metrics(db, today=date(2026, 4, 15))
    # Acumulado: previsto 900 (ene-mar) frente a neto 1150: va por delante.
    assert metrics["actual_contributions_base"] == 1150.0
    assert metrics["gap_base"] == -250.0
    assert metrics["on_track"] is True
    # Pero la cuota de abril sigue pendiente en 250: el adelanto de enero
    # no tapa el periodo en curso.
    pending = InvestmentPlanService().current_period_pending(
        db, target_currency="EUR", today=date(2026, 4, 15)
    )
    assert pending == Decimal("250")
    db.close()


def test_available_and_shortfall_with_balance_above_cushion(engine, monkeypatch):
    db, _ = _tenant_session(engine, "pf-available")
    _seed_plan_and_finance(db)
    monkeypatch.setattr("app.services.personal_finance_service.local_today", lambda: date(2026, 4, 15))
    PersonalFinanceService().upsert_settings(
        db, outside_broker_balance=Decimal("3200"), currency="EUR",
        balance_date=date(2026, 4, 15), essential_monthly=Decimal("1000"),
        cushion_months=3, pending_reviewed=True,
    )
    out = PersonalFinanceService().overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 4, 15),
    )
    assert out["summary"]["available_to_invest"] == 200.0
    assert out["summary"]["shortfall"] == 50.0  # 250 pendiente - 200 disponible
    # Colchón ya cubierto: todo el retenido es resto, sin nodo colchón.
    targets = {link["target"] for link in out["sankey"]["links"]}
    assert "cushion" not in targets
    assert "remainder" in targets
    db.close()


def test_tenant_isolation_entries_and_settings(engine):
    db_a, _ = _tenant_session(engine, "pf-tenant-a")
    _seed_plan_and_finance(db_a)
    entry_id = PersonalFinanceService().overview(
        db_a, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31),
        today=date(2026, 4, 15),
    )["entries"][0]["id"]
    db_a.close()

    db_b, _ = _tenant_session(engine, "pf-tenant-b")
    pf = PersonalFinanceService()
    out_b = pf.overview(
        db_b, date_from=date(2026, 1, 1), date_to=date(2026, 12, 31),
        today=date(2026, 4, 15),
    )
    assert out_b["settings"] is None
    assert out_b["entries"] == []
    assert out_b["summary"]["income"] == 0.0
    assert out_b["summary"]["cushion_target"] is None
    assert out_b["summary"]["available_to_invest"] is None
    # Ni editar ni borrar el movimiento de otro tenant conociendo su id.
    assert pf.update_entry(db_b, entry_id, {"amount": Decimal("1")}) is None
    assert pf.delete_entry(db_b, entry_id) is False
    db_b.close()


def test_fx_missing_is_null_never_parity(engine):
    db, _ = _tenant_session(engine, "pf-fx")
    pf = PersonalFinanceService()
    pf.upsert_settings(
        db, outside_broker_balance=Decimal("1000"), currency="EUR",
        balance_date=date(2026, 2, 1), essential_monthly=Decimal("500"),
        cushion_months=2,
    )
    pf.create_entry(
        db, kind="income", category="Extra", essential=False,
        amount=Decimal("100"), currency="USD", date_=date(2026, 2, 1), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Alquiler", essential=True,
        amount=Decimal("400"), currency="EUR", date_=date(2026, 2, 2), note="",
    )
    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 2, 28),
    )
    assert out["summary"]["income"] is None  # USD sin FX: no se suma a la par
    assert out["summary"]["savings"] is None
    assert out["summary"]["remainder"] is None
    assert out["summary"]["essential_expenses"] == 400.0
    assert out["monthly"][0]["income"] is None
    assert out["sankey"]["links"] == []  # sin diagrama parcial disfrazado
    db.close()


def test_entry_validation_and_patch(engine):
    db, _ = _tenant_session(engine, "pf-validation")
    pf = PersonalFinanceService()
    with pytest.raises(ValueError, match="esencial"):
        pf.create_entry(
            db, kind="income", category="Nómina", essential=True,
            amount=Decimal("10"), currency="EUR", date_=date(2026, 2, 1), note="",
        )
    db.rollback()
    entry = pf.create_entry(
        db, kind="expense", category="  Ocio ", essential=False,
        amount=Decimal("10.005"), currency="eur", date_=date(2026, 2, 1), note="",
    )
    assert entry.category == "Ocio"
    assert entry.amount == Decimal("10.01")
    assert entry.currency == "EUR"
    updated = pf.update_entry(db, entry.id, {"essential": True, "amount": Decimal("12")})
    assert updated is not None and updated.essential is True
    assert updated.amount == Decimal("12.00")
    with pytest.raises(ValueError, match="esencial"):
        pf.update_entry(db, entry.id, {"kind": "income"})
    db.rollback()
    assert pf.delete_entry(db, entry.id) is True
    db.close()


def _seed_history(db: Session) -> None:
    plan = InvestmentPlanService()
    plan.upsert_plan(
        db, monthly_contribution=Decimal("300"),
        monthly_contribution_currency="EUR", start_date=date(2026, 1, 1),
        horizon_years=30, target_allocations=[],
    )
    plan.add_contribution(db, date_=date(2026, 1, 5), amount=Decimal("300"))
    plan.add_contribution(
        db, date_=date(2026, 3, 5), amount=Decimal("100"), kind="withdrawal"
    )
    with_isin = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="I", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[], isin="US0378331005",
    )
    bad_isin = Company(
        ticker="ZZZZ", name="Zeta", exchange="BME", currency="USD",
        sector="Tech", industry="I", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[],
        factor_tags=[], isin="NO-ES-ISIN",
    )
    db.add_all([with_isin, bad_isin])
    db.commit()
    db.add_all([
        Transaction(
            company_id=with_isin.id, trade_date=date(2026, 2, 1), action="buy",
            quantity=Decimal("10"), price=Decimal("100"), fees=Decimal("2"),
            currency="EUR", raw_payload={"notes": "Compra mensual", "notes_author": "user"},
        ),
        Transaction(
            company_id=with_isin.id, trade_date=date(2026, 2, 20), action="sell",
            quantity=Decimal("4"), price=Decimal("120"), fees=Decimal("2"),
            currency="EUR", raw_payload={},
        ),
        Transaction(
            company_id=bad_isin.id, trade_date=date(2026, 2, 10), action="buy",
            quantity=Decimal("1"), price=Decimal("50"), fees=Decimal("0"),
            currency="USD", raw_payload={},
        ),
        # Acción de caja del extracto: no es compra/venta y no entra.
        Transaction(
            company_id=None, trade_date=date(2026, 2, 15), action="fee",
            quantity=Decimal("0"), price=Decimal("-3"), fees=Decimal("0"),
            currency="EUR", raw_payload={},
        ),
    ])
    db.commit()


def test_history_merges_kinds_filters_and_isin(engine):
    db, _ = _tenant_session(engine, "pf-history")
    _seed_history(db)
    service = PortfolioHistoryService()
    out = service.history(db, kind="all", limit=50, offset=0)
    assert out["total"] == 5
    assert out["has_more"] is False
    assert out["next_offset"] is None
    assert [item["kind"] for item in out["items"]] == [
        "withdrawal", "sell", "buy", "buy", "contribution",
    ]
    by_kind_date = {(i["kind"], i["date"]): i for i in out["items"]}
    buy = by_kind_date[("buy", "2026-02-01")]
    assert buy["symbol"] == "AAPL" and buy["isin"] == "US0378331005"
    assert buy["gross"] == 1000.0 and buy["net"] == 1002.0
    assert buy["amount"] == -1002.0  # sale caja de la cuenta del bróker
    assert buy["fx_rate"] == 1.0
    assert buy["notes"] == "Compra mensual"  # la edición no las borra
    sell = by_kind_date[("sell", "2026-02-20")]
    assert sell["gross"] == 480.0 and sell["net"] == 478.0
    assert sell["amount"] == 478.0
    usd_buy = by_kind_date[("buy", "2026-02-10")]
    assert usd_buy["isin"] is None  # ISIN real o null, nunca el inventado
    assert usd_buy["fx_rate"] is None  # USD sin tipo fechado: no paridad
    contribution = by_kind_date[("contribution", "2026-01-05")]
    assert contribution["symbol"] is None and contribution["quantity"] is None
    assert contribution["amount"] == 300.0 and contribution["fees"] == 0.0
    withdrawal = by_kind_date[("withdrawal", "2026-03-05")]
    assert withdrawal["amount"] == -100.0

    for kind, expected in [
        ("buy", 2), ("sell", 1), ("contribution", 1), ("withdrawal", 1),
    ]:
        filtered = service.history(db, kind=kind, limit=50, offset=0)
        assert filtered["total"] == expected
        assert {item["kind"] for item in filtered["items"]} == {kind}
    db.close()


def test_history_pagination_is_stable_and_tenant_scoped(engine):
    db, _ = _tenant_session(engine, "pf-history-page")
    _seed_history(db)
    service = PortfolioHistoryService()
    seen: list[tuple[str, int]] = []
    offset = 0
    key_queries = []

    def capture_keys(_connection, _cursor, statement, parameters, _context, _executemany):
        sql = " ".join(statement.lower().split())
        if sql.startswith("select transactions.id, transactions.trade_date, transactions.created_at from transactions"):
            key_queries.append((sql, parameters))

    event.listen(engine, "before_cursor_execute", capture_keys)
    try:
        while True:
            page = service.history(db, kind="all", limit=2, offset=offset)
            assert page["total"] == 5
            seen.extend((item["kind"], item["id"]) for item in page["items"])
            if not page["has_more"]:
                assert page["next_offset"] is None
                break
            offset = page["next_offset"]
        end = service.history(db, kind="all", limit=2, offset=5)
    finally:
        event.remove(engine, "before_cursor_execute", capture_keys)
    assert end == {"items": [], "total": 5, "has_more": False, "next_offset": None}
    assert len(key_queries) == 4
    assert all("limit ? offset ?" in sql for sql, _parameters in key_queries)
    assert [parameters[-2:] for _, parameters in key_queries] == [(2, 0), (4, 0), (6, 0), (7, 0)]
    assert len(seen) == 5
    assert len(set(seen)) == 5  # sin repetidos entre páginas
    db.close()

    db_b, _ = _tenant_session(engine, "pf-history-other")
    empty = service.history(db_b, kind="all", limit=50, offset=0)
    assert empty == {"items": [], "total": 0, "has_more": False, "next_offset": None}
    db_b.close()


@pytest.mark.parametrize("kind", ["buy", "sell"])
def test_history_trade_filters_limit_keys_in_sql_with_stable_tenant_order(engine, kind):
    db, _ = _tenant_session(engine, "history-page-owner")
    other_db, _ = _tenant_session(engine, "history-page-other")
    day = date(2026, 2, 12)
    early = datetime(2026, 2, 12, 8)
    late = datetime(2026, 2, 12, 10)

    def add_trade(session, portfolio_id, action, created_at, trade_date=day):
        row = Transaction(
            portfolio_id=portfolio_id, trade_date=trade_date, created_at=created_at,
            action=action, quantity=Decimal("1"), price=Decimal("50"), currency="EUR",
        )
        session.add(row)
        session.flush()
        return row.id

    with db, other_db:
        first = Portfolio(name="Primera", base_currency="EUR")
        second = Portfolio(name="Segunda", base_currency="EUR")
        db.add_all([first, second])
        db.flush()
        old = add_trade(db, first.id, kind, late, date(2026, 2, 11))
        earlier = add_trade(db, second.id, kind, early)
        lower_id = add_trade(db, first.id, kind, late)
        higher_id = add_trade(db, second.id, kind, late)
        add_trade(db, second.id, "sell" if kind == "buy" else "buy", late)
        db.commit()
        foreign = Portfolio(name="Ajena", base_currency="EUR")
        other_db.add(foreign)
        other_db.flush()
        add_trade(other_db, foreign.id, kind, late)
        other_db.commit()

        key_queries = []

        def capture_keys(_connection, _cursor, statement, parameters, _context, _executemany):
            sql = " ".join(statement.lower().split())
            if sql.startswith("select transactions.id, transactions.trade_date, transactions.created_at from transactions"):
                key_queries.append((sql, parameters))

        event.listen(engine, "before_cursor_execute", capture_keys)
        try:
            service = PortfolioHistoryService()
            head = service.history(db, kind=kind, limit=2, offset=0)
            tail = service.history(db, kind=kind, limit=2, offset=2)
            end = service.history(db, kind=kind, limit=2, offset=4)
        finally:
            event.remove(engine, "before_cursor_execute", capture_keys)

        assert [item["id"] for item in head["items"]] == [higher_id, lower_id]
        assert [item["id"] for item in tail["items"]] == [earlier, old]
        assert (head["total"], head["has_more"], head["next_offset"]) == (4, True, 2)
        assert (tail["total"], tail["has_more"], tail["next_offset"]) == (4, False, None)
        assert end == {"items": [], "total": 4, "has_more": False, "next_offset": None}
        assert len(key_queries) == 3
        assert all("limit ? offset ?" in sql for sql, _parameters in key_queries)
        assert [parameters[-2:] for _, parameters in key_queries] == [(2, 0), (2, 2), (2, 4)]


def test_privacy_export_includes_personal_finance_own_tenant_only(engine, monkeypatch):
    monkeypatch.setattr(PrivacyService, "_audit", lambda *a, **kw: None)
    db, _ = _tenant_session(engine, "pf-privacy")
    _seed_plan_and_finance(db)
    data = PrivacyService().export_account(db)
    assert len(data["personal_finance_settings"]) == 1
    assert data["personal_finance_settings"][0]["outside_broker_balance"] == 2500.0
    assert {row["category"] for row in data["personal_finance_entries"]} == {
        "Nómina", "Alquiler", "Ocio",
    }
    assert {row["kind"] for row in data["plan_contributions"]} == {
        "contribution", "withdrawal",
    }
    # El borrado de cuenta purga por tenant_id: ambas tablas están en su
    # alcance genérico, no hace falta una lista aparte.
    scoped = {table.name for table in _tenant_scoped_tables(db.connection())}
    assert {"personal_finance_settings", "personal_finance_entries"} <= scoped
    db.close()


def test_migration_0196_additive_and_legacy_contributions(tmp_path):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = (
        Path(__file__).resolve().parents[1]
        / "alembic" / "versions" / "0196_personal_finance.py"
    )
    spec = importlib.util.spec_from_file_location("mig0196", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0195_community_alias_projection"

    eng = create_engine(f"sqlite:///{tmp_path / 'mig.db'}")
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE tenants (id INTEGER PRIMARY KEY, external_id VARCHAR(160))"
        ))
        conn.execute(text(
            "CREATE TABLE plan_contributions ("
            "id INTEGER PRIMARY KEY, tenant_id INTEGER, plan_id INTEGER, "
            "date DATE, amount NUMERIC(14,2), currency VARCHAR(10), "
            "external_id VARCHAR(120), note VARCHAR(500), "
            "created_at DATETIME, updated_at DATETIME)"
        ))
        conn.execute(text(
            "INSERT INTO plan_contributions VALUES "
            "(1, 1, 1, '2026-01-05', 300, 'EUR', NULL, '', '2026-01-05', '2026-01-05')"
        ))
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            migration.upgrade()
        tables = set(inspect(conn).get_table_names())
        assert {"personal_finance_settings", "personal_finance_entries"} <= tables
        kind = conn.execute(
            text("SELECT kind FROM plan_contributions WHERE id = 1")
        ).scalar()
        assert kind == "contribution"  # las antiguas son aportaciones
        # Downgrade sin datos declarados: retira lo añadido.
        with Operations.context(context):
            migration.downgrade()
        tables = set(inspect(conn).get_table_names())
        assert "personal_finance_entries" not in tables
        columns = {c["name"] for c in inspect(conn).get_columns("plan_contributions")}
        assert "kind" not in columns
    eng.dispose()


def test_routes_contract_and_cross_tenant(monkeypatch):
    monkeypatch.setattr(
        auth_module, "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET),
    )
    init_db()
    suffix = uuid4().hex[:8]
    tenant_ext = f"pf-routes-{suffix}"
    other_ext = f"pf-routes-other-{suffix}"
    db = SessionLocal()
    db.add_all([
        Tenant(external_id=tenant_ext, name="PF routes"),
        Tenant(external_id=other_ext, name="PF routes other"),
    ])
    db.commit()
    db.close()
    client = TestClient(main.app)
    today = local_today().isoformat()

    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "PUT",
        "/api/plan/personal-finance/settings",
        json_body={
            "outside_broker_balance": 2500, "currency": "EUR",
            "balance_date": today, "essential_monthly": 1000,
            "cushion_months": 3,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["cushion_months"] == 3

    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "POST",
        "/api/plan/personal-finance/entries",
        json_body={
            "kind": "income", "category": "Nómina", "essential": False,
            "amount": 2000, "currency": "EUR", "date": today, "note": "",
        },
    )
    assert res.status_code == 201, res.text
    entry_id = res.json()["id"]

    # Plan + retirada por la API del plan (kind nuevo, importe positivo).
    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "PUT", "/api/plan",
        json_body={
            "monthly_contribution": 300, "start_date": today,
            "horizon_years": 30, "target_allocations": [],
        },
    )
    assert res.status_code == 200, res.text
    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "POST", "/api/plan/contributions",
        json_body={"date": today, "amount": 100, "kind": "withdrawal"},
    )
    assert res.status_code == 201, res.text
    assert res.json()["kind"] == "withdrawal"

    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "GET",
        "/api/plan/personal-finance",
        params={"from": today, "to": today},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert set(payload) == {"settings", "summary", "monthly", "sankey", "entries"}
    assert set(payload["summary"]) == {
        "income", "expenses", "essential_expenses", "nonessential_expenses",
        "savings", "cushion_target", "available_to_invest", "capacity",
        "plan_pending_current_period", "shortfall", "contributions",
        "withdrawals", "net_contributions", "remainder", "currency",
    }
    assert payload["summary"]["income"] == 2000.0
    assert payload["summary"]["withdrawals"] == 100.0
    assert payload["summary"]["net_contributions"] == -100.0
    assert set(payload["entries"][0]) == {
        "id", "kind", "category", "essential", "pending", "amount", "currency", "date", "note",
    }
    assert set(payload["monthly"][0]) == {
        "month", "income", "expenses", "essential_expenses",
        "nonessential_expenses", "savings", "contributions", "withdrawals", "net",
    }

    res = signed_request(
        client, SECRET, tenant_ext, "pf-user", "GET", "/api/portfolio/history",
        params={"kind": "withdrawal", "limit": 10, "offset": 0},
    )
    assert res.status_code == 200, res.text
    history = res.json()
    assert set(history) == {"items", "total", "has_more", "next_offset"}
    assert history["total"] == 1
    assert set(history["items"][0]) == {
        "id", "source", "kind", "date", "symbol", "name", "isin", "quantity",
        "price", "gross", "net", "fees", "currency", "fx_rate", "amount",
        "notes",
    }
    assert history["items"][0]["source"] == "plan"
    assert history["items"][0]["amount"] == -100.0

    # La API registra un vencimiento sin convertirlo en gasto pagado.
    pending_expense = signed_request(
        client, SECRET, tenant_ext, "pf-user", "POST", "/api/plan/personal-finance/entries",
        json_body={"kind": "expense", "category": "Fixture pending", "amount": 125,
                   "currency": "EUR", "date": today, "pending": True},
    )
    assert pending_expense.status_code == 201 and pending_expense.json()["pending"] is True
    pending_id = pending_expense.json()["id"]
    review = signed_request(
        client, SECRET, tenant_ext, "pf-user", "PUT", "/api/plan/personal-finance/settings",
        json_body={"outside_broker_balance": 1700, "currency": "EUR", "balance_date": today,
                   "essential_monthly": 1000, "cushion_months": 1, "pending_reviewed": True},
    )
    assert review.status_code == 200 and review.json()["pending_reviewed"] is True
    overview = signed_request(client, SECRET, tenant_ext, "pf-user", "GET", "/api/plan/personal-finance").json()
    assert overview["summary"]["expenses"] == 0.0
    assert overview["summary"]["capacity"]["week"]["available"] == 575.0
    assert signed_request(client, SECRET, other_ext, "pf-user", "PATCH",
        f"/api/plan/personal-finance/entries/{pending_id}", json_body={"pending": False}).status_code == 404
    paid = signed_request(client, SECRET, tenant_ext, "pf-user", "PATCH",
        f"/api/plan/personal-finance/entries/{pending_id}", json_body={"pending": False})
    assert paid.status_code == 200 and paid.json()["pending"] is False
    after = signed_request(client, SECRET, tenant_ext, "pf-user", "GET", "/api/plan/personal-finance").json()
    assert after["summary"]["expenses"] == 125.0
    assert after["summary"]["capacity"]["month"]["available"] is None

    # Otro tenant no ve ni toca el movimiento.
    res = signed_request(
        client, SECRET, other_ext, "pf-user", "PATCH",
        f"/api/plan/personal-finance/entries/{entry_id}",
        json_body={"amount": 1},
    )
    assert res.status_code == 404, res.text
    res = signed_request(
        client, SECRET, other_ext, "pf-user", "GET",
        "/api/plan/personal-finance", params={"from": today, "to": today},
    )
    assert res.status_code == 200, res.text
    assert res.json()["entries"] == []
    assert res.json()["settings"] is None


def test_settings_upsert_is_atomic_one_row_per_tenant(engine):
    db, _ = _tenant_session(engine, "pf-upsert")
    pf = PersonalFinanceService()
    for balance in ("1000", "2000"):
        settings = pf.upsert_settings(
            db,
            outside_broker_balance=Decimal(balance),
            currency="EUR",
            balance_date=date(2026, 4, 1),
            essential_monthly=Decimal("500"),
            cushion_months=6,
        )
    assert settings.outside_broker_balance == Decimal("2000.00")
    rows = db.execute(text("SELECT COUNT(*) FROM personal_finance_settings")).scalar()
    assert rows == 1
    db.close()


def test_capacity_uses_today_and_overdue_across_report_ranges_without_paid_or_plan_double_counting(engine, monkeypatch):
    from datetime import timedelta

    from app.models import PersonalFinanceEntry

    today = date(2026, 12, 16)  # miércoles
    monkeypatch.setattr('app.services.personal_finance_service.local_today', lambda: today)
    db, _ = _tenant_session(engine, 'pf-horizons')
    pf = PersonalFinanceService()
    plan_service = InvestmentPlanService()
    plan_service.upsert_plan(db, monthly_contribution=Decimal('1000'), start_date=today.replace(day=1),
                             horizon_years=30, target_allocations=[], monthly_contribution_currency='EUR')
    plan_service.add_contribution(db, date_=today, amount=Decimal('150'), currency='EUR')

    for day, kind, amount, pending, currency in [
        (date(2026, 11, 30), 'expense', '20', True, 'EUR'),
        (date(2026, 12, 18), 'expense', '230', True, 'EUR'),
        (date(2026, 12, 29), 'expense', '100', True, 'EUR'),
        (date(2027, 1, 4), 'expense', '888', True, 'EUR'),
        (today, 'expense', '42.20', False, 'EUR'),
        (today, 'income', '900', False, 'EUR'),
    ]:
        pf.create_entry(db, kind=kind, category='Fixture', essential=False, amount=Decimal(amount),
                        currency=currency, date_=day, note='', pending=pending)
    # Legacy rows (API tolerated tomorrow before this change) remain in the
    # history but must not increase settled amounts before their date.
    db.add(PersonalFinanceEntry(kind='income', category='Legacy future', essential=False,
                               amount=Decimal(500), currency='EUR', date=today + timedelta(days=1), note=''))
    db.commit()

    def totals(start=date(2026, 12, 1), end=today, as_of=today):
        return pf.overview(db, date_from=start, date_to=end, today=as_of)['summary']

    params = dict(outside_broker_balance=Decimal(1600), currency='EUR', balance_date=today,
                  essential_monthly=Decimal(350), cushion_months=2)
    pf.upsert_settings(db, **params)
    assert totals()['capacity']['week']['available'] is None
    pf.upsert_settings(db, **params, pending_reviewed=True)
    summary = totals(end=date(2026, 12, 31))
    assert summary['capacity'] == {
        'today': '2026-12-16', 'reviewed': True,
        'week': {'end': '2026-12-20', 'pending_expenses': 250.0, 'available': 650.0},
        'month': {'end': '2026-12-31', 'pending_expenses': 350.0, 'available': 550.0},
    }
    assert summary['available_to_invest'] == 550.0 and summary['plan_pending_current_period'] == 850.0
    assert summary['income'] == 900.0 and summary['expenses'] == 42.20 and summary['contributions'] == 150.0
    assert totals(start=date(2026, 10, 1), end=date(2026, 10, 31))['capacity'] == summary['capacity']
    assert totals(as_of=today + timedelta(days=1))['capacity']['week']['available'] is None
    with pytest.raises(ValueError):
        pf.create_entry(db, kind='income', category='Future', essential=False, amount=Decimal(100),
                        currency='EUR', date_=date(2026, 12, 17), note='')
    foreign = pf.create_entry(db, kind='expense', category='Foreign', essential=False, amount=Decimal(10),
                              currency='USD', date_=date(2026, 12, 27), note='', pending=True)
    assert totals()['capacity']['reviewed'] is False
    pf.upsert_settings(db, **params, pending_reviewed=True)
    assert totals()['capacity']['week']['available'] == 650.0
    assert totals()['capacity']['month']['available'] is None
    assert pf.delete_entry(db, foreign.id)
    assert totals()['capacity']['reviewed'] is False
    pf.upsert_settings(db, **params, pending_reviewed=True)
    transfer = plan_service.add_contribution(db, date_=today, amount=Decimal('25'), currency='EUR', kind='withdrawal')
    assert totals()['capacity']['reviewed'] is False
    pf.upsert_settings(db, **params, pending_reviewed=True)
    assert plan_service.delete_contribution(db, transfer.id)
    assert totals()['capacity']['reviewed'] is False
    db.close()


def test_capacity_horizons_are_calendar_bounds_at_month_end_and_zero_is_valid(engine, monkeypatch):
    today = date(2027, 3, 31)  # miércoles, el domingo cae en abril
    monkeypatch.setattr('app.services.personal_finance_service.local_today', lambda: today)
    db, _ = _tenant_session(engine, 'pf-month-end')
    pf = PersonalFinanceService()
    pf.create_entry(db, kind='expense', category='April', essential=False, amount=Decimal(200),
                    currency='EUR', date_=date(2027, 4, 1), note='', pending=True)
    pf.upsert_settings(db, outside_broker_balance=Decimal(100), currency='EUR', balance_date=today,
                       essential_monthly=Decimal(0), cushion_months=0, pending_reviewed=True)
    cap = pf.overview(db, date_from=today, date_to=today, today=today)['summary']['capacity']
    assert cap['week'] == {'end': '2027-04-04', 'pending_expenses': 200.0, 'available': 0.0}
    assert cap['month'] == {'end': '2027-03-31', 'pending_expenses': 0.0, 'available': 100.0}
    db.close()


def test_migration_0197_marks_legacy_unreviewed_without_rewriting_entries(tmp_path):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parents[1] / 'alembic/versions/0197_finance_horizons.py'
    spec = importlib.util.spec_from_file_location('mig0197', path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    eng = create_engine(f"sqlite:///{tmp_path / 'mig197.db'}")
    with eng.begin() as conn:
        conn.execute(text('CREATE TABLE personal_finance_settings (id INTEGER PRIMARY KEY, balance NUMERIC)'))
        conn.execute(text('CREATE TABLE personal_finance_entries (id INTEGER PRIMARY KEY, amount NUMERIC)'))
        conn.execute(text('INSERT INTO personal_finance_settings VALUES (1, 750)'))
        conn.execute(text('INSERT INTO personal_finance_entries VALUES (1, 125)'))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.execute(text('SELECT balance, pending_reviewed FROM personal_finance_settings')).one() == (750, 0)
            assert conn.execute(text('SELECT amount, pending FROM personal_finance_entries')).one() == (125, 0)
            conn.execute(text('UPDATE personal_finance_entries SET pending = true'))
            with pytest.raises(RuntimeError, match='unpaid finance entries'):
                migration.downgrade()
            conn.execute(text('UPDATE personal_finance_entries SET pending = false'))
            migration.downgrade()
        assert conn.execute(text('SELECT * FROM personal_finance_settings')).one() == (1, 750)
        assert conn.execute(text('SELECT * FROM personal_finance_entries')).one() == (1, 125)
    eng.dispose()


def test_external_movements_union_dedupes_plan_and_broker(engine):
    """Tenant de prueba: el mismo dinero manual+extracto cuenta una vez.

    Gastos/ahorro/flujo, métricas del plan, lista de aportaciones e
    historial de Cartera leen el mismo libro: depósito importado sin
    gemela manual baja el resto y cubre cuota; la gemela no duplica.
    """
    db, _ = _tenant_session(engine, "pf-union")
    plan = InvestmentPlanService()
    plan.upsert_plan(
        db, monthly_contribution=Decimal("300"),
        monthly_contribution_currency="EUR", start_date=date(2026, 1, 1),
        horizon_years=30, target_allocations=[],
    )
    pf = PersonalFinanceService()
    pf.create_entry(
        db, kind="income", category="Nómina", essential=False,
        amount=Decimal("2000"), currency="EUR", date_=date(2026, 2, 1), note="",
    )
    pf.create_entry(
        db, kind="expense", category="Alquiler", essential=True,
        amount=Decimal("1000"), currency="EUR", date_=date(2026, 2, 2), note="",
    )
    # Manual 300 el 5-feb y su gemela en el extracto: un solo movimiento.
    plan.add_contribution(db, date_=date(2026, 2, 5), amount=Decimal("300"))
    db.add_all([
        Transaction(
            company_id=None, trade_date=date(2026, 2, 5), action="deposit",
            quantity=Decimal("1"), price=Decimal("300"), fees=Decimal("0"),
            currency="EUR", raw_payload={},
        ),
        # Depósito solo en el extracto y retirada solo en el extracto.
        Transaction(
            company_id=None, trade_date=date(2026, 2, 6), action="deposit",
            quantity=Decimal("1"), price=Decimal("200"), fees=Decimal("0"),
            currency="EUR", raw_payload={},
        ),
        Transaction(
            company_id=None, trade_date=date(2026, 2, 7), action="withdrawal",
            quantity=Decimal("1"), price=Decimal("50"), fees=Decimal("0"),
            currency="EUR", raw_payload={},
        ),
        # cash_misc externo antiguo con signo.
        Transaction(
            company_id=None, trade_date=date(2026, 2, 8), action="cash_misc",
            quantity=Decimal("1"), price=Decimal("100"), fees=Decimal("0"),
            currency="EUR", raw_payload={"type": "Deposit"},
        ),
    ])
    db.commit()

    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 2, 28),
    )
    summary = out["summary"]
    assert summary["contributions"] == 600.0  # 300 manual + 200 + 100 extracto
    assert summary["withdrawals"] == 50.0
    assert summary["net_contributions"] == 550.0
    assert summary["savings"] == 1000.0
    assert summary["remainder"] == 450.0  # ahorro - neto, sin doble conteo
    assert out["monthly"][0]["contributions"] == 600.0
    assert out["monthly"][0]["withdrawals"] == 50.0
    assert out["monthly"][0]["net"] == 450.0
    links = {(link["source"], link["target"]): link["value"]
             for link in out["sankey"]["links"]}
    assert links[("income", "contributions")] == 550.0
    assert sum(v for (src, _), v in links.items() if src == "income") == 2000.0
    # La cuota de febrero queda cubierta también por el extracto.
    assert summary["plan_pending_current_period"] == 0.0

    metrics = plan.plan_metrics(db, today=date(2026, 2, 28))
    assert metrics["actual_contributions_base"] == 550.0

    listed = plan.list_contributions(db)
    assert [(m.source, m.kind, float(m.amount)) for m in listed] == [
        ("plan", "contribution", 300.0),
        ("broker", "contribution", 200.0),
        ("broker", "withdrawal", 50.0),
        ("broker", "contribution", 100.0),
    ]
    # Con tope, los más recientes (antes salían los más antiguos).
    assert [float(m.amount) for m in plan.list_contributions(db, limit=2)] == [
        50.0, 100.0,
    ]

    history = PortfolioHistoryService()
    all_items = history.history(db, kind="all", limit=50, offset=0)
    assert all_items["total"] == 4
    assert [(i["source"], i["kind"], i["amount"]) for i in all_items["items"]] == [
        ("broker", "contribution", 100.0),
        ("broker", "withdrawal", -50.0),
        ("broker", "contribution", 200.0),
        ("plan", "contribution", 300.0),
    ]
    assert history.history(db, kind="contribution", limit=50, offset=0)["total"] == 3
    assert history.history(db, kind="withdrawal", limit=50, offset=0)["total"] == 1
    db.close()

    # Otro tenant no ve ni suma los movimientos de este.
    db_b, _ = _tenant_session(engine, "pf-union-other")
    out_b = PersonalFinanceService().overview(
        db_b, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 2, 28),
    )
    assert out_b["summary"]["contributions"] == 0.0
    assert PortfolioHistoryService().history(
        db_b, kind="all", limit=50, offset=0
    )["total"] == 0
    db_b.close()


def test_save_and_edit_personal_finance_tenant_roundtrip(engine):
    """Guardar/editar en tenant de prueba se refleja en el resumen."""
    db, _ = _tenant_session(engine, "pf-edit")
    pf = PersonalFinanceService()
    pf.upsert_settings(
        db, outside_broker_balance=Decimal("5000"), currency="EUR",
        balance_date=date(2026, 2, 1), essential_monthly=Decimal("1000"),
        cushion_months=3,
    )
    entry = pf.create_entry(
        db, kind="expense", category="Ocio", essential=False,
        amount=Decimal("100"), currency="EUR", date_=date(2026, 2, 3), note="",
    )
    pf.create_entry(
        db, kind="income", category="Nómina", essential=False,
        amount=Decimal("2000"), currency="EUR", date_=date(2026, 2, 1), note="",
    )
    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 2, 28),
    )
    assert out["summary"]["expenses"] == 100.0
    assert out["summary"]["savings"] == 1900.0
    assert out["summary"]["cushion_target"] == 3000.0

    pf.update_entry(db, entry.id, {"amount": Decimal("250"), "essential": True})
    pf.upsert_settings(
        db, outside_broker_balance=Decimal("5000"), currency="EUR",
        balance_date=date(2026, 2, 1), essential_monthly=Decimal("1000"),
        cushion_months=6,
    )
    out = pf.overview(
        db, date_from=date(2026, 2, 1), date_to=date(2026, 2, 28),
        today=date(2026, 2, 28),
    )
    assert out["summary"]["expenses"] == 250.0
    assert out["summary"]["essential_expenses"] == 250.0
    assert out["summary"]["savings"] == 1750.0
    assert out["summary"]["cushion_target"] == 6000.0
    db.close()

    # Editar/borrar el movimiento de otro tenant no lo toca.
    db_b, _ = _tenant_session(engine, "pf-edit-other")
    pf_b = PersonalFinanceService()
    assert pf_b.update_entry(db_b, entry.id, {"amount": Decimal("1")}) is None
    assert pf_b.delete_entry(db_b, entry.id) is False
    db_b.close()
