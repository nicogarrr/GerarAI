"""Importador: la misma pata en OTRA cartera del tenant no bloquea la importacion.

La deduplicacion cuenta patas de la cartera destino; el external_id (UNIQUE por
tenant) se numera en todo el tenant para no chocar con patas movidas.
"""

import pytest
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Portfolio, Tenant, Transaction
from app.services.transaction_import_service import ParsedTransaction, TransactionImportService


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


def _batch(raw):
    return [
        ParsedTransaction(
            row_number=i + 2, ticker=t, date=f"2024-{1 + d // 28:02d}-{1 + d % 28:02d}",
            action="buy", quantity=float(q), price=p / 10, fees=0.0, currency="EUR",
        )
        for i, (t, d, q, p) in enumerate(raw)
    ]


legs = st.lists(
    st.tuples(st.sampled_from(["AAA", "BBB"]), st.integers(0, 60), st.integers(1, 50), st.integers(1, 400)),
    min_size=1, max_size=6,
)


@settings(max_examples=20, deadline=None, phases=[Phase.explicit, Phase.reuse, Phase.generate],
          suppress_health_check=[HealthCheck.too_slow])
@given(raw=legs)
def test_legs_moved_to_another_portfolio_do_not_block_reimport_into_the_default_one(raw):
    s = _session()
    svc = TransactionImportService()
    svc.commit_import(s, _batch(raw), source_filename="a.csv")
    otra = Portfolio(name="Otra", base_currency="EUR", is_default=False)
    s.add(otra)
    s.flush()
    s.execute(update(Transaction).values(portfolio_id=otra.id))
    s.commit()
    result = svc.commit_import(s, _batch(raw), source_filename="a.csv")
    assert result["duplicates_skipped"] == 0
    assert result["imported_count"] == len(raw)
    ids = s.scalars(select(Transaction.external_id)).all()
    assert len(ids) == 2 * len(raw) and len(set(ids)) == len(ids)  # ids unicos por tenant
    assert s.scalar(select(func.count(Transaction.id)).where(Transaction.portfolio_id == otra.id)) == len(raw)
