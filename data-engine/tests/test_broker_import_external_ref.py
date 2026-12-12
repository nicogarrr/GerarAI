"""Identidad por id de operacion del broker (external_ref) al reimportar.

Auditoria A21 importadores: la identidad era solo economica, asi que dos
compras identicas legitimas en extractos/cuentas separadas se colapsaban en
una, y la misma operacion con la comision redondeada distinto entre formatos
entraba dos veces. Con external_ref manda el id del broker (con ocurrencia
para ejecuciones parciales del mismo ID Orden DEGIRO).
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Tenant, Transaction
from app.services.transaction_import_service import ParsedTransaction, TransactionImportService


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)


def _session():
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(Tenant(external_id="t-ref", name="t", metadata_={}))
        s.commit()
    s = factory()
    s.info["tenant_id"] = "t-ref"
    return s


def _leg(ref=None, fees=1.0, qty=10.0, price=100.0, row=2):
    return ParsedTransaction(
        row_number=row, ticker="AAA", date="2025-01-03", action="buy",
        quantity=qty, price=price, fees=fees, currency="EUR", external_ref=ref,
    )


def _count(s):
    return s.scalar(select(func.count(Transaction.id)))


def test_identical_trades_with_different_broker_ids_are_two():
    svc, s = TransactionImportService(), _session()
    assert svc.commit_import(s, [_leg("trade_republic:t-1")])["imported_count"] == 1
    # Otra cuenta / otro extracto parcial: misma economia, distinto id.
    assert svc.commit_import(s, [_leg("trade_republic:t-2")])["imported_count"] == 1
    assert _count(s) == 2
    # Reimportar cualquiera de los dos no duplica.
    again = svc.commit_import(s, [_leg("trade_republic:t-1"), _leg("trade_republic:t-2", row=3)])
    assert again["imported_count"] == 0 and again["duplicates_skipped"] == 2
    assert _count(s) == 2


def test_same_broker_id_with_rounded_fee_is_the_same_operation():
    svc, s = TransactionImportService(), _session()
    assert svc.commit_import(s, [_leg("degiro:o-1", fees=1.0)])["imported_count"] == 1
    res = svc.commit_import(s, [_leg("degiro:o-1", fees=1.004)])
    assert res["imported_count"] == 0 and res["duplicates_skipped"] == 1
    assert _count(s) == 1


def test_partial_fills_sharing_order_id_stay_distinct_and_reimport_is_idempotent():
    svc, s = TransactionImportService(), _session()
    fills = [_leg("degiro:o-9", qty=6.0, row=2), _leg("degiro:o-9", qty=4.0, price=100.5, row=3)]
    assert svc.commit_import(s, fills)["imported_count"] == 2
    again = svc.commit_import(s, fills)
    assert again["imported_count"] == 0 and again["duplicates_skipped"] == 2
    assert _count(s) == 2


def test_legacy_economic_leg_blocks_reimport_with_ref():
    svc, s = TransactionImportService(), _session()
    # Importada antes de existir external_ref: huella economica.
    assert svc.commit_import(s, [_leg(None)])["imported_count"] == 1
    res = svc.commit_import(s, [_leg("xtb:42")])
    assert res["imported_count"] == 0 and res["duplicates_skipped"] == 1
    assert _count(s) == 1


def test_without_ref_identity_is_still_economic():
    svc, s = TransactionImportService(), _session()
    assert svc.commit_import(s, [_leg(None)])["imported_count"] == 1
    assert svc.commit_import(s, [_leg(None)])["imported_count"] == 0
    assert _count(s) == 1

def test_new_partial_fill_arriving_alone_in_later_statement_imports():
    svc, s = TransactionImportService(), _session()
    assert svc.commit_import(s, [_leg("degiro:o-7", qty=6.0, row=2)])["imported_count"] == 1
    later = _leg("degiro:o-7", qty=4.0, price=100.5, row=2)
    assert svc.commit_import(s, [later])["imported_count"] == 1
    assert _count(s) == 2
    again = svc.commit_import(s, [later])
    assert again["imported_count"] == 0 and again["duplicates_skipped"] == 1
    assert _count(s) == 2
