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
