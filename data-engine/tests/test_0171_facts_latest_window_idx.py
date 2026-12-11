"""0171: indice (tenant_id, metric, company_id, fiscal_year DESC,
created_at DESC) en financial_facts para las ventanas ultimo-hecho.

- En SQLite (corre en todos los jobs): la migracion crea el indice con
  las columnas en orden, es reentrante, el downgrade lo quita, y las
  consultas REALES del funnel (_annual_fact_rows) y de Joyas
  (_latest_fcf_and_shares) devuelven lo mismo con y sin indice. El
  cambio de orden de las claves de particion de Joyas (company, metric)
  -> (metric, company) tambien se comprueba identico: las particiones
  son conjuntos y solo cambia el orden en que Postgres las sirve (el
  del indice 0171, sin ordenar el slice entero de la metrica).
- En el Postgres de CI (job 'Postgres migration round trip'): el indice
  existe tras migrar a head, es valido y listo, con las columnas en
  orden, y re-migrar desde 0170 no lo recrea (mismos OIDs).
"""

import importlib.util
import os
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import get_settings
from app.core.database import Base
from app.models import Company, FinancialFact, Tenant
from app.services.propicks_funnel_service import _annual_fact_rows
from app.services.propicks_gems_service import _latest_fcf_and_shares
from tests.test_0114_fk_ondelete import _scratch
from tests.test_alembic_chain import VERSIONS_DIR, _url_postgres_ci

INDEX = "ix_facts_tenant_metric_company_fy_created"
TABLE = "financial_facts"
COLUMNS = ["tenant_id", "metric", "company_id", "fiscal_year", "created_at"]
MIGRATION = VERSIONS_DIR / "0171_facts_latest_window_idx.py"

_METRICS = ["net_income", "revenue", "free_cash_flow", "shares_diluted", "total_equity"]

_ESTADO = (
    "select idx.relname, i.indisvalid, i.indisready, "
    "pg_get_indexdef(i.indexrelid) "
    "from pg_index i join pg_class idx on idx.oid = i.indexrelid "
    "join pg_class t on t.oid = i.indrelid "
    "join pg_namespace n on n.oid = t.relnamespace "
    "where n.nspname = current_schema() and idx.relname = :nombre"
)

_OIDS = (
    "select idx.relname, i.indexrelid "
    "from pg_index i join pg_class idx on idx.oid = i.indexrelid "
    "join pg_class t on t.oid = i.indrelid "
    "join pg_namespace n on n.oid = t.relnamespace "
    "where n.nspname = current_schema() and idx.relname = :nombre"
)


def _modulo_migracion():
    spec = importlib.util.spec_from_file_location("mig0171", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _db() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="facts-0171-test", name="Facts 0171 test")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return db


