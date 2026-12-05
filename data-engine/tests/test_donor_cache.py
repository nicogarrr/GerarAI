"""Cache en proceso del donante de hechos (select_donor_tenants_for_facts_batch)."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import Company, FinancialFact, Tenant
from app.models.entities import Base
from app.services import shared_public_fundamentals as spf


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    session.add_all([Tenant(id=i, external_id=f"t{i}", name=f"T{i}", status="active", metadata_={}) for i in (1, 2, 3)])
    session.add_all(
        Company(id=i, ticker=f"C{i}", name=f"C{i}", exchange="X", currency="USD", sector="s",
                industry="i", company_type="mature", valuation_model="standard_dcf", factor_tags=[])
        for i in (1, 2)
    )
    session.commit()
    yield session
    session.close()


def _fact(tenant, company, metric="revenue"):
    return FinancialFact(tenant_id=tenant, company_id=company, metric=metric, value=Decimal("1"),
                         unit="USD", period="2025-12-31:FY", fiscal_year=2025, source_type="SEC")


@pytest.fixture()
def calls(monkeypatch):
    seen = []
    real = spf._query_donor_tenants_for_facts

    def spy(db, ids, **kw):
        seen.append(sorted(ids))
        return real(db, ids, **kw)

    monkeypatch.setattr(spf, "_query_donor_tenants_for_facts", spy)
    return seen


def test_segunda_llamada_no_toca_la_bd_y_da_lo_mismo(db, calls):
    db.add(_fact(1, 1))
    db.commit()
    first = spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    second = spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    assert first == second == {1: 1}
    assert calls == [[1]]


def test_solo_consulta_las_empresas_que_faltan(db, calls):
    db.add_all([_fact(1, 1), _fact(3, 2)])
    db.commit()
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    out = spf.select_donor_tenants_for_facts_batch(db, [1, 2], current_tenant_id=2)
    assert out == {1: 1, 2: 3}
    assert calls == [[1], [2]]


def test_sin_donante_tambien_se_cachea_y_no_aparece_en_el_resultado(db, calls):
    assert spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2) == {}
    assert spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2) == {}
    assert calls == [[1]]


def test_la_clave_incluye_el_tenant_activo(db, calls):
    db.add(_fact(1, 1))
    db.commit()
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    # Para el tenant 1 el donante no puede ser el mismo 1: no reutiliza la entrada del 2.
    assert spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=1) == {}
    assert calls == [[1], [1]]


def test_ttl_caduca_y_vuelve_a_consultar(db, calls, monkeypatch):
    db.add(_fact(1, 1))
    db.commit()
    clock = [1000.0]
    monkeypatch.setattr(spf.time, "monotonic", lambda: clock[0])
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    clock[0] += spf._DONOR_CACHE_TTL_SECONDS - 1
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    assert len(calls) == 1
    db.add_all([_fact(3, 1, "a"), _fact(3, 1, "b")])
    db.commit()
    clock[0] += 2
    assert spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2) == {1: 3}
    assert len(calls) == 2


def test_clear_donor_cache_vacia(db, calls):
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    spf.clear_donor_cache()
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    assert len(calls) == 2


def test_cache_acotada_se_vacia_al_llegar_al_maximo(db, calls, monkeypatch):
    monkeypatch.setattr(spf, "_DONOR_CACHE_MAX", 1)
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    spf.select_donor_tenants_for_facts_batch(db, [2], current_tenant_id=2)
    assert len(spf._donor_cache) == 1
    spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=2)
    assert len(calls) == 3


def test_entradas_vacias_no_consultan(db, calls):
    assert spf.select_donor_tenants_for_facts_batch(db, [], current_tenant_id=2) == {}
    assert spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=None) == {}
    assert calls == []


def test_filas_propias_siguen_mandando_aunque_el_donante_este_cacheado(db):
    db.add(_fact(1, 1))
    db.commit()
    db.info["tenant_id"] = 2
    assert {f.tenant_id for f in spf.shared_public_facts(db, 1)} == {1}
    db.add(_fact(2, 1, "propia"))
    db.commit()
    assert spf.shared_public_facts(db, 1) == []
