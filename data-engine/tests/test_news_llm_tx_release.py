"""EV-5007: el carril sin empresa (macro) no llama a Jev con una transaccion abierta."""
from datetime import UTC, datetime

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base, NewsEvent
from app.schemas.api import NewsFeedItem
from app.services import news_service
from app.services.news_service import NewsService


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine, autoflush=False, expire_on_commit=False)
    session.info["tenant_id"] = "tenant-test"
    return session


def _items():
    return [
        NewsFeedItem(title=f"Oil supply shock {n}", text="Crude futures jump on supply worries.",
                     url=f"https://example.com/macro/{n}", source="gdelt",
                     published_at=datetime(2026, 12, 7, tzinfo=UTC))
        for n in (1, 2)
    ]


def _spy(monkeypatch, db):
    seen = {"action": [], "doc_type": []}
    def action(text):
        seen["action"].append(db.in_transaction())
        # Lo que viene despues (materialidad: posiciones, etc.) vuelve a abrir transaccion.
        db.execute(select(1))
        return None

    monkeypatch.setattr("app.services.jev_gates.jev_news_action_sync", action)
    monkeypatch.setattr("app.services.jev_triage_service.classify_doc_type_sync",
                        lambda text: seen["doc_type"].append(db.in_transaction()) or None)
    return seen


def test_macro_lane_no_llama_a_jev_con_transaccion_abierta(monkeypatch):
    db = _db()
    seen = _spy(monkeypatch, db)
    out = NewsService().ingest_news_items(db, _items(), connector="gdelt", news_lane="macro",
                                          macro_theme="energia", detect_company=False)
    assert out.created == 2
    assert seen["action"] == [False, False]
    assert seen["doc_type"] == [False, False]
    assert db.scalar(select(func.count()).select_from(NewsEvent)) == 2


def test_con_deteccion_de_empresa_no_se_commitea_por_el_llamador(monkeypatch):
    db = _db()
    db.execute(select(1))  # abre transaccion del llamador
    news_service._release_tx_before_llm(db, True)
    assert db.in_transaction()
    news_service._release_tx_before_llm(db, False)
    assert not db.in_transaction()


def test_no_commitea_dentro_de_un_savepoint():
    db = _db()
    db.execute(select(1))
    db.begin_nested()
    news_service._release_tx_before_llm(db, False)
    assert db.in_nested_transaction()
    db.rollback()
