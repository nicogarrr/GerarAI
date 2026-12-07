"""Importador: reimportar es idempotente (propiedades sobre commit_import real, SQLite).

- Importar el mismo lote dos veces no cambia nada: 0 insertadas, todas omitidas,
  mismas filas y misma posicion.
- La identidad no depende del orden ni del numero de fila: un lote permutado y
  renumerado, con una fila nueva delante, solo inserta la nueva.
- Dos patas identicas dentro de un fichero siguen siendo dos.
"""

import random

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Position, Tenant, Transaction
from app.services.transaction_import_service import ParsedTransaction, TransactionImportService

# Sin fase de shrink: un rojo falla en segundos en vez de minimizar el ejemplo.
_NO_SHRINK = [Phase.explicit, Phase.reuse, Phase.generate]


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)  # noqa: SLF001


def _session():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(Tenant(external_id="t-prop", name="t", metadata_={}))
        s.commit()
    s = factory()
    s.info["tenant_id"] = "t-prop"
    return s


def _leg(i, ticker, day, qty, price):
    return ParsedTransaction(
        row_number=i, ticker=ticker, date=f"2024-{1 + day // 28:02d}-{1 + day % 28:02d}",
        action="buy", quantity=qty, price=price, fees=0.0, currency="EUR",
    )


legs = st.lists(
    st.tuples(st.sampled_from(["AAA", "BBB", "CCC"]), st.integers(0, 120), st.integers(1, 50), st.integers(1, 400)),
    min_size=1, max_size=8,
)


def _batch(raw):
    return [_leg(i + 2, t, d, float(q), p / 10) for i, (t, d, q, p) in enumerate(raw)]


def _state(s):
    rows = sorted(s.execute(select(Transaction.external_id, Transaction.quantity)).all())
    pos = sorted((str(p.company_id), p.quantity) for p in s.scalars(select(Position)).all())
    return rows, pos


@settings(max_examples=25, deadline=None, phases=_NO_SHRINK, suppress_health_check=[HealthCheck.too_slow])
@given(raw=legs)
def test_reimporting_the_same_batch_changes_nothing(raw):
    s = _session()
    svc = TransactionImportService()
    first = svc.commit_import(s, _batch(raw), source_filename="a.csv")
    before = _state(s)
    second = svc.commit_import(s, _batch(raw), source_filename="a.csv")
    assert second["imported_count"] == 0
    assert second["duplicates_skipped"] == first["imported_count"] == len(raw)
    assert _state(s) == before


@settings(max_examples=25, deadline=None, phases=_NO_SHRINK, suppress_health_check=[HealthCheck.too_slow])
@given(raw=legs, seed=st.integers(0, 10_000))
def test_permuted_renumbered_batch_with_one_new_row_inserts_only_the_new_one(raw, seed):
    s = _session()
    svc = TransactionImportService()
    svc.commit_import(s, _batch(raw), source_filename="a.csv")
    total = s.scalar(select(func.count(Transaction.id)))
    again = _batch(raw)
    random.Random(seed).shuffle(again)
    new = _leg(1, "ZZZ", 3, 7.0, 9.9)
    shifted = [new] + [t.model_copy(update={"row_number": t.row_number + 10}) for t in again]
    result = svc.commit_import(s, shifted, source_filename="b.csv")
    assert result["imported_count"] == 1
    assert result["duplicates_skipped"] == len(raw)
    assert s.scalar(select(func.count(Transaction.id))) == total + 1


@settings(max_examples=15, deadline=None, phases=_NO_SHRINK, suppress_health_check=[HealthCheck.too_slow])
@given(n=st.integers(2, 4))
def test_identical_legs_inside_one_file_stay_distinct(n):
    s = _session()
    svc = TransactionImportService()
    batch = [_leg(i + 2, "AAA", 5, 10.0, 3.5) for i in range(n)]
    assert svc.commit_import(s, batch)["imported_count"] == n
    assert svc.commit_import(s, batch)["imported_count"] == 0
    assert s.scalar(select(func.count(Transaction.id))) == n


@settings(max_examples=20, deadline=None, phases=_NO_SHRINK, suppress_health_check=[HealthCheck.too_slow])
@given(raw=legs, field=st.sampled_from(["date", "quantity", "price", "fees", "ticker"]))
def test_changing_any_economic_field_is_a_new_operation_not_a_duplicate(raw, field):
    s = _session()
    svc = TransactionImportService()
    base = _batch(raw)
    svc.commit_import(s, base, source_filename="a.csv")
    total = s.scalar(select(func.count(Transaction.id)))
    changed = []
    for t in base:
        if field == "date":
            upd = {"date": "2023-12-31"}
        elif field == "quantity":
            upd = {"quantity": t.quantity + 1000.0}
        elif field == "price":
            upd = {"price": t.price + 1000.0}
        elif field == "fees":
            upd = {"fees": t.fees + 5.0}
        else:
            upd = {"ticker": "NEW"}
        changed.append(t.model_copy(update=upd))
    result = svc.commit_import(s, changed, source_filename="b.csv")
    assert result["duplicates_skipped"] == 0
    assert result["imported_count"] == len(base)
    assert s.scalar(select(func.count(Transaction.id))) == total + len(base)