def _siembra(db: Session, tenant: Tenant) -> list[Company]:
    companies = []
    for i in range(40):
        c = Company(
            ticker=f"F{i:03d}", name=f"F{i:03d} Co", exchange="TEST",
            currency="USD", sector="Industrials", industry="Test",
            company_type="standard", valuation_model="standard_dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        db.add(c)
        companies.append(c)
    db.flush()
    base = datetime(2024, 1, 1)
    n = 0
    for c in companies:
        for m in _METRICS:
            for fy in range(2018, 2026):
                for rev in (0, 1):
                    db.add(FinancialFact(
                        tenant_id=tenant.id, company_id=c.id, metric=m,
                        value=Decimal(f"{1000 + fy + rev}.{n % 97}"),
                        unit="USD", period=f"FY{fy}", fiscal_year=fy,
                        fiscal_quarter="FY", source_type="sec_filing",
                        confidence=Decimal("0.95"),
                        created_at=base + timedelta(days=(fy - 2018) * 37 + rev * 3 + (n % 5)),
                    ))
                    n += 1
    db.flush()
    # Tenant 2 (mismo (empresa, metrica, FY), valor absurdo): el filtro de
    # tenant debe excluirlo. Sesion aparte con contexto del tenant 2.
    other = Session(db.get_bind())
    other.info["tenant_id"] = tenant.id + 1
    try:
        for c in companies[:10]:
            other.add(FinancialFact(
                tenant_id=tenant.id + 1, company_id=c.id, metric="net_income",
                value=Decimal("999999"), unit="USD", period="FY2025",
                fiscal_year=2025, fiscal_quarter="FY", source_type="sec_filing",
                confidence=Decimal("0.95"),
                created_at=base + timedelta(days=900),
            ))
        other.commit()
    finally:
        other.close()
    # FY NULL y trimestre Q1: fuera de las ventanas anuales.
    for c in companies[:5]:
        db.add(FinancialFact(
            tenant_id=tenant.id, company_id=c.id, metric="net_income",
            value=Decimal("424242"), unit="USD", period="FY2025",
            fiscal_year=None, fiscal_quarter="FY", source_type="sec_filing",
            confidence=Decimal("0.95"), created_at=base + timedelta(days=950),
        ))
        db.add(FinancialFact(
            tenant_id=tenant.id, company_id=c.id, metric="net_income",
            value=Decimal("434343"), unit="USD", period="2025Q1",
            fiscal_year=2025, fiscal_quarter="Q1", source_type="sec_filing",
            confidence=Decimal("0.95"), created_at=base + timedelta(days=951),
        ))
    db.commit()
    return companies


def _joyas_orden_particion_viejo(db: Session):
    """Replica de _latest_fcf_and_shares con PARTITION BY (company, metric)."""
    from sqlalchemy import func

    ranked = select(
        FinancialFact.company_id.label("cid"), FinancialFact.metric.label("metric"),
        FinancialFact.fiscal_year.label("fy"), FinancialFact.value.label("value"),
        FinancialFact.period.label("period"),
        func.row_number().over(
            partition_by=(FinancialFact.company_id, FinancialFact.metric),
            order_by=(FinancialFact.fiscal_year.desc(), FinancialFact.created_at.desc()),
        ).label("rn"),
    ).where(
        FinancialFact.metric.in_(["free_cash_flow", "shares_diluted"]),
        FinancialFact.fiscal_quarter.in_(["FY", ""]),
        FinancialFact.fiscal_year.isnot(None), FinancialFact.fiscal_year >= 2018,
        FinancialFact.tenant_id == 1,
    ).subquery()
    rows = db.execute(select(
        ranked.c.cid, ranked.c.metric, ranked.c.fy, ranked.c.value, ranked.c.period,
    ).where(ranked.c.rn == 1)).all()
    fcf: dict[int, tuple[int, float, str]] = {}
    sh: dict[int, tuple[int, float]] = {}
    for cid, metric, fy, value, period in rows:
        if metric == "free_cash_flow":
            fcf.setdefault(cid, (fy, float(value), period))
        else:
            sh.setdefault(cid, (fy, float(value)))
    return {
        cid: (f[1], sh[cid][1], f[2])
        for cid, f in fcf.items()
        if cid in sh and sh[cid][1] > 0 and sh[cid][0] == f[0]
    }


def _consultas(db: Session):
    return (
        _annual_fact_rows(db, "net_income", recent=5),
        _annual_fact_rows(db, "revenue"),
        _latest_fcf_and_shares(db, 2018),
    )


def test_0171_migracion_crea_indice_y_consultas_identicas_en_sqlite():
    module = _modulo_migracion()
    assert module.revision == "0171_facts_latest_window_idx"
    assert module.down_revision == "0170_cripto_paper_trades"
    with _db() as db:
        tenant = db.scalars(select(Tenant)).one()
        _siembra(db, tenant)
        engine = db.get_bind()
        with engine.begin() as conn:
            # create_all ya creo el indice desde el modelo: se quita para
            # simular el estado pre-0171 y que lo cree la migracion.
            conn.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))
        assert INDEX not in {
            i["name"] for i in sa.inspect(engine).get_indexes(TABLE)
        }

        antes = _consultas(db)
        assert _joyas_orden_particion_viejo(db) == antes[2]

        with engine.connect() as conn:
            module.op = Operations(MigrationContext.configure(conn))
            module.upgrade()
            module.upgrade()  # reentrante
        indices = {
            i["name"]: i
            for i in sa.inspect(engine).get_indexes(TABLE)
        }
        assert INDEX in indices
        assert indices[INDEX]["column_names"] == COLUMNS

        despues = _consultas(db)
        assert _joyas_orden_particion_viejo(db) == despues[2]
        assert antes == despues, "el indice cambio los resultados"

        # La ventana de Joyas se sirve en orden de indice, sin temp b-tree.
        from sqlalchemy import func

        ranked = select(
            FinancialFact.company_id.label("cid"),
            FinancialFact.metric.label("metric"),
            FinancialFact.fiscal_year.label("fy"),
            FinancialFact.value.label("value"),
            FinancialFact.period.label("period"),
            func.row_number().over(
                partition_by=(FinancialFact.metric, FinancialFact.company_id),
                order_by=(FinancialFact.fiscal_year.desc(), FinancialFact.created_at.desc()),
            ).label("rn"),
        ).where(
            FinancialFact.metric.in_(["free_cash_flow", "shares_diluted"]),
            FinancialFact.fiscal_quarter.in_(["FY", ""]),
            FinancialFact.fiscal_year.isnot(None), FinancialFact.fiscal_year >= 2018,
            FinancialFact.tenant_id == 1,
        ).subquery()
        q = select(ranked.c.cid, ranked.c.metric, ranked.c.fy, ranked.c.value,
                   ranked.c.period).where(ranked.c.rn == 1)
        sql = str(q.compile(engine, compile_kwargs={"literal_binds": True}))
        plan = "\n".join(
            row[3] for row in db.execute(text("EXPLAIN QUERY PLAN " + sql)).all()
        )
        assert INDEX in plan, plan
        assert "TEMP B-TREE" not in plan, plan

        with engine.connect() as conn:
            module.op = Operations(MigrationContext.configure(conn))
            module.downgrade()
        assert INDEX not in {
            i["name"] for i in sa.inspect(engine).get_indexes(TABLE)
        }
        with engine.connect() as conn:
            module.op = Operations(MigrationContext.configure(conn))
            module.upgrade()


