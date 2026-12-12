"""Dedup en origen de news_events (0172): clave natural + indice unico.

La ingesta deduplicaba solo en memoria (check-then-insert): workers en
paralelo insertaban la misma noticia y la tabla volvio a >1 M filas en
~21 h tras la limpieza del 11-dic-2026. Ahora la clave natural se
persiste (dedup_key) con unico parcial por tenant y la carrera se
resuelve como duplicado saltado, no como lote caido.
"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    AlertAnalysis,
    Base,
    Company,
    NewsEvent,
    ResearchAlert,
)
from app.schemas.api import NewsFeedItem
from app.services.news_dedup_cleanup import run_news_dedup_cleanup
from app.services.news_identity import dedup_key
from app.services.news_service import NewsService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db: Session, ticker: str = "DDUP") -> Company:
    company = Company(
        ticker=ticker, name="Dedup Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _item(url: str, title: str = "DDUP sube guidance tras resultados") -> NewsFeedItem:
    return NewsFeedItem(
        title=title,
        text="La empresa eleva la guia de ingresos y margen FCF.",
        ticker="DDUP",
        url=url,
        source="rss",
    )


def test_dedup_key_url_normalizada_sin_query_ni_fragmento():
    a = dedup_key("https://WWW.Example.com/deal/?utm=x#frag", "titular", 7)
    b = dedup_key("http://www.example.com/deal", "otro titular", 9)
    assert a == b == "u:www.example.com/deal"


def test_dedup_key_titular_acotado_a_empresa():
    assert dedup_key(None, "¡Sube la guía!", 7) == "t:7:sube la guía"
    assert dedup_key(None, "Sube la guia", 7) != dedup_key(None, "Sube la guia", 8)
    assert dedup_key("no-es-url", "", 7) is None
    assert dedup_key(None, None, None) is None


def test_ingesta_persiste_clave_y_salta_variante_de_url(db):
    _company(db)
    service = NewsService()
    first = service.ingest_news_items(
        db, [_item("https://news.example.com/deal?utm_source=rss")], connector="rss",
    )
    assert first.created == 1
    row = db.scalar(select(NewsEvent))
    assert row.dedup_key == "u:news.example.com/deal"

    second = service.ingest_news_items(
        db, [_item("https://news.example.com/deal#comentarios")], connector="rss",
    )
    assert second.created == 0
    assert second.skipped_duplicates == 1
    assert db.query(NewsEvent).count() == 1


def test_ingesta_sigue_insertando_lo_nuevo(db):
    _company(db)
    service = NewsService()
    response = service.ingest_news_items(
        db,
        [
            _item("https://news.example.com/deal"),
            _item("https://news.example.com/otra", "DDUP anuncia dividendo extraordinario"),
        ],
        connector="rss",
    )
    assert response.created == 2
    assert response.skipped_duplicates == 0


def test_carrera_entre_workers_es_duplicado_no_fallo(db, monkeypatch):
    """El chequeo en memoria no ve la fila del otro worker: el indice
    unico frena el insert y el lote sigue con el resto de items."""
    _company(db)
    service = NewsService()
    service.ingest_news_items(db, [_item("https://news.example.com/deal")], connector="rss")
    monkeypatch.setattr(NewsService, "_is_duplicate", lambda self, *a, **k: False)
    response = service.ingest_news_items(
        db,
        [
            _item("https://news.example.com/deal?utm=otro-worker"),
            _item("https://news.example.com/nueva", "DDUP firma contrato marco plurianual"),
        ],
        connector="rss",
    )
    assert response.created == 1
    assert response.skipped_duplicates == 1
    urls = sorted(r.url for r in db.scalars(select(NewsEvent)).all())
    assert urls == ["https://news.example.com/deal", "https://news.example.com/nueva"]


def test_analisis_manual_no_lleva_clave_ni_choca(db):
    _company(db)
    service = NewsService()
    for _ in range(2):
        service.analyze_manual_news(
            db, "DDUP sube guidance tras resultados", "manual",
            "https://news.example.com/deal",
        )
    rows = db.scalars(select(NewsEvent)).all()
    assert len(rows) == 2
    assert all(r.dedup_key is None for r in rows)


def _seed(db: Session, **kwargs) -> NewsEvent:
    row = NewsEvent(
        tenant_id=1, title="DDUP sube guidance", source="rss", summary="",
        metadata_={"public": True}, **kwargs,
    )
    db.add(row)
    db.flush()
    return row


def test_limpieza_borra_duplicados_y_hace_backfill(db):
    company = _company(db)
    canonical = _seed(db, company_id=company.id, url="https://news.example.com/deal")
    dup = _seed(db, company_id=company.id, url="https://news.example.com/deal?utm=x")
    other_tenant = NewsEvent(
        tenant_id=2, company_id=company.id, title="DDUP sube guidance",
        source="rss", summary="", url="https://news.example.com/deal",
        metadata_={"public": True},
    )
    db.info["tenant_id"] = 2
    db.add(other_tenant)
    db.commit()
    db.info["tenant_id"] = 1

    dry = run_news_dedup_cleanup(db, apply=False)
    assert dry.duplicates == 1 and dry.deleted == 0 and dry.backfilled == 0
    assert len(db.scalars(select(NewsEvent).execution_options(
        include_all_tenants=True)).all()) == 3

    stats = run_news_dedup_cleanup(db, apply=True)
    assert stats.deleted == 1
    assert stats.backfilled == 2  # canonica tenant 1 + copia tenant 2
    remaining = {r.id: r for r in db.scalars(
        select(NewsEvent).execution_options(include_all_tenants=True)).all()}
    assert dup.id not in remaining
    assert remaining[canonical.id].dedup_key == "u:news.example.com/deal"
    assert remaining[other_tenant.id].dedup_key == "u:news.example.com/deal"

    # Idempotente: segunda pasada no borra ni reescribe.
    again = run_news_dedup_cleanup(db, apply=True)
    assert again.duplicates == 0 and again.deleted == 0 and again.backfilled == 0


def test_limpieza_protege_referenciadas_sec_y_privadas(db):
    company = _company(db)
    _seed(db, company_id=company.id, url="https://news.example.com/deal")
    referenced = _seed(db, company_id=company.id, url="https://news.example.com/deal?a=1")
    alert = ResearchAlert(
        tenant_id=1, alert_type="news", title="t", message="m", fingerprint="fp-1",
    )
    db.add(alert)
    db.flush()
    db.add(AlertAnalysis(
        tenant_id=1, alert_id=alert.id, news_event_id=referenced.id, version="v1", status="completed",
    ))
    sec = _seed(
        db, company_id=company.id, url="https://news.example.com/deal?a=2",
        sec_filing_identity="1:0000000000-26-000001",
    )
    private = NewsEvent(
        tenant_id=1, company_id=company.id, title="DDUP sube guidance",
        source="manual", summary="", url="https://news.example.com/deal",
        metadata_={"public": False},
    )
    db.add(private)
    db.commit()

    stats = run_news_dedup_cleanup(db, apply=True)
    assert stats.deleted == 0
    assert stats.protected == 2  # referenciada + SEC
    assert stats.skipped_private == 1
    ids = {r.id for r in db.scalars(select(NewsEvent)).all()}
    assert {referenced.id, sec.id, private.id} <= ids


def test_dedup_key_larga_se_resume_sin_truncar_ni_colisionar():
    # URL larga: truncar a 1100 haria colisionar sufijos distintos y una
    # clave multibyte sin acotar puede superar el maximo de fila de
    # indice btree de Postgres. Se resume con hash, determinista.
    base = "https://news.example.com/" + "a" * 1200
    a = dedup_key(base + "/uno", None, 7)
    b = dedup_key(base + "/dos", None, 7)
    assert a != b
    assert a == dedup_key(base + "/uno?utm=x", None, 9)
    assert len(a.encode()) <= 1000
    titulo = "á" * 600
    assert len(dedup_key(None, titulo, 7).encode()) <= 1000


def test_limpieza_no_choca_con_clave_ya_guardada_tras_0172(db):
    # Historica sin clave + fila nueva (id mayor) que ya guarda la clave:
    # el backfill de la historica violaria el unico; la canonica es la
    # nueva y la historica se borra como duplicado.
    company = _company(db)
    historica = _seed(db, company_id=company.id, url="https://news.example.com/deal")
    nueva = _seed(
        db, company_id=company.id, url="https://news.example.com/deal?utm=rss",
        dedup_key="u:news.example.com/deal",
    )
    db.commit()
    historica_id, nueva_id = historica.id, nueva.id

    stats = run_news_dedup_cleanup(db, apply=True)
    assert stats.deleted == 1
    assert stats.backfilled == 0
    ids = {r.id for r in db.scalars(select(NewsEvent)).all()}
    assert ids == {nueva_id}
    assert historica_id not in ids
