"""Bordes de /own-consensus y /fact-source-link: 404, reservas y anclaje SEC."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import estimates as estimates_route
from app.core.database import Base, get_db
from app.models import Company, Tenant
from app.models.entities import FinancialFact


@pytest.fixture()
def env():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    db = SessionLocal()
    db.add(Tenant(id=1, external_id="t1", name="T1", status="active", metadata_={}))
    db.add(
        Company(
            id=1,
            ticker="ACME",
            name="Acme Corp",
            exchange="NASDAQ",
            currency="USD",
            cik="0000123456",
            sector="Technology",
            industry="Software",
            company_type="mature",
            valuation_model="standard_dcf",
            factor_tags=["saas"],
        )
    )
    db.commit()

    app = FastAPI()
    app.include_router(estimates_route.router, prefix="/api/companies")

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    try:
        yield client, db
    finally:
        db.close()
        engine.dispose()


def _seed_fact(db, **over):
    base = dict(
        company_id=1,
        tenant_id=1,
        metric="revenue",
        period="2025-12-31:FY",
        value=Decimal("1000"),
        unit="USD",
        accession_number="0001234-26-000001",
        filed=date(2026, 2, 1),
        is_reported=True,
        source_type="sec",
    )
    base.update(over)
    fact = FinancialFact(**base)
    db.add(fact)
    db.commit()
    return fact


def test_unknown_ticker_is_404_on_both_endpoints(env):
    client, _ = env
    assert client.get("/api/companies/NOPE/own-consensus").status_code == 404
    res = client.get("/api/companies/NOPE/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 404


def test_fact_link_without_any_fact_is_404(env):
    client, _ = env
    res = client.get("/api/companies/ACME/fact-source-link?metric=net_margin&period=2025-12-31:FY")
    assert res.status_code == 404
    assert res.json()["detail"] == "Sin esa cifra guardada"


def test_fact_link_shared_fact_without_sec_filing_gives_reason(env, monkeypatch):
    client, _ = env
    import app.services.shared_public_fundamentals as spf

    fake = SimpleNamespace(
        value=Decimal("1000"), accession_number=None, filed=None, is_reported=True, source_url=None
    )
    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [fake])
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 200
    body = res.json()
    assert body["value"] == 1000.0
    assert body["calc_type"] == "reported"
    assert body["anchor"] is None
    # Sin accession no hay anclaje iXBRL posible y el motivo es exacto.
    assert body["reason"] == "sin filing de la SEC con el que anclar la cifra"


def test_fact_link_q4_derived_returns_formula(env, monkeypatch):
    client, _ = env
    import app.services.own_consensus as oc
    import app.services.sec_fact_anchor as sfa
    import app.services.shared_public_fundamentals as spf

    def fake_shared(db, company_id, **kwargs):
        # La reserva compartida del periodo exacto no tiene nada; la del
        # barrido por metrica si devuelve filas para derivar el 4T.
        if "period" in kwargs:
            return []
        return [
            SimpleNamespace(
                period="2025-12-31:FY",
                value=Decimal("1000"),
                filed=date(2026, 2, 1),
                source_url="https://x.test/doc",
                fiscal_year=2025,
            )
        ]

    monkeypatch.setattr(spf, "shared_public_facts", fake_shared)
    q4 = SimpleNamespace(
        derived=True, end=date(2025, 12, 31), value=250.0, url="https://x.test/doc",
        formula="FY2025 - 9M2025",
    )
    other = SimpleNamespace(
        derived=True, end=date(2024, 12, 31), value=999.0, url="https://x.test/old",
        formula="FY2024 - 9M2024",
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"a": other, "b": q4})
    captured = {}

    def fake_link(**kw):
        captured.update(kw)
        return {"anchor": None, "formula": kw.get("derived_formula")}

    monkeypatch.setattr(sfa, "source_link", fake_link)
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 200
    body = res.json()
    # Se elige la derivada cuyo cierre coincide con el periodo pedido.
    assert body["value"] == 250.0
    assert body["formula"] == "FY2025 - 9M2025"
    assert captured["derived_formula"] == "FY2025 - 9M2025"
    assert captured["doc_url"] == "https://x.test/doc"


def test_fact_link_q4_prefiere_derivada_al_fy_con_mismo_cierre(env, monkeypatch):
    client, _ = env
    import app.services.own_consensus as oc
    import app.services.sec_fact_anchor as sfa
    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [
        SimpleNamespace(
            period="2025-12-31:FY", value=Decimal("1000"), filed=date(2026, 2, 1),
            source_url="https://x.test/doc", fiscal_year=2025,
        )
    ] if "period" not in k else [])
    # El FY (no derivado) cierra el mismo dia que el 4T y entra primero en el
    # diccionario: sin el filtro ``a.derived and`` se devolveria el ano como 4T.
    fy = SimpleNamespace(
        derived=False, end=date(2025, 12, 31), value=1000.0, url="https://x.test/fy",
        formula=None,
    )
    q4 = SimpleNamespace(
        derived=True, end=date(2025, 12, 31), value=250.0, url="https://x.test/doc",
        formula="FY2025 - 9M2025",
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"fy2025": fy, "q4_2025": q4})
    captured = {}

    def fake_link(**kw):
        captured.update(kw)
        return {"anchor": None, "formula": kw.get("derived_formula")}

    monkeypatch.setattr(sfa, "source_link", fake_link)
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 200
    body = res.json()
    assert body["value"] == 250.0
    assert body["formula"] == "FY2025 - 9M2025"
    assert captured["derived_formula"] == "FY2025 - 9M2025"
    assert captured["doc_url"] == "https://x.test/doc"


def test_fact_link_q4_sin_derivada_aunque_el_fy_cierre_ese_dia_es_404(env, monkeypatch):
    client, _ = env
    import app.services.own_consensus as oc
    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [
        SimpleNamespace(
            period="2025-12-31:FY", value=Decimal("1000"), filed=date(2026, 2, 1),
            source_url="https://x.test/doc", fiscal_year=2025,
        )
    ] if "period" not in k else [])
    # Solo esta el FY (no derivado) con cierre en la fecha pedida: no se puede
    # dar el ano como si fuera el 4T.
    fy = SimpleNamespace(
        derived=False, end=date(2025, 12, 31), value=1000.0, url="https://x.test/fy",
        formula=None,
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"fy2025": fy})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 404


def test_filing_document_finds_primary_and_handles_missing(monkeypatch):
    import app.services.connectors.form4 as form4

    def fake_get(url, _):
        if url.endswith("-index.htm"):
            return (
                '<a href="/ix?doc=/Archives/edgar/data/123456/0001/acme-10k.htm">acme-10k.htm</a></td>\n'
                '<td scope="row">10-K</td>'
            )
        return "<html>documento</html>"

    monkeypatch.setattr(form4, "_get_text", fake_get)
    url, html = estimates_route._filing_document("123456", "0001234-26-000011")
    # Solo vale el enlace del documento principal (10-K/10-Q/...), no otro adjunto.
    assert url == "https://www.sec.gov/Archives/edgar/data/123456/0001/acme-10k.htm"
    assert html == "<html>documento</html>"

    monkeypatch.setattr(form4, "_get_text", lambda url, _: "sin enlaces")
    assert estimates_route._filing_document("123456", "0001234-26-000012") == (None, None)


def test_fact_link_anchor_none_adds_reason(env, monkeypatch):
    client, db = env
    _seed_fact(db)
    import app.services.sec_fact_anchor as sfa

    monkeypatch.setattr(
        estimates_route, "_filing_document", lambda cik, acc: ("https://x.test/doc", "<html>")
    )
    monkeypatch.setattr(sfa, "source_link", lambda **kw: {"anchor": None})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 200
    body = res.json()
    assert body["accession"] == "0001234-26-000001"
    assert body["filed"] == "2026-02-01"
    assert (
        body["reason"]
        == "la cifra no aparece etiquetada con ese periodo y valor en el documento principal"
    )


def test_fact_link_sec_document_error_keeps_filing_link(env, monkeypatch):
    client, db = env
    _seed_fact(db)
    import app.services.sec_fact_anchor as sfa

    def boom(cik, acc):
        raise RuntimeError("sec caido")

    monkeypatch.setattr(estimates_route, "_filing_document", boom)
    monkeypatch.setattr(sfa, "source_link", lambda **kw: {"anchor": None, "url": kw["doc_url"]})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 200
    body = res.json()
    assert body["reason"] == "documento de la SEC no disponible (RuntimeError)"


def test_fact_link_q4_derives_from_own_rows_without_shared(env, monkeypatch):
    client, db = env
    # Hay hechos propios de la metrica (otro periodo): el barrido no usa la reserva.
    _seed_fact(db, period="2024-12-31:FY", accession_number=None)
    import app.services.own_consensus as oc
    import app.services.sec_fact_anchor as sfa

    calls = []

    def fake_shared(db, company_id, **kwargs):
        calls.append(kwargs)
        return []

    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", fake_shared)
    q4 = SimpleNamespace(
        derived=True, end=date(2025, 12, 31), value=250.0, url="https://x.test/doc",
        formula="FY2025 - 9M2025",
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"b": q4})
    monkeypatch.setattr(sfa, "source_link", lambda **kw: {"anchor": None})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 200
    assert res.json()["value"] == 250.0
    # La reserva compartida solo se consulto para el periodo exacto, no para el barrido.
    assert all("period" in c for c in calls)


def test_fact_link_q4_without_matching_derived_is_404(env, monkeypatch):
    client, _ = env
    import app.services.own_consensus as oc
    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [])
    # Ninguna derivada cierra en el periodo pedido.
    other = SimpleNamespace(
        derived=True, end=date(2024, 12, 31), value=999.0, url="https://x.test/old",
        formula="FY2024 - 9M2024",
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"a": other})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 404
    assert res.json()["detail"] == "Sin esa cifra guardada"


def _second_company(db):
    other = Company(
        id=2,
        ticker="OTRA",
        name="Otra Corp",
        exchange="NYSE",
        currency="USD",
        cik="999",
        sector="Tech",
        industry="Software",
        company_type="mature",
        valuation_model="standard_dcf",
        factor_tags=[],
    )
    db.add(other)
    db.commit()
    return other


def test_fact_link_never_reads_another_companys_fact(env):
    client, db = env
    _second_company(db)
    _seed_fact(db, company_id=2, value=Decimal("777"))
    # ACME no tiene la cifra; la de OTRA no puede salir por la ruta de ACME.
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 404


def test_fact_link_q4_never_derives_from_another_companys_rows(env, monkeypatch):
    client, db = env
    _second_company(db)
    _seed_fact(db, company_id=2, period="2025-12-31:FY")
    import app.services.own_consensus as oc
    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [])
    seen = {}

    def fake_actuals(rows, metric):
        seen["rows"] = list(rows)
        return {}

    monkeypatch.setattr(oc, "actuals_from_facts", fake_actuals)
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:Q4")
    assert res.status_code == 404
    # El barrido por metrica solo miro filas de ACME (ninguna).
    assert seen["rows"] == []


def test_fact_link_q4_operating_income_is_additive_too(env, monkeypatch):
    client, _ = env
    import app.services.own_consensus as oc
    import app.services.sec_fact_anchor as sfa
    import app.services.shared_public_fundamentals as spf

    monkeypatch.setattr(spf, "shared_public_facts", lambda *a, **k: [])
    q4 = SimpleNamespace(
        derived=True, end=date(2025, 12, 31), value=88.0, url="https://x.test/doc",
        formula="FY2025 - 9M2025",
    )
    monkeypatch.setattr(oc, "actuals_from_facts", lambda rows, metric: {"b": q4})
    monkeypatch.setattr(sfa, "source_link", lambda **kw: {"anchor": None})
    res = client.get(
        "/api/companies/ACME/fact-source-link?metric=operating_income&period=2025-12-31:Q4"
    )
    assert res.status_code == 200
    assert res.json()["value"] == 88.0


def _patch_consensus(monkeypatch, cases):
    import app.services.estimate_accuracy as ea
    import app.services.own_consensus as oc

    seen = {}

    def fake_accuracy(db, company, tenant):
        seen["tenant"] = tenant
        return {"version": 1, "by_source": {}, "cases": cases, "measured_errors": {}}

    monkeypatch.setattr(ea, "company_accuracy", fake_accuracy)
    monkeypatch.setattr(
        oc, "build_company_consensus", lambda db, company, tenant, measured_errors: {"cells": []}
    )
    return seen


def test_own_consensus_uses_int_tenant_and_zero_otherwise(env, monkeypatch):
    client, db = env
    seen = _patch_consensus(monkeypatch, [])
    db.info["tenant_id"] = 5
    assert client.get("/api/companies/ACME/own-consensus").status_code == 200
    assert seen["tenant"] == 5
    db.info["tenant_id"] = "5"
    assert client.get("/api/companies/ACME/own-consensus").status_code == 200
    assert seen["tenant"] == 0


def test_own_consensus_keeps_only_last_60_cases(env, monkeypatch):
    client, _ = env
    _patch_consensus(monkeypatch, list(range(70)))
    body = client.get("/api/companies/ACME/own-consensus").json()
    # Se devuelven los 60 mas recientes, no los 60 primeros.
    assert body["accuracy"]["cases"] == list(range(10, 70))


def test_fact_link_derived_fact_says_derived(env):
    client, db = env
    _seed_fact(db, accession_number=None, is_reported=False)
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    body = res.json()
    assert body["calc_type"] == "derived"


def test_fact_link_non_numeric_cik_cannot_anchor(env):
    client, db = env
    _seed_fact(db)  # con accession
    db.query(Company).filter_by(id=1).update({"cik": "ABC"})
    db.commit()
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    body = res.json()
    assert body["reason"] == "sin filing de la SEC con el que anclar la cifra"
    assert body["anchor"] is None


def test_filing_document_receives_cik_without_leading_zeros(env, monkeypatch):
    client, db = env
    _seed_fact(db)  # company cik 0000123456
    import app.services.sec_fact_anchor as sfa

    seen = {}
    monkeypatch.setattr(
        estimates_route,
        "_filing_document",
        lambda cik, acc: seen.setdefault("cik", cik) or (None, None),
    )
    monkeypatch.setattr(sfa, "source_link", lambda **kw: {"anchor": None})
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 200
    # Los ceros a la izquierda se quitan: EDGAR usa el entero.
    assert seen["cik"] == "123456"


def test_fact_link_falls_back_to_source_url_when_no_doc(env, monkeypatch):
    client, db = env
    _seed_fact(db)
    import app.services.sec_fact_anchor as sfa

    monkeypatch.setattr(
        FinancialFact, "source_url", property(lambda self: "https://src.test/filing")
    )
    monkeypatch.setattr(estimates_route, "_filing_document", lambda cik, acc: (None, None))
    seen = {}

    def fake_link(**kw):
        seen.update(kw)
        return {"anchor": None}

    monkeypatch.setattr(sfa, "source_link", fake_link)
    res = client.get("/api/companies/ACME/fact-source-link?metric=revenue&period=2025-12-31:FY")
    assert res.status_code == 200
    # Sin documento principal, el enlace es la fuente guardada.
    assert seen["doc_url"] == "https://src.test/filing"
