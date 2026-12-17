"""Guardia permanente del filtro de ticker en la búsqueda universal.

Tres reglas que el motor debe cumplir siempre (corpus 100 % ficticio,
SQLite en memoria, sin proveedores; la vía vectorial usa un RAGIndex
simulado, nunca Qdrant):

1. Vía léxica: con ticker=ACME no sale ningún fragmento de Biblioteca de
   otra empresa ni de documentos sin empresa asociada.
2. Vía vectorial: la hidratación de aciertos solo-vectoriales aplica el
   mismo filtro (un acierto de Qdrant sobre la carta de OTRA no puede
   colarse en una búsqueda limitada a ACME).
3. Todo resultado con empresa conocida (claims y afines) lleva su ticker,
   para que la ficha pinte la insignia y el enlace «Ver la ficha de X».

Cada test falla si se revierte el fix correspondiente de
app/services/universal_search_service.py.
"""

from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import (
    Claim,
    Company,
    KnowledgeChunk,
    KnowledgeDocument,
    Tenant,
)
from app.services.universal_search_service import UniversalSearchService


@pytest.fixture()
def corpus():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        tenant = Tenant(external_id="qa-ticker-guard", name="QA ticker guard")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        acme = Company(
            ticker="ACME", name="Acme Ficticia", exchange="TEST", currency="USD",
            company_type="research_candidate", valuation_model="unassigned",
        )
        otra = Company(
            ticker="OTRA", name="Otra Ficticia", exchange="TEST", currency="EUR",
            company_type="research_candidate", valuation_model="unassigned",
        )
        session.add_all([acme, otra])
        session.flush()
        session.add(
            Claim(
                company_id=acme.id,
                statement="ACME protege el margen de seguridad ficticio.",
                status="verified",
                confidence=Decimal("0.8"),
            )
        )
        docs = {}
        for key, ticker in [
            ("alfa", "ACME"), ("beta", "OTRA"), ("gamma", None),
            ("delta", "OTRA"), ("epsilon", None), ("zeta", "ACME"),
        ]:
            doc = KnowledgeDocument(
                tenant_id=tenant.id,
                title=f"Carta Ficticia {key}",
                document_type="fund_letter",
                language="es",
                ticker=ticker,
            )
            session.add(doc)
            session.flush()
            docs[key] = doc.id
        # alfa, beta y gamma contienen la frase buscada (acierto léxico en
        # los tres, la base del test de vía léxica). delta, epsilon y zeta no
        # comparten ningún término con la consulta: solo pueden llegar por
        # hidratación vectorial (la base del test de vía vectorial; zeta es
        # el positivo ACME que prueba que la hidratación sí aporta).
        session.add_all([
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["alfa"],
                chunk_index=0, content="El margen de seguridad ficticio de ACME.",
            ),
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["beta"],
                chunk_index=0, content="El margen de seguridad ficticio de OTRA.",
            ),
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["gamma"],
                chunk_index=0, content="El margen de seguridad sin empresa asociada.",
            ),
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["delta"],
                chunk_index=0, content="Contenido sin relacion alguna con la consulta.",
            ),
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["epsilon"],
                chunk_index=0, content="Otro contenido tambien sin relacion.",
            ),
            KnowledgeChunk(
                tenant_id=tenant.id, knowledge_document_id=docs["zeta"],
                chunk_index=0, content="Apunte adicional ACME: apuntes varios, cifras sueltas.",
            ),
        ])
        session.commit()
        tenant_id = tenant.id
        doc_ids = docs

    def search(query, **kwargs):
        with factory() as db:
            db.info["tenant_id"] = tenant_id
            return UniversalSearchService().search(db, query, **kwargs)

    return {"search": search, "docs": doc_ids, "factory": factory, "tenant_id": tenant_id}


def _knowledge_doc_ids(body):
    return {
        item["metadata"]["knowledge_document_id"]
        for item in body["results"]
        if item["entity_type"] == "knowledge_chunk"
    }


def test_ticker_filtra_biblioteca_via_lexica(corpus):
    body = corpus["search"](
        "margen de seguridad", ticker="ACME",
        entity_types={"knowledge_chunk"}, include_vector=False,
    )
    assert body["total"] >= 1
    assert _knowledge_doc_ids(body) == {corpus["docs"]["alfa"]}