def _alembic(scratch_url: str, fn, revision: str) -> None:
    anterior = os.environ.get("DATABASE_URL", "")
    os.environ["DATABASE_URL"] = scratch_url
    get_settings.cache_clear()
    try:
        cfg = Config(str(VERSIONS_DIR.parent.parent / "alembic.ini"))
        cfg.set_main_option("script_location", str(VERSIONS_DIR.parent))
        fn(cfg, revision)
    finally:
        if anterior:
            os.environ["DATABASE_URL"] = anterior
        else:
            os.environ.pop("DATABASE_URL", None)
        get_settings.cache_clear()


def test_0171_indice_valido_y_reentrante_en_ci_postgres():
    url = _url_postgres_ci()
    if not url:
        pytest.skip("solo corre en el job de CI con Postgres")

    scratch, scratch_url, admin = _scratch(url)
    engine = sa.create_engine(scratch_url)
    try:
        with engine.connect() as conn:
            estado = {
                r[0]: (r[1], r[2], r[3])
                for r in conn.execute(sa.text(_ESTADO), {"nombre": INDEX})
            }
        assert set(estado) == {INDEX}, estado
        valido, listo, definicion = estado[INDEX]
        assert valido and listo, estado
        for columna in ("tenant_id", "metric", "company_id", "fiscal_year", "created_at"):
            assert columna in definicion, definicion

        with engine.connect() as conn:
            oids_antes = dict(conn.execute(sa.text(_OIDS), {"nombre": INDEX}).all())
        assert set(oids_antes) == {INDEX}
        _alembic(scratch_url, command.stamp, "0170_cripto_paper_trades")
        _alembic(scratch_url, command.upgrade, "head")
        with engine.connect() as conn:
            oids_despues = dict(conn.execute(sa.text(_OIDS), {"nombre": INDEX}).all())
        assert oids_despues == oids_antes, "recreo un indice ya valido"
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{scratch}" WITH (FORCE)'))
