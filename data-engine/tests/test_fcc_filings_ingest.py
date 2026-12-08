"""Ingesta ECFS: parseo, idempotencia por dedupe_key y flag de decisión.

La fuente es la API oficial del ECFS (sin clave). Los tests usan un cliente
falso inyectado; nunca tocan la red.
"""

import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base
from app.models.fcc_filing import FccFiling
from app.services.fcc_filings_ingest import (
    TICKER_FILER_MAP,
    _dedupe_key,
    _is_decision_type,
    _parse_date,
    sync_tenant_filings,
)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class _FakeClient:
    """Cliente httpx falso: devuelve el payload dado y guarda los params."""

    def __init__(self, payload):
        self._payload = payload
        self.params_seen = []

    async def get(self, url, params=None):
        self.params_seen.append(params or {})
        return _FakeResponse(self._payload)


_SAMPLE = {
    "filing": [
        {
            "id_submission": "1112590001",
            "date_received": "2026-11-25T00:00:00.000Z",
            "submissiontype": {"description": "COMMENT"},
            "proceedings": [{"name": "25-306"}],
            "filers": [{"name": "AST & Science, LLC"}],
            "documents": [{"description": "Comentarios sobre la norma"}],
        },
        {
            "id_submission": "1132300002",
            "date_received": "2026-11-19T00:00:00.000Z",
            "submissiontype": {"description": "ORDER"},
            "proceedings": [{"name": "26-197"}],
            "filers": [{"name": "AST & Science, LLC"}],
        },
        {"id_submission": "", "date_received": None},  # sin id: se descarta
        "fila-rota",  # no dict: se descarta
    ]
}


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def test_ingesta_crea_filas(db):
    client = _FakeClient(_SAMPLE)
    summary = asyncio.run(sync_tenant_filings(db, 1, client))
    db.commit()
    info = summary["por_ticker"]["ASTS"]
    assert info["nuevas"] == 2
    assert info["total"] == 2
    assert info["ultimo_documento"] == "2026-11-25"
    rows = db.scalars(select(FccFiling).order_by(FccFiling.submission_id)).all()
    assert len(rows) == 2
    order = next(r for r in rows if r.submission_id == "1132300002")
    assert order.is_decision is True
    comment = next(r for r in rows if r.submission_id == "1112590001")
    assert comment.is_decision is False
    assert comment.filing_type == "COMMENT"
    assert comment.proceeding == "25-306"
    assert comment.title == "Comentarios sobre la norma"
    assert comment.url == "https://www.fcc.gov/ecfs/filing/1112590001"


def test_ingesta_idempotente(db):
    client = _FakeClient(_SAMPLE)
    asyncio.run(sync_tenant_filings(db, 1, client))
    db.commit()
    summary = asyncio.run(sync_tenant_filings(db, 1, client))
    db.commit()
    assert summary["por_ticker"]["ASTS"]["nuevas"] == 0
    total = db.scalar(select(func.count(FccFiling.id)).where(FccFiling.tenant_id == 1))
    assert total == 2


def test_consulta_incremental_usa_fecha(db):
    _seed(db)
    client = _FakeClient({"filing": []})
    asyncio.run(sync_tenant_filings(db, 1, client))
    assert "2026-11-25" in client.params_seen[0]["q"]


def test_primera_pasada_sin_filtro_fecha(db):
    client = _FakeClient({"filing": []})
    asyncio.run(sync_tenant_filings(db, 1, client))
    assert "date_disseminated" not in client.params_seen[0]["q"]


def test_tenant_aislado_en_dedupe(db):
    client = _FakeClient(_SAMPLE)
    asyncio.run(sync_tenant_filings(db, 1, client))
    db.commit()
    db.info["tenant_id"] = 2
    asyncio.run(sync_tenant_filings(db, 2, client))
    db.commit()
    # Las SELECT se acotan al tenant de la sesión (aislamiento por diseño):
    # se cuenta cada tenant con la sesión apuntando a él.
    t2 = db.scalar(select(func.count(FccFiling.id)).where(FccFiling.tenant_id == 2))
    db.info["tenant_id"] = 1
    t1 = db.scalar(select(func.count(FccFiling.id)).where(FccFiling.tenant_id == 1))
    assert t1 == 2 and t2 == 2


def _seed(db):
    db.add(
        FccFiling(
            tenant_id=1,
            ticker="ASTS",
            source="ecfs",
            submission_id="999",
            filing_type="COMMENT",
            date_received=datetime(2026, 11, 25, tzinfo=UTC),
            is_decision=False,
            raw={},
            dedupe_key=_dedupe_key(1, "ecfs", "999"),
        )
    )
    db.commit()


def test_decision_flags():
    assert _is_decision_type("ORDER") is True
    assert _is_decision_type("Order & authorization") is True
    assert _is_decision_type("COMMISSION DECISION") is True
    assert _is_decision_type("COMMENT") is False
    assert _is_decision_type(None) is False
    assert _is_decision_type("PETITION") is False


def test_parse_date():
    assert _parse_date("2026-11-25T00:00:00.000Z") == datetime(2026, 11, 25, tzinfo=UTC)
    assert _parse_date("2026-11-25") == datetime(2026, 11, 25, tzinfo=UTC)
    assert _parse_date(None) is None
    assert _parse_date("no-es-fecha") is None


def test_solo_tickers_mapeados(db):
    assert set(TICKER_FILER_MAP) == {"ASTS"}
    assert TICKER_FILER_MAP["ASTS"] == "AST & Science, LLC"