def test_ticker_filtra_biblioteca_via_vectorial(corpus, monkeypatch):
    """Un acierto solo-vectorial de la carta de OTRA (o de un documento sin
    ticker) no puede hidratarse en una búsqueda limitada a ACME."""
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_SEARCH", "1")
    with corpus["factory"]() as db:
        db.info["tenant_id"] = corpus["tenant_id"]
        chunks = {
            row.knowledge_document_id: row.id
            for row in db.query(KnowledgeChunk).all()
        }
        alfa_chunk = chunks[corpus["docs"]["alfa"]]
        delta_chunk = chunks[corpus["docs"]["delta"]]
        epsilon_chunk = chunks[corpus["docs"]["epsilon"]]
        zeta_chunk = chunks[corpus["docs"]["zeta"]]
    vector_hits = [
        {"entity_type": "knowledge_chunk", "entity_id": delta_chunk, "score": 0.99},
        {"entity_type": "knowledge_chunk", "entity_id": epsilon_chunk, "score": 0.98},
        {"entity_type": "knowledge_chunk", "entity_id": zeta_chunk, "score": 0.97},
        {"entity_type": "knowledge_chunk", "entity_id": alfa_chunk, "score": 0.50},
    ]
    with patch("app.services.rag.RAGIndex") as index:
        index.return_value.search.return_value = vector_hits
        body = corpus["search"](
            "margen de seguridad", ticker="ACME",
            entity_types={"knowledge_chunk"}, include_vector=True,
        )
    # Exactamente alfa (léxico) + zeta (vectorial, ACME): sin OTRA ni el no
    # etiquetado. En SQLite _fts no prefiltra el pool, así que esta
    # integración guarda el WHERE del corpus (SQL real en ambos dialectos)
    # de extremo a extremo; el filtro propio de la hidratación lo guarda
    # test_hidratacion_vectorial_filtra_por_ticker de forma directa.
    assert _knowledge_doc_ids(body) == {corpus["docs"]["alfa"], corpus["docs"]["zeta"]}


def test_hidratacion_vectorial_filtra_por_ticker(corpus):
    """Guardia directa de _hydrate_vector_candidates.

    En SQLite _fts no prefiltra el pool de candidatos, así que la
    integración anterior no ejercía la hidratación: zeta ya estaba en el
    pool y su hit simulado la clasificaba por RRF sin pasar por aquí. Este
    test llama a la hidratación con un positivo (zeta, ACME) y dos
    negativos (delta, OTRA; epsilon, sin etiquetar) y exige que solo entre
    el positivo. Sin empresa (búsqueda sin filtro) los tres se hidratan.
    """
    with corpus["factory"]() as db:
        db.info["tenant_id"] = corpus["tenant_id"]
        chunks = {
            row.knowledge_document_id: row.id
            for row in db.query(KnowledgeChunk).all()
        }
        acme = db.scalar(select(Company).where(Company.ticker == "ACME"))
        svc = UniversalSearchService()
        hits = [
            {"entity_type": "knowledge_chunk", "entity_id": chunks[corpus["docs"]["delta"]], "score": 0.99},
            {"entity_type": "knowledge_chunk", "entity_id": chunks[corpus["docs"]["epsilon"]], "score": 0.98},
            {"entity_type": "knowledge_chunk", "entity_id": chunks[corpus["docs"]["zeta"]], "score": 0.97},
        ]
        con_filtro = svc._hydrate_vector_candidates(
            db, hits, company=acme,
            entity_types={"knowledge_chunk"}, collection_id=None,
        )
        assert [item.entity_id for item in con_filtro] == [chunks[corpus["docs"]["zeta"]]]
        sin_filtro = svc._hydrate_vector_candidates(
            db, hits, company=None,
            entity_types={"knowledge_chunk"}, collection_id=None,
        )
        assert {item.entity_id for item in sin_filtro} == {
            chunks[corpus["docs"]["delta"]],
            chunks[corpus["docs"]["epsilon"]],
            chunks[corpus["docs"]["zeta"]],
        }


def test_los_claims_llevan_el_ticker_de_su_empresa(corpus):
    body = corpus["search"](
        "margen de seguridad", entity_types={"claim"}, include_vector=False,
    )
    assert body["total"] >= 1
    assert {item["ticker"] for item in body["results"]} == {"ACME"}
