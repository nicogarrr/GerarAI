"""Filtro por ticker en el chat de biblioteca (W-G7).

La recuperacion solo devuelve fragmentos de documentos enlazados a ese
ticker; sin ticker, el comportamiento no cambia. SQLite en memoria, como
test_knowledge_chat_retrieval.py.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services.knowledge_chat import retrieve

QUESTION = "¿Cuándo tiene sentido recomprar acciones?"


def _library():
    db = Session(create_engine("sqlite://"))
    Base.metadata.create_all(db.get_bind())
    rows = [
        ("AAPL", "Las recompras de acciones crean valor por debajo del valor intrinseco."),
        ("MSFT", "Las recompras de acciones crean valor por debajo del valor intrinseco."),
        (None, "Las recompras de acciones crean valor por debajo del valor intrinseco."),
    ]
    for ticker, text in rows:
        doc = KnowledgeDocument(
            tenant_id=1, title=f"Doc {ticker}", author="Autor",
            document_type="fund_letter", status="ready", ticker=ticker,
        )
        db.add(doc)
        db.flush()
        db.add(KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc.id,
            chunk_index=0, content=text, page_number=1,
        ))
    db.commit()
    db.info["tenant_id"] = 1
    return db


def _tickers(rows):
    return sorted({row[1].ticker for row in rows if row[1].ticker is not None})


def test_filtro_por_ticker_solo_devuelve_sus_documentos():
    db = _library()
    rows, _ = retrieve(db, QUESTION, scope="library", ticker="AAPL")
    assert rows
    assert _tickers(rows) == ["AAPL"]


def test_otro_ticker_devuelve_sus_documentos():
    db = _library()
    rows, _ = retrieve(db, QUESTION, scope="library", ticker="MSFT")
    assert rows
    assert _tickers(rows) == ["MSFT"]


def test_ticker_sin_documentos_devuelve_vacio():
    db = _library()
    rows, mode = retrieve(db, QUESTION, scope="library", ticker="SAN.MC")
    assert rows == []


def test_sin_ticker_el_comportamiento_no_cambia():
    db = _library()
    rows, _ = retrieve(db, QUESTION, scope="library")
    assert _tickers(rows) == ["AAPL", "MSFT"]
    assert any(row[1].ticker is None for row in rows)
