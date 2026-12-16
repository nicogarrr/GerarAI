"""La Biblioteca de la empresa alimenta la tesis y sus huellas.

Hueco cerrado: los documentos etiquetados con el ticker (nota propia, tesis
adoptada/forkeada de la comunidad y sus correcciones) solo los leia el chat;
la tesis recibia doctrina generica sin filtro de empresa, etiquetaba la
tesis adoptada como doctrina y ninguna huella de generacion incluia la
Biblioteca, asi que adoptar/sincronizar/corregir nunca regeneraba la tesis.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, KnowledgeChunk, KnowledgeDocument
from app.models.entities import Base
from app.services import research_cache, thesis_context
from app.services.library_context import evidence_role_label
from app.services.thesis_context import (
    company_library_thesis_context,
    library_evidence_identity,
)
from app.services.thesis_deep_narrative import fact_pack
from app.services.thesis_memo import _full_analysis_lines
from app.services.thesis_narrative_llm import evidence_sections
from app.services.thesis_service import ThesisService

ADOPTED_TEXT = "La tesis ajena sostiene que el foso es la red de satelites."
CORRECTION_TEXT = "Correcciones del Cerebro: el PER citado no cuadra con el dato."


def _company(session: Session, ticker: str = "ASTS") -> Company:
    company = Company(
        ticker=ticker, name="AST SpaceMobile", exchange="NASDAQ",
        currency="USD", sector="x", industry="x", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    session.add(company)
    session.flush()
    return company


def _adopted(session: Session, *, tenant: int = 1, ticker: str = "ASTS",
             version: int = 2, text: str = ADOPTED_TEXT) -> KnowledgeDocument:
    doc = KnowledgeDocument(
        tenant_id=tenant, title="Tesis ASTS de la comunidad", author="inversora",
        document_type="third_party_thesis", status="ready", ticker=ticker,
        metadata_={
            "visibility": "tenant_private",
            "adopted_from": {"document_id": 99, "version": version,
                             "author": "inversora", "title": "Tesis ASTS"},
            "upload": {"version": 1, "is_latest": True},
        },
    )
    session.add(doc)
    session.flush()
    session.add(KnowledgeChunk(
        tenant_id=tenant, knowledge_document_id=doc.id, chunk_index=0,
        content=text, page_number=1,
    ))
    session.add(KnowledgeChunk(
        tenant_id=tenant, knowledge_document_id=doc.id, chunk_index=1,
        content=CORRECTION_TEXT, section_title="Correcciones del Cerebro",
        metadata_={"adopted": True, "corrections": True},
    ))
    session.flush()
    return doc


@pytest.fixture()
def db():
    session = Session(create_engine("sqlite://"))
    Base.metadata.create_all(session.get_bind())
    _company(session)
    session.commit()
    session.info["tenant_id"] = 1
    return session


def _asts(db) -> Company:
    return db.query(Company).filter_by(ticker="ASTS").one()


def test_tesis_adoptada_y_correcciones_entran_en_el_contexto(db):
    _adopted(db)
    db.commit()
    rows = company_library_thesis_context(db, _asts(db))
    texts = [r["text"] for r in rows]
    # Las correcciones van primero: lo que contradice la opinion ajena no
    # puede quedar fuera por puntuacion.
    assert texts[0] == CORRECTION_TEXT
    assert ADOPTED_TEXT in texts
    assert all(
        r["evidence_role"] == "adopted_community_thesis_opinion_not_company_fact"
        for r in rows
    )
    assert rows[0]["adopted_from"]["author"] == "inversora"
    assert rows[0]["adopted_from"]["version"] == 2


def test_contexto_no_mezcla_tenant_ni_ticker(db):
    _adopted(db, tenant=2)
    _adopted(db, ticker="RKLB")
    db.commit()
    assert company_library_thesis_context(db, _asts(db)) == []
    db.info["tenant_id"] = None
    assert company_library_thesis_context(db, _asts(db)) == []
    assert library_evidence_identity(db, _asts(db)) == ""


def test_retrieve_thesis_context_pone_la_biblioteca_de_empresa_primero(db, monkeypatch):
    doc = _adopted(db)
    db.commit()
    monkeypatch.setattr(thesis_context.RAGIndex, "search", lambda self, q, **kw: [])
    # La doctrina generica trae el mismo fragmento adoptado: no se duplica.
    dup = {"type": "knowledge_chunk", "chunk_id": None, "id": None,
           "knowledge_document_id": doc.id, "title": "dup", "text": ADOPTED_TEXT}
    rows = company_library_thesis_context(db, _asts(db))
    dup["chunk_id"] = dup["id"] = rows[-1]["chunk_id"]
    monkeypatch.setattr(
        thesis_context, "retrieve_library_context", lambda db_, q, **kw: [dup]
    )
    context = thesis_context.retrieve_thesis_context(db, _asts(db))
    assert context[0]["text"] == CORRECTION_TEXT
    assert [c["text"] for c in context].count(ADOPTED_TEXT) == 1


def test_identidad_cambia_al_adoptar_y_al_sincronizar(db):
    company = _asts(db)
    empty = library_evidence_identity(db, company)
    assert empty == library_evidence_identity(db, company)
    doc = _adopted(db)
    db.commit()
    adopted = library_evidence_identity(db, company)
    assert adopted != empty
    # Sincronizar reemplaza fragmentos en el mismo documento (sin checksum):
    # mismo titulo y misma longitud de texto, contenido distinto.
    chunk = (
        db.query(KnowledgeChunk)
        .filter_by(knowledge_document_id=doc.id, chunk_index=0)
        .one()
    )
    chunk.content = "X" * len(ADOPTED_TEXT)
    meta = dict(doc.metadata_)
    meta["adopted_from"] = {**meta["adopted_from"], "version": 3}
    doc.metadata_ = meta
    db.commit()
    assert library_evidence_identity(db, company) != adopted
    # Un documento de otro ticker no mueve la identidad de esta empresa.
    before = library_evidence_identity(db, company)
    _adopted(db, ticker="RKLB")
    db.commit()
    assert library_evidence_identity(db, company) == before


def test_huellas_de_generacion_incluyen_la_biblioteca(db):
    company = _asts(db)
    material_before = research_cache.material_fingerprint(
        db, company, prompt_version="p1", language="es"
    )
    service = ThesisService.__new__(ThesisService)
    inputs_before = service._input_fingerprint(db, company, {}, {}, [])
    _adopted(db)
    db.commit()
    assert research_cache.material_fingerprint(
        db, company, prompt_version="p1", language="es"
    ) != material_before
    assert service._input_fingerprint(db, company, {}, {}, []) != inputs_before


def test_etiqueta_adoptada_no_es_doctrina():
    item = {
        "type": "knowledge_chunk", "title": "Tesis ASTS", "text": ADOPTED_TEXT,
        "knowledge_document_id": 7, "author": "inversora",
        "adopted_from": {"author": "inversora", "version": 2},
        "evidence_role": "adopted_community_thesis_opinion_not_company_fact",
    }
    label = evidence_role_label(item)
    assert label.startswith("Tesis adoptada de la comunidad")
    assert "inversora" in label and "versión 2" in label
    section = evidence_sections([], [item])["contexto_rag"]["parrafos"][0]
    assert section.startswith("Tesis adoptada de la comunidad")
    assert "Doctrina de inversión" not in section
    # Doctrina generica y nota propia conservan su etiqueta honesta.
    assert evidence_role_label({}).startswith("Doctrina de inversión")
    assert evidence_role_label(
        {"evidence_role": "user_document_about_company_not_official"}
    ).startswith("Documento propio sobre esta empresa")


def test_fact_pack_etiqueta_sin_filtrar_la_prosa_ajena():
    item = {
        "type": "knowledge_chunk", "title": "Tesis ASTS",
        "text": "PROSA AJENA QUE NO DEBE ENTRAR EN EL PROMPT",
        "knowledge_document_id": 7, "author": "inversora",
        "adopted_from": {"author": "inversora", "version": 2},
    }
    company = SimpleNamespace(ticker="ASTS", name="AST SpaceMobile", currency="USD")
    facts = fact_pack(company, {}, {}, None, [], rag_context=[item])
    joined = " ".join(f["texto"] for f in facts)
    assert "PROSA AJENA" not in joined
    assert "Tesis adoptada de la comunidad" in joined
    assert "inversora" in joined


def test_export_recorta_el_texto_con_las_nuevas_etiquetas():
    markdown = (
        "Tesis adoptada de la comunidad (opinión de inversora, versión 2; "
        "no es un dato verificado de esta empresa): Tesis ASTS. "
        "Fuente: URL no disponible. Biblioteca 7: " + "x" * 400 + "\n"
        "Documento propio sobre esta empresa (no es una fuente oficial): "
        "Mi nota. Fuente: URL no disponible. Biblioteca 8: " + "y" * 400
    )
    lines = _full_analysis_lines(markdown)
    joined = "\n".join(lines)
    assert "x" * 50 not in joined and "y" * 50 not in joined
    assert "Tesis adoptada de la comunidad" in joined
    assert "Documento propio sobre esta empresa" in joined
