"""Ingesta OIR CNMV: fixture grabado, dedup por nº de registro, fail-closed."""

from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.models.entities import Base, Company, NewsEvent, Tenant
from app.services.cnmv_oir_ingestion import evidence_identity, ingest_cnmv_oir
from app.services.connectors.cnmv import parse_oir_results

FIXTURE = Path(__file__).parent / "fixtures" / "cnmv_oir_results.html"


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(id=1, external_id="a"))
        session.add(
            Company(
                id=1, ticker="VIS", name="VISCOFAN", exchange="BME",
                company_type="compounders", valuation_model="dcf",
                isin="ES0184262212",
            )
        )
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def _filings():
    return parse_oir_results(FIXTURE.read_text(encoding="utf-8"))


def test_flag_encendido_por_defecto(monkeypatch):
    monkeypatch.delenv("CNMV_OIR_INGESTION_ENABLED", raising=False)
    assert Settings(_env_file=None).cnmv_oir_ingestion_enabled is True


def test_ingesta_fixture_solo_emisor_revisado_con_cita_exacta(db):
    result = ingest_cnmv_oir(db, 1, filings=_filings())
    # Los tres están en la tabla revisada, pero solo VISCOFAN tiene
    # compañía en la BD del test: los otros no se inventan.
    assert result["received"] == 3
    assert result["saved"] == 1
    assert result["skipped_unknown_company"] == 2
    row = db.scalar(select(NewsEvent))
    assert row.company_id == 1
    assert row.source == "CNMV"
    assert row.event_type == "cnmv_oir"
    assert row.title == "Ejecución programa de recompra de 14 a 18 de septiembre"
    assert row.url.startswith("https://www.cnmv.es/webservices/verdocumento/")
    assert row.dedup_key == "cnmv:A31065501:42848"
    assert "Nº de registro 42848" in row.summary
    assert "gratuita en cnmv.es" in row.summary
    meta = row.metadata_
    assert meta["connector"] == "cnmv"
    assert meta["date_source"] == "source"
    assert meta["provenance"] == "OFICIAL"
    assert meta["registration_number"] == "42848"
    assert meta["category"].startswith("Programas de recompra")
    # Sin señal inventada: materialidad/dirección desconocidas.
    assert row.materiality_score == 0
    assert row.impact_direction == "neutral"
    assert row.affected_thesis is False


def test_reingesta_idempotente(db):
    ingest_cnmv_oir(db, 1, filings=_filings())
    again = ingest_cnmv_oir(db, 1, filings=_filings())
    assert again["saved"] == 0
    assert again["skipped_known"] == 1
    assert len(db.scalars(select(NewsEvent)).all()) == 1


def test_sin_numero_de_registro_o_url_oficial_no_entra(db):
    filings = _filings()
    sin_registro = {**filings[0], "registration_number": None}
    url_ajena = {**filings[0], "document_url": "https://example.com/doc.pdf"}
    assert evidence_identity(sin_registro) is None
    assert evidence_identity(url_ajena) is None
    result = ingest_cnmv_oir(db, 1, filings=[sin_registro, url_ajena])
    assert result["saved"] == 0
    assert result["skipped_no_identity"] == 2
    assert db.scalars(select(NewsEvent)).all() == []


def test_emisor_revisado_sin_compania_no_se_inventa(db):
    filings = [{**_filings()[0], "nif": "A-39000013", "registration_number": "99999"}]
    result = ingest_cnmv_oir(db, 1, filings=filings)  # Santander, sin Company
    assert result["saved"] == 0
    assert result["skipped_unknown_company"] == 1
