"""Corte histórico de anuncios: la fecha del hito no es la de publicación."""

from datetime import UTC, date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.entities import Document, DocumentChunk
from app.services import official_catalysts as official
from app.services.expert_team import thesis_v2 as thesis
from tests.test_thesis_v2 import _reply
from tests.test_thesis_v2_snapshot import store as store


@pytest.mark.parametrize("future_count", [1, 201])
def test_corte_antes_del_limite_y_hito_futuro_ya_anunciado(store, future_count):
    db, company, _ = store
    today = date(2025, 12, 31)
    day = datetime(2025, 12, 31, tzinfo=UTC)
    first = day - timedelta(days=official.WINDOW_DAYS)
    tomorrow = day + timedelta(days=1)
    dates = [
        first - timedelta(microseconds=1),
        first,
        day,
        tomorrow - timedelta(microseconds=1),
        *[tomorrow + timedelta(seconds=i) for i in range(future_count)],
    ]
    docs = [
        Document(
            company_id=company.id,
            title="8-K",
            source_type="sec_filing",
            published_at=stamp,
            source_url=f"https://www.sec.gov/Archives/edgar/data/1/{i}.htm",
        )
        for i, stamp in enumerate(dates)
    ]
    db.add_all(docs)
    db.flush()
    db.add_all(
        DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            text="Test SA signed a definitive agreement for deliveries starting in 2027.",
        )
        for doc in docs
    )
    db.commit()

    expected = [docs[i].source_url for i in (3, 2, 1)]
    found = official.catalysts_for(db, company, today=today)
    assert [r["url"] for r in found] == expected
    assert [r["date"] for r in found] == [today.isoformat(), today.isoformat(), first.date().isoformat()]
    # Mantener el anuncio de hoy aunque el hito sea futuro y reabrir el corte sin moverlo.
    generated = thesis.generate_thesis_v2(db, company, today=today, reasoner=_reply(None, False))
    reopened = thesis.read_thesis_v2(db, company, today=today)
    for result in (generated, reopened):
        watch = next(s for s in result["sections"] if s["key"] == "que_vigilar")
        table = next(t for t in watch["tables"] if t["title"].startswith("Catalizadores oficiales"))
        assert table["links"] == expected
        assert all("starting in 2027" in row[3] for row in table["rows"])


@pytest.mark.parametrize(
    ("published", "expected"),
    [
        (datetime(2026, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=1))), date(2025, 12, 31)),
        (datetime(2025, 12, 31, 23, 30, tzinfo=timezone(timedelta(hours=-1))), date(2026, 1, 1)),
        (datetime(2025, 12, 31, 23, 30), date(2025, 12, 31)),  # SQLite conserva UTC sin tzinfo.
    ],
)
def test_fecha_visible_en_la_misma_zona_que_el_corte(published, expected):
    assert official._published(SimpleNamespace(published_at=published)) == expected
