"""Ingesta de transcripciones desde el snapshot HF: sin red (MockTransport), idempotente."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Document, DocumentChunk, Transcript
from app.models.entities import Base
from app.services import hf_transcript_import_service as svc


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Company(ticker="AAPL", name="Apple", exchange="NASDAQ", company_type="operating", valuation_model="dcf"))
        session.commit()
        yield session


def _row(date, year, quarter, content="Operator: hello " * 400):
    return {"row": {"symbol": "AAPL", "date": date, "year": year, "quarter": quarter, "content": content}}


class Recorder:
    def __init__(self, pages):
        self.pages = pages
        self.urls = []
        self.timeouts = []

    def client(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.urls.append(str(request.url))
            self.timeouts.append(request.extensions.get("timeout"))
            offset = int(request.url.params.get("offset", "0"))
            page = self.pages[offset // svc.PAGE_LENGTH] if offset // svc.PAGE_LENGTH < len(self.pages) else []
            total = sum(len(p) for p in self.pages)
            return httpx.Response(200, json={"rows": page, "num_rows_total": total})

        return httpx.Client(transport=httpx.MockTransport(handler))


def test_imports_with_origin_url_date_and_license_note(db):
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2), _row("2025-01-30 14:00:00", 2025, 1)]])
    sleeps = []
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=sleeps.append).import_ticker(db, "aapl")
    assert out["status"] == "ok" and out["imported"] == 2 and out["already_imported"] == 0
    assert "no fuente primaria" in out["label"]
    docs = db.scalars(select(Document).order_by(Document.title)).all()
    assert [d.title for d in docs] == ["AAPL earnings call 2025-01-30", "AAPL earnings call 2025-05-01"]
    first = docs[1]
    assert first.source_type == svc.SOURCE_TYPE
    assert first.source_url.startswith(svc.FILTER_URL) and "AAPL" in first.source_url
    assert first.published_at.date().isoformat() == "2025-05-01"
    meta = first.metadata_
    assert meta["call_date"] == "2025-05-01" and meta["primary_source"] is False
    assert meta["license_of_original_text_verified"] is False
    assert meta["snapshot_last_modified"] == "2025-05-21" and meta["dataset_url"] == svc.DATASET_URL
    assert {t.period for t in db.scalars(select(Transcript)).all()} == {"2025Q2", "2025Q1"}
    assert db.scalar(select(Transcript.transcript_text).limit(1)).startswith("Operator: hello")
    assert db.query(DocumentChunk).count() >= 4  # texto > 3500 caracteres se trocea
    assert sleeps == []  # una sola pagina: sin esperas


def test_reimport_is_idempotent(db):
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2)]])
    service = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None)
    assert service.import_ticker(db, "AAPL")["imported"] == 1
    again = service.import_ticker(db, "AAPL")
    assert again["imported"] == 0 and again["already_imported"] == 1 and again["status"] == "ok"
    assert db.query(Document).count() == 1 and db.query(Transcript).count() == 1


def test_ticker_outside_dataset_is_nd_with_reason(db):
    rec = Recorder([[]])
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert out["status"] == "n/d" and "fuera del dataset" in out["reason"]
    assert out["imported"] == 0 and db.query(Document).count() == 0


def test_rows_without_text_date_or_period_are_not_stored(db):
    rec = Recorder([[
        _row("2025-05-01 19:13:00", 2025, 2, content="   "),
        _row("no-fecha", 2025, 2),
        _row("2025-02-01 10:00:00", None, 2),
        _row("2025-02-01 10:00:00", 2025, None),
        _row("2025-03-01 10:00:00", 2025, 1),
    ]])
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert (out["imported"], out["skipped_empty"]) == (1, 4)


def test_pagination_is_gentle_and_stops_at_total(db):
    page1 = [_row(f"2024-{m:02d}-01 10:00:00", 2024, 1 + m % 4, content=f"t{m}") for m in range(1, 13)]
    pages = [page1[:100], []]
    rec = Recorder(pages)
    sleeps = []
    client = rec.client()
    rows = svc.fetch_rows("AAPL", client=client, sleep=sleeps.append)
    assert len(rows) == 12 and len(rec.urls) == 1 and sleeps == []
    # Con mas filas que una pagina: pide la siguiente tras esperar 1 s.
    big = [_row("2024-01-01 10:00:00", 2024, 1)] * svc.PAGE_LENGTH
    rec2 = Recorder([big, [_row("2023-01-01 10:00:00", 2023, 1)]])
    sleeps2 = []
    rows2 = svc.fetch_rows("AAPL", client=rec2.client(), sleep=sleeps2.append)
    assert len(rows2) == svc.PAGE_LENGTH + 1 and len(rec2.urls) == 2 and sleeps2 == [1.0]
    assert "offset=100" in rec2.urls[1]


def test_max_pages_caps_requests():
    full = [_row("2024-01-01 10:00:00", 2024, 1)] * svc.PAGE_LENGTH
    rec = Recorder([full] * 20)
    svc.fetch_rows("AAPL", client=rec.client(), sleep=lambda s: None)
    assert len(rec.urls) == svc.MAX_PAGES


@pytest.mark.parametrize("bad", ["", "AAPL' OR '1'='1", "a b", "TOOLONGTICKER1", "1AAPL", "AA\"PL"])
def test_invalid_ticker_is_rejected_before_any_request(db, bad):
    rec = Recorder([[]])
    with pytest.raises(ValueError, match="Invalid ticker"):
        svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, bad)
    assert rec.urls == []


def test_unknown_company_is_rejected_without_request(db):
    rec = Recorder([[]])
    with pytest.raises(ValueError, match="Unknown ticker"):
        svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "ZZZZ")
    assert rec.urls == []


def test_http_error_propagates_and_stores_nothing(db):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        svc.HfTranscriptImportService(client=client, sleep=lambda s: None).import_ticker(db, "AAPL")
    assert db.query(Document).count() == 0


def test_same_title_of_another_company_does_not_block_import(db):
    other = Company(ticker="OTHR", name="Other", exchange="NASDAQ", company_type="operating", valuation_model="dcf")
    db.add(other)
    db.commit()
    db.add(Document(company_id=other.id, title="AAPL earnings call 2025-05-01", source_type=svc.SOURCE_TYPE, checksum="x"))
    db.commit()
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2)]])
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert out["imported"] == 1 and out["already_imported"] == 0


def test_only_unusable_rows_is_nd_not_ok(db):
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2, content="")]])
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert out["status"] == "n/d" and out["imported"] == 0 and out["skipped_empty"] == 1


def test_latest_transcript_is_the_most_recent_call_for_both_consumers(db):
    from sqlalchemy import desc

    from app.api.routes.sources import get_latest_transcript
    from app.services.thesis_evidence_service import ThesisEvidenceService

    # El dataset llega de mas reciente a mas antigua.
    rec = Recorder([[
        _row("2025-05-01 19:13:00", 2025, 2),
        _row("2025-01-30 14:00:00", 2025, 1),
        _row("2024-10-31 14:00:00", 2024, 4),
    ]])
    svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    by_id = db.scalars(select(Transcript).order_by(Transcript.id)).all()
    assert [t.period for t in by_id] == ["2024Q4", "2025Q1", "2025Q2"]  # id mas alto = mas reciente
    assert get_latest_transcript("AAPL", db)["period"] == "2025Q2"
    company = db.scalar(select(Company).where(Company.ticker == "AAPL"))
    assert ThesisEvidenceService()._collect_transcript(db, company)["period"] == "2025Q2"
    assert db.scalar(select(Transcript.period).order_by(desc(Transcript.created_at)).limit(1)) == "2025Q2"


def test_manual_document_with_same_title_does_not_block_import(db):
    company = db.scalar(select(Company).where(Company.ticker == "AAPL"))
    db.add(Document(company_id=company.id, title="AAPL earnings call 2025-05-01", source_type="manual_transcript", checksum="m"))
    db.commit()
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2)]])
    out = svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert out["imported"] == 1 and out["already_imported"] == 0


def test_every_request_has_a_30s_timeout(db):
    rec = Recorder([[_row("2025-05-01 19:13:00", 2025, 2)]])
    svc.HfTranscriptImportService(client=rec.client(), sleep=lambda s: None).import_ticker(db, "AAPL")
    assert rec.timeouts and all(t["read"] == 30 and t["connect"] == 30 for t in rec.timeouts)
