"""_matching_metric_names: nombres de metrica del tenant que casan con el FTS.

PostgreSQL + financial_facts usa un barrido perezoso (una sonda por metrica)
en vez de un DISTINCT que evaluaba to_tsvector fila a fila sobre todo el tenant.
El resultado tiene que ser EXACTAMENTE el del DISTINCT y no cruzar tenants.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import CalculatedMetric, FinancialFact
from app.services.universal_search_service import UniversalSearchService


def _fts_contains(statement, column, query, db_):
    """FTS de sqlite para el test: subcadena (el predicado real es de PG)."""
    return statement.where(column.contains(query))


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(UniversalSearchService, "_fts", staticmethod(_fts_contains))
    with Session(engine) as session:
        yield session


def _fact(tenant: int, metric: str, n: int) -> FinancialFact:
    return FinancialFact(
        tenant_id=tenant, company_id=1, metric=metric, value=Decimal("1"), unit="x",
        period=f"FY{n}", fiscal_year=2000 + n, source_type="sec_filing",
        confidence=Decimal("0.9"),
    )


def _seed(db: Session) -> None:
    db.info.pop("tenant_id", None)
    n = 0
    for tenant, names in (
        (1, ("revenue_growth", "revenue_growth", "gross_margin", "roic")),
        (2, ("revenue_growth_otro", "zeta_otro_tenant", "aaa_otro_tenant")),
    ):
        for name in names:
            n += 1
            db.add(_fact(tenant, name, n))
    db.commit()


def _statements(engine) -> list[str]:
    seen: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    return seen


def _as_postgres(db: Session, monkeypatch) -> None:
    monkeypatch.setattr(db.get_bind().dialect, "name", "postgresql")


def test_pg_barrido_perezoso_mismo_conjunto_que_el_distinct(db, monkeypatch):
    _seed(db)
    svc = UniversalSearchService()
    db.info["tenant_id"] = 1
    expected = {
        query: sorted(set(svc._matching_metric_names(db, FinancialFact, query)))
        for query in ("revenue", "margin", "roic", "zzz", "")
    }
    _as_postgres(db, monkeypatch)
    for query, names in expected.items():
        assert sorted(svc._matching_metric_names(db, FinancialFact, query)) == names
    assert expected["revenue"] == ["revenue_growth"]
    assert expected["zzz"] == []
    assert expected[""] == ["gross_margin", "revenue_growth", "roic"]


def test_pg_barrido_no_cruza_tenants_ni_en_la_semilla_ni_en_las_sondas(db, monkeypatch):
    _seed(db)
    _as_postgres(db, monkeypatch)
    svc = UniversalSearchService()
    # tenant 2 intercala nombres menores ("aaa") y mayores ("zeta") que los de 1.
    for tenant, expected in (
        (1, ["gross_margin", "revenue_growth", "roic"]),
        (2, ["aaa_otro_tenant", "revenue_growth_otro", "zeta_otro_tenant"]),
        (3, []),
    ):
        db.info["tenant_id"] = tenant
        assert sorted(svc._matching_metric_names(db, FinancialFact, "")) == expected


def test_pg_una_sonda_por_metrica_sin_distinct_ni_barrido_de_filas(db, monkeypatch):
    _seed(db)
    db.info["tenant_id"] = 1
    _as_postgres(db, monkeypatch)
    statements = _statements(db.get_bind())
    UniversalSearchService()._matching_metric_names(db, FinancialFact, "revenue")
    (sql,) = [s for s in statements if "financial_facts" in s]
    assert "WITH RECURSIVE" in sql
    assert "DISTINCT" not in sql.upper()
    assert sql.count("tenant_id = ?") == 2  # semilla y sonda
    assert sql.count("ORDER BY") == 2 and sql.count("LIMIT") == 2
    # El FTS cuelga de la salida del recorrido, no de la tabla de hechos.
    assert "metric_walk.metric" in sql


def test_pg_sql_compilado_cumple_el_patron_del_screener():
    """El SQL de PG compilado: CTE recursiva, anclaje parentizado (LIMIT 1 antes
    de UNION ALL exige subconsulta) y FTS solo sobre los nombres distintos."""
    class FakeBind:
        class dialect:  # noqa: N801
            name = "postgresql"

    class FakeDb:
        bind = FakeBind()
        info = {"tenant_id": 7}

        def __init__(self):
            self.statements = []

        def execute(self, statement):
            self.statements.append(statement)

            class Result:
                @staticmethod
                def all():
                    return []

            return Result()

    fake = FakeDb()
    UniversalSearchService()._matching_metric_names(fake, FinancialFact, "microsoft")  # type: ignore[arg-type]
    (statement,) = fake.statements
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "WITH RECURSIVE metric_walk" in sql
    assert "FROM (SELECT financial_facts.metric AS metric" in sql
    assert "UNION ALL" in sql
    assert "websearch_to_tsquery" in sql and "to_tsvector" in sql
    # to_tsvector solo en el SELECT final, jamas sobre financial_facts.
    head, _, tail = sql.partition("SELECT metric_walk.metric")
    assert "to_tsvector" not in head
    assert "to_tsvector" in tail


def test_sin_contexto_de_tenant_conserva_la_consulta_distinct(db, monkeypatch):
    _seed(db)
    db.info.pop("tenant_id", None)
    _as_postgres(db, monkeypatch)
    statements = _statements(db.get_bind())
    names = UniversalSearchService()._matching_metric_names(db, FinancialFact, "revenue")
    assert sorted(names) == ["revenue_growth", "revenue_growth_otro"]
    (sql,) = [s for s in statements if "financial_facts" in s]
    assert "DISTINCT" in sql.upper() and "RECURSIVE" not in sql.upper()


def test_fuera_de_postgres_conserva_la_consulta_distinct(db):
    _seed(db)
    db.info["tenant_id"] = 1
    statements = _statements(db.get_bind())
    names = UniversalSearchService()._matching_metric_names(db, FinancialFact, "revenue")
    assert names == ["revenue_growth"]
    (sql,) = [s for s in statements if "financial_facts" in s]
    assert "DISTINCT" in sql.upper() and "RECURSIVE" not in sql.upper()


def test_calculated_metrics_pg_recorrido_sin_filtrar_por_status(db, monkeypatch):
    db.info.pop("tenant_id", None)
    for status, metric in (("ok", "roic_calc"), ("error", "solo_en_error")):
        db.add(CalculatedMetric(
            tenant_id=1, company_id=1, metric=metric, value=1, status=status,
            period=f"p-{metric}", definition_version="1", formula="1", unit="x",
        ))
    db.commit()
    db.info["tenant_id"] = 1
    _as_postgres(db, monkeypatch)
    statements = _statements(db.get_bind())
    names = UniversalSearchService()._matching_metric_names(db, CalculatedMetric, "")
    # Sin filtrar por status: un nombre solo presente en filas no-ok sigue siendo candidato.
    assert sorted(names) == ["roic_calc", "solo_en_error"]
    (sql,) = [s for s in statements if "calculated_metrics" in s]
    # A22: mismo recorrido perezoso que financial_facts (37,7 s el DISTINCT
    # en produccion); el FTS cuelga de los nombres distintos, no de la tabla.
    assert "WITH RECURSIVE" in sql
    assert "DISTINCT" not in sql.upper()
    assert "status" not in sql


def test_metric_candidates_usa_los_nombres_y_acota_el_join(db, monkeypatch):
    _seed(db)
    db.info["tenant_id"] = 1
    _as_postgres(db, monkeypatch)
    from app.models import Company

    db.add(Company(id=1, ticker="LAB", name="Lab", exchange="X", currency="USD", sector="s",
                   industry="i", company_type="standard", valuation_model="standard_dcf",
                   special_sources=[], special_risks=[], factor_tags=[]))
    db.commit()
    svc = UniversalSearchService()
    out = svc._metric_candidates(db, "roic", None, {"financial_fact"})
    assert [c.title.split()[1] for c in out] == ["roic"]
    assert svc._metric_candidates(db, "zzz", None, {"financial_fact"}) == []


def test_pg_el_recorrido_nunca_devuelve_el_null_de_cierre(db, monkeypatch):
    """La ultima sonda da NULL; aunque el FTS no filtre nada, no es un nombre."""
    _seed(db)
    db.info["tenant_id"] = 1
    _as_postgres(db, monkeypatch)
    monkeypatch.setattr(UniversalSearchService, "_fts", staticmethod(lambda st, col, q, d: st))
    names = UniversalSearchService()._matching_metric_names(db, FinancialFact, "cualquiera")
    assert names == ["gross_margin", "revenue_growth", "roic"]
