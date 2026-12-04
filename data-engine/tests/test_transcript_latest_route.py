"""GET /api/sources/transcripts/{ticker}/latest (llamada directa al handler).

Devuelve la ultima transcripcion del tenant con sus turnos de hablante ya
parseados y la fuente enlazable (misma neutralizacion que el resto de
fuentes: linkable_source_url). 404 si el ticker no existe o no tiene
transcripcion.
"""

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.sources import get_latest_transcript
from app.models import Company, Document, Transcript
from app.models.entities import Base


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as db:
        db.info["tenant_id"] = 1
        yield db
    engine.dispose()


def _seed_transcript(db, ticker: str) -> None:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="BME",
        company_type="bank",
        valuation_model="dividend",
    )
    db.add(company)
    db.flush()
    document = Document(
        company_id=company.id,
        title=f"{ticker} Q3 2026 earnings call",
        source_type="manual_transcript",
        source_url="https://ir.example.com/q3-2026-transcript",
        checksum=f"cs-{ticker}",
        tenant_id=1,
    )
    db.add(document)
    db.flush()
    db.add(
        Transcript(
            company_id=company.id,
            title=f"{ticker} Q3 2026 earnings call",
            period="2026-Q3",
            source_id=document.id,
            transcript_text="Operator\nWelcome.\nJane Doe, CFO\nRevenue grew.\n",
            tenant_id=1,
        )
    )
    db.commit()


def test_latest_transcript_returns_turns_and_source(db):
    _seed_transcript(db, "ZZTS")

    payload = get_latest_transcript("ZZTS", db=db)

    assert payload["ticker"] == "ZZTS"
    assert payload["period"] == "2026-Q3"
    assert payload["source_url"] == "https://ir.example.com/q3-2026-transcript"
    assert [t["speaker"] for t in payload["turns"]] == ["Operator", "Jane Doe"]
    assert payload["turns"][1]["role"] == "CFO"


def test_latest_transcript_unknown_ticker_is_404(db):
    with pytest.raises(HTTPException) as excinfo:
        get_latest_transcript("NOPE", db=db)
    assert excinfo.value.status_code == 404


def test_latest_transcript_without_transcripts_is_404(db):
    db.add(
        Company(
            ticker="EMPTY",
            name="Empty Corp",
            exchange="BME",
            company_type="bank",
            valuation_model="dividend",
        )
    )
    db.commit()

    with pytest.raises(HTTPException) as excinfo:
        get_latest_transcript("EMPTY", db=db)
    assert excinfo.value.status_code == 404


# --- Endurecimiento (auditoria 4-dic-2026): tenant, orden y fuente --------


def _company(db, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange="BME",
        company_type="bank",
        valuation_model="dividend",
    )
    db.add(company)
    db.flush()
    return company


def test_transcript_of_another_tenant_is_not_served(db):
    company = _company(db, "TISO")
    # Se siembra con la sesion en tenant 2 (el ORM bloquea escrituras cruzadas)
    # y se vuelve a tenant 1 para la lectura.
    db.info["tenant_id"] = 2
    db.add(
        Transcript(
            company_id=company.id,
            title="TISO Q3 2026 earnings call",
            period="2026-Q3",
            transcript_text="Operator\nWelcome.\n",
            tenant_id=2,  # otro tenant; la lectura es tenant 1
        )
    )
    db.commit()
    db.info["tenant_id"] = 1

    with pytest.raises(HTTPException) as excinfo:
        get_latest_transcript("TISO", db=db)
    assert excinfo.value.status_code == 404


def test_latest_orders_by_created_at(db):
    from datetime import UTC, datetime

    company = _company(db, "TORD")
    db.add(
        Transcript(
            company_id=company.id,
            title="TORD Q2 2026 earnings call",
            period="2026-Q2",
            transcript_text="Operator\nOld.\n",
            tenant_id=1,
            created_at=datetime(2026, 8, 1, tzinfo=UTC),
        )
    )
    db.add(
        Transcript(
            company_id=company.id,
            title="TORD Q3 2026 earnings call",
            period="2026-Q3",
            transcript_text="Operator\nNew.\n",
            tenant_id=1,
            created_at=datetime(2026, 11, 1, tzinfo=UTC),
        )
    )
    db.commit()

    payload = get_latest_transcript("TORD", db=db)

    assert payload["period"] == "2026-Q3"
    assert "New." in payload["turns"][0]["text"]


def test_unlinkable_source_url_is_neutralized(db):
    company = _company(db, "TURL")
    document = Document(
        company_id=company.id,
        title="TURL profile backfill",
        source_type="finnhub_profile",
        # Endpoint crudo de la API: nunca enlazable (linkable_source_url).
        source_url="https://finnhub.io/api/v1/stock/profile2?symbol=TURL",
        checksum="cs-TURL",
        tenant_id=1,
    )
    db.add(document)
    db.flush()
    db.add(
        Transcript(
            company_id=company.id,
            title="TURL Q3 2026 earnings call",
            period="2026-Q3",
            source_id=document.id,
            transcript_text="Operator\nWelcome.\n",
            tenant_id=1,
        )
    )
    db.commit()

    payload = get_latest_transcript("TURL", db=db)

    assert payload["source_url"] is None


def test_source_document_of_another_tenant_is_not_leaked(db):
    company = _company(db, "TXTL")
    db.info["tenant_id"] = 2  # siembra del otro tenant (ORM anti cross-tenant)
    document = Document(
        company_id=company.id,
        title="TXTL Q3 2026 earnings call",
        source_type="manual_transcript",
        source_url="https://ir.example.com/txtl-q3",
        checksum="cs-TXTL",
        tenant_id=2,  # el documento es de OTRO tenant
    )
    db.add(document)
    db.flush()
    db.add(
        Transcript(
            company_id=company.id,
            title="TXTL Q3 2026 earnings call",
            period="2026-Q3",
            source_id=document.id,
            transcript_text="Operator\nWelcome.\n",
            tenant_id=1,
        )
    )
    db.info["tenant_id"] = 1  # vuelta al tenant de la lectura antes del commit
    db.commit()

    payload = get_latest_transcript("TXTL", db=db)

    # Sin filtro de tenant en la lectura del Document, aqui saldria la URL
    # del otro tenant.
    assert payload["source_url"] is None
