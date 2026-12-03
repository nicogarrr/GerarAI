"""Bordes de shared_public_fundamentals: early returns, ranking y filtrado."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.entities import (
    CalculatedMetric,
    Company,
    Document,
    FinancialFact,
    FinancialStatement,
    Tenant,
)
from app.services.shared_public_fundamentals import (
    _filter_private_calculated_metrics,
    _timestamp_score,
    companies_with_own_rows,
    resolved_snapshot_counts,
    select_donor_tenants_for_facts_batch,
    shared_public_calculated_metrics,
    shared_public_filing_has_text,
    shared_public_sec_documents,
    shared_public_statements,
    tenant_has_company_rows,
)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = SessionLocal()
    session.add_all(
        [
            Tenant(id=1, external_id="t1", name="T1", status="active", metadata_={}),
            Tenant(id=2, external_id="t2", name="T2", status="active", metadata_={}),
            Tenant(id=3, external_id="t3", name="T3", status="active", metadata_={}),
        ]
    )
    for i in range(1, 5):
        session.add(
            Company(
                id=i,
                ticker=f"C{i}",
                name=f"Corp {i}",
                exchange="NASDAQ",
                currency="USD",
                cik=f"000012345{i}",
                sector="Technology",
                industry="Software",
                company_type="mature",
                valuation_model="standard_dcf",
                factor_tags=[],
            )
        )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _fact(tenant_id, company_id, metric="revenue", value="100", source_type="SEC", **kw):
    return FinancialFact(
        tenant_id=tenant_id,
        company_id=company_id,
        metric=metric,
        value=Decimal(value),
        unit="USD",
        period="2025-12-31:FY",
        fiscal_year=2025,
        fiscal_quarter="FY",
        source_type=source_type,
        is_reported=True,
        filed=date(2026, 2, 15),
        **kw,
    )


def test_timestamp_score_acepta_datetime_y_str_y_descarta_lo_demas():
    aware = datetime(2026, 1, 1, 12, tzinfo=UTC)
    naive = datetime(2026, 1, 1, 12)
    # datetime con y sin tz: el naive se trata como UTC y da el mismo valor.
    assert _timestamp_score(aware) == aware.timestamp()
    assert _timestamp_score(naive) == aware.timestamp()
    # str ISO con y sin tz.
    assert _timestamp_score("2026-01-01T12:00:00+00:00") == aware.timestamp()
    assert _timestamp_score("2026-01-01T12:00:00") == aware.timestamp()
    # str que no es fecha y tipos ajenos caen a 0.0.
    assert _timestamp_score("no-es-una-fecha") == 0.0
    assert _timestamp_score(123) == 0.0
    assert _timestamp_score(None) == 0.0


def test_tenant_has_company_rows_sin_tenant_activo_es_false(db):
    db.add(_fact(1, 1))
    db.commit()
    # Sin tenant en la sesion ni por parametro no hay "propio" que contar.
    assert tenant_has_company_rows(db, FinancialFact, 1) is False
    # Por parametro si se puede contestar.
    assert tenant_has_company_rows(db, FinancialFact, 1, tenant_id=1) is True
    assert tenant_has_company_rows(db, FinancialFact, 1, tenant_id=2) is False


def test_companies_with_own_rows_bordes(db):
    db.add(_fact(1, 1))
    db.add(_fact(1, 2))
    db.commit()
    # Sin tenant activo: conjunto vacio.
    assert companies_with_own_rows(db, FinancialFact, [1, 2]) == set()
    db.info["tenant_id"] = 1
    # Lista vacia: conjunto vacio.
    assert companies_with_own_rows(db, FinancialFact, []) == set()
    # Solo las empresas con filas propias.
    assert companies_with_own_rows(db, FinancialFact, [1, 2, 3]) == {1, 2}


def test_select_donor_tenants_batch_bordes_y_ranking(db):
    # Sin empresas o sin tenant actual: {}.
    assert select_donor_tenants_for_facts_batch(db, [], current_tenant_id=2) == {}
    assert select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=None) == {}
    # Empresa 1: dos donantes (t1 con 1 fila, t3 con 2); gana el mas rico.
    db.add(_fact(1, 1))
    db.add(_fact(3, 1, metric="revenue"))
    db.add(_fact(3, 1, metric="net_income"))
    # Empresa 2: un solo donante.
    db.add(_fact(1, 2))
    # Fila privada (manual) nunca es donante.
    db.add(_fact(1, 3, source_type="manual"))
    db.commit()
    donors = select_donor_tenants_for_facts_batch(db, [1, 2, 3], current_tenant_id=2)
    assert donors == {1: 3, 2: 1}


def test_shared_public_statements_bordes(db):
    # Sin tenant activo: [].
    assert shared_public_statements(db, 1) == []
    db.info["tenant_id"] = 2
    # Sin filas propias ni donante: [].
    assert shared_public_statements(db, 1) == []
    # Con fila propia: no se comparte nada.
    db.add(
        FinancialStatement(
            tenant_id=2,
            company_id=1,
            statement_type="income",
            period="2025-12-31:FY",
            source_id=999,
            facts={},
        )
    )
    db.commit()
    assert shared_public_statements(db, 1) == []


def test_filter_private_calculated_metrics(db):
    pub = _fact(1, 1)
    priv = _fact(1, 1, metric="net_income", source_type="manual")
    db.add_all([pub, priv])
    db.commit()

    def cm(trace, fact_ids):
        return CalculatedMetric(
            tenant_id=1,
            company_id=1,
            metric="roe",
            value=Decimal("1"),
            period="2025-12-31:FY",
            formula="x/y",
            source_fact_ids=fact_ids,
            calculation_trace=trace,
        )

    r_ok = cm({"inputs": {"net_income": {"source_type": "SEC"}}}, [pub.id])
    r_private_fact = cm({}, [priv.id])
    r_private_trace = cm({"inputs": {"equity": {"source_type": " Manual "}}}, [])
    r_ids_raros = cm({"inputs": None}, ["no-es-int", None, 1.5])
    out = _filter_private_calculated_metrics(db, [r_ok, r_private_fact, r_private_trace, r_ids_raros])
    # Sobrevive la que cita solo hechos publicos y la de ids no enteros (sin sospecha);
    # caen la que depende de un hecho privado y la de traza manual.
    assert out == [r_ok, r_ids_raros]
    # Sin ids sospechosos no hay consulta: todo se queda.
    assert _filter_private_calculated_metrics(db, [cm({}, [])]) != []


def test_shared_public_calculated_metrics_bordes(db):
    # Sin tenant activo: [].
    assert shared_public_calculated_metrics(db, 1) == []
    # Inserciones sin tenant en la sesion (el guard cross-tenant lo exige).
    for metric, value in [("roe", "0.2"), ("roa", "0.1")]:
        db.add(
            CalculatedMetric(
                tenant_id=3,
                company_id=1,
                metric=metric,
                value=Decimal(value),
                period="2025-12-31:FY",
                status="ok",
                formula="x/y",
            )
        )
    db.add(
        CalculatedMetric(
            tenant_id=2,
            company_id=2,
            metric="roe",
            value=Decimal("0.3"),
            period="2025-12-31:FY",
            status="ok",
            formula="x/y",
        )
    )
    db.add(
        CalculatedMetric(
            tenant_id=3,
            company_id=2,
            metric="roe",
            value=Decimal("0.9"),
            period="2025-12-31:FY",
            status="ok",
            formula="x/y",
        )
    )
    db.commit()
    db.info["tenant_id"] = 2
    # Con donante publico y sin filas propias: devuelve las del donante, con orden.
    rows = shared_public_calculated_metrics(db, 1, order_by=(CalculatedMetric.metric,))
    assert [r.metric for r in rows] == ["roa", "roe"]
    # Con fila propia no hay fallback: [] aunque el donante tenga filas.
    assert shared_public_calculated_metrics(db, 2) == []
    # Sin propias ni donante: [].
    assert shared_public_calculated_metrics(db, 3) == []


def test_resolved_snapshot_counts_bordes(db):
    # Lista vacia: {}.
    assert resolved_snapshot_counts(db, FinancialFact, []) == {}
    db.add(_fact(1, 1))
    db.add(_fact(1, 1, metric="net_income"))
    db.commit()
    # Sin tenant activo: conteo total agrupado (solo empresas con filas).
    assert resolved_snapshot_counts(db, FinancialFact, [1, 2]) == {1: 2}


def test_resolved_snapshot_counts_precedencia_y_donantes(db):
    # Inserciones antes de fijar el tenant de la sesion.
    # Empresa 1: propia (1 fila) + donantes; gana lo propio.
    db.add(_fact(2, 1))
    db.add(_fact(3, 1))
    # Empresa 2: sin propia; donante t3 con 2 filas gana a t1 con 1.
    db.add(_fact(1, 2))
    db.add(_fact(3, 2, metric="revenue"))
    db.add(_fact(3, 2, metric="net_income"))
    # Empresa 3: solo una fila manual del donante; el filtro publico la deja en 0.
    db.add(_fact(1, 3, source_type="manual"))
    # Empresa 4: fila sin tenant; no cuenta como donante.
    db.add(_fact(None, 4))
    db.commit()
    db.info["tenant_id"] = 2
    counts = resolved_snapshot_counts(
        db,
        FinancialFact,
        [1, 2, 3, 4],
        public_where=(FinancialFact.source_type == "SEC",),
    )
    assert counts == {1: 1, 2: 2, 3: 0, 4: 0}


def test_shared_public_sec_documents_bordes(db):
    # Sin tenant activo: [].
    assert shared_public_sec_documents(db, 1) == []
    db.info["tenant_id"] = 2
    # Sin propios ni donante: [].
    assert shared_public_sec_documents(db, 1) == []
    # Con filing SEC propio: no se comparte.
    db.add(
        Document(
            tenant_id=2,
            company_id=1,
            title="10-K propio",
            source_type="SEC",
            source_url="https://x.test/propio",
            published_at=datetime(2026, 3, 1, tzinfo=UTC),
        )
    )
    db.commit()
    assert shared_public_sec_documents(db, 1) == []


def test_shared_public_filing_has_text_bordes(db):
    # Sin tenant activo o sin url: False.
    assert shared_public_filing_has_text(db, 1, "https://x.test/a") is False
    db.info["tenant_id"] = 2
    assert shared_public_filing_has_text(db, 1, "") is False
