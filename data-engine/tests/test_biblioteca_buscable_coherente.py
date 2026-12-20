"""Biblioteca buscable coherente: estado, fuente, relevancia y drenaje.

Auditoría 2026-12-19: 852 documentos, 73,1 % en el índice de preguntas,
documentos «no buscable» que devolvían fragmentos, búsqueda de Biblioteca
con filings SEC ajenos, «fuente desconocida» en documentos con autor y
miles de principios pendientes contaminando resultados. Sin red ni
producción: SQLite en memoria y candidatos sintéticos.
"""

from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    Tenant,
)
from app.services.knowledge_library_service import KnowledgeLibraryService
from app.services.rag import RAGIndex, order_backfill_candidates
from app.services.universal_search_service import UniversalSearchService


def _db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id="biblio-coherente", name="Biblio")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    collection = KnowledgeCollection(name="Cartas", slug="cartas-coherente")
    db.add(collection)
    db.flush()
    return db, collection


def _doc(db, collection, *, title, author=None, ticker=None, status="ready",
         document_type="fund_letter", source_url=None, chunk_text=None,
         qdrant_point_id=None, metadata=None):
    document = KnowledgeDocument(
        collection_id=collection.id, title=title, author=author,
        ticker=ticker, document_type=document_type, status=status,
        source_url=source_url, metadata_=metadata or {},
    )
    db.add(document)
    db.flush()
    chunk = None
    if chunk_text is not None:
        chunk = KnowledgeChunk(
            knowledge_document_id=document.id, chunk_index=0,
            content=chunk_text, qdrant_point_id=qdrant_point_id,
        )
        db.add(chunk)
        db.flush()
    return document, chunk


def test_fragmentos_solo_ready_con_fuente_e_indexado_coherentes():
    db, collection = _db()
    listo, _ = _doc(
        db, collection, title="Carta anual", author="Ada Inversora",
        ticker="ACME", chunk_text="La asignación de capital manda.",
        qdrant_point_id=None,  # texto extraído, aún sin índice de preguntas
    )
    _doc(
        db, collection, title="Borrador a medias", status="processing",
        chunk_text="La asignación de capital en borrador.",
    )
    indexado, _ = _doc(
        db, collection, title="Libro indexado", author="Ben Autor",
        document_type="book", chunk_text="Asignación de capital indexada.",
        qdrant_point_id="punto-1",
    )
    db.commit()

    response = UniversalSearchService().search(
        db, "asignación capital", entity_types={"knowledge_chunk"},
        include_vector=False,
    )
    by_title = {row["title"]: row for row in response["results"]}
    assert set(by_title) == {"Carta anual", "Libro indexado"}
    carta = by_title["Carta anual"]
    # No se oculta (el texto existe y se encontró por texto), pero se
    # etiqueta: autor, ticker y pendiente de índice, sin «desconocida».
    assert carta["author"] == "Ada Inversora"
    assert carta["ticker"] == "ACME"
    assert carta["semantic_indexed"] is False
    assert carta["source_tier"] == "tier_7_user_input"
    assert by_title["Libro indexado"]["semantic_indexed"] is True
    assert listo.id != indexado.id


def test_principios_pendientes_no_contaminan_la_busqueda():
    db, collection = _db()
    document, chunk = _doc(
        db, collection, title="Carta", author="Ada",
        chunk_text="Disciplina de capital siempre.",
    )
    for n, status in enumerate(
        ("proposed", "rejected", "merged", "superseded", "approved")
    ):
        db.add(InvestmentPrinciple(
            knowledge_document_id=document.id, knowledge_chunk_id=chunk.id,
            collection_id=collection.id,
            principle=f"Disciplina de capital regla {status}.",
            principle_fingerprint=str(n) * 64, category="capital",
            exact_fragment="Disciplina de capital siempre.", author="Ada",
            confidence=Decimal("0.9"), status=status,
            applies_to_company_ids=[],
        ))
    db.commit()

    response = UniversalSearchService().search(
        db, "disciplina capital", entity_types={"investment_principle"},
        include_vector=False,
    )
    assert [row["status"] for row in response["results"]] == ["approved"]
    assert response["results"][0]["source_tier"] == "tier_7_user_input"


def test_lista_documentos_ordena_por_relevancia_no_por_recencia():
    db, collection = _db()
    # El que solo menciona el término en un fragmento se ingiere después
    # (id mayor, misma fecha): por recencia encabezaría la lista.
    _doc(db, collection, title="Carta de Buffett 2019", author="Warren Buffett",
         chunk_text="Texto de la carta.")
    _doc(db, collection, title="Notas varias", author="Otra Persona",
         chunk_text="Aquí se menciona a Buffett de pasada.")
    _doc(db, collection, title="Informe ACME", ticker="ACME",
         chunk_text="Resultados del trimestre.")
    _doc(db, collection, title="Sector en revisión",
         chunk_text="ACME aparece entre los comparables.")
    db.commit()

    por_autor = KnowledgeLibraryService.search_documents(db, "buffett")
    assert [item["title"] for item in por_autor["items"]] == [
        "Carta de Buffett 2019", "Notas varias",
    ]
    por_ticker = KnowledgeLibraryService.search_documents(db, "acme")
    assert [item["title"] for item in por_ticker["items"]] == [
        "Informe ACME", "Sector en revisión",
    ]


def test_backfill_biblioteca_y_cero_indexados_no_quedan_al_final():
    candidates = [
        ("document", 1, 500, 500),    # filing sin indexar
        ("knowledge", 2, 998, 998),   # el libro 0/998
        ("knowledge", 3, 120, 40),    # parcial
        ("knowledge", 4, 50, 50),     # cero indexado pequeño
        ("document", 5, 80, 5),       # filing parcial
    ]
    assert order_backfill_candidates(candidates) == [
        ("knowledge", 2, 998),
        ("knowledge", 4, 50),
        ("knowledge", 3, 40),   # presupuesto = faltantes, no total
        ("document", 1, 500),
        ("document", 5, 5),
    ]


def test_backfill_cuenta_solo_biblioteca_y_no_se_duplica(db=None):
    db, collection = _db()
    _doc(db, collection, title="Pendiente", chunk_text="Fragmento pendiente.")
    db.commit()
    tenant_id = db.info["tenant_id"]

    dry = RAGIndex().backfill_missing_documents(db, dry_run=True)
    assert dry["knowledge_chunks_missing_before"] == 1
    assert dry["chunks_missing_before"] == 1

    # Un drenaje ya en curso del mismo tenant no embebe en paralelo.
    RAGIndex._backfill_tenants.add(tenant_id)
    try:
        ocupado = RAGIndex().backfill_missing_documents(db)
    finally:
        RAGIndex._backfill_tenants.discard(tenant_id)
    assert ocupado["already_running"] is True
    assert ocupado["chunks_indexed"] == 0
    assert ocupado["knowledge_chunks_missing_after"] == 1


def test_relevancia_manda_sobre_jerarquia_de_fuente():
    """Buscar un ticker: el documento DE esa empresa va primero.

    Antes los bonos de jerarquía/estado (0,12 + 0,08) aplastaban el RRF
    (~0,016): un filing SEC ajeno que citaba el símbolo una vez entre
    comparables encabezaba la búsqueda por delante de la carta de
    Biblioteca que trata de la empresa. La fuente oficial debe desempatar
    entre relevancias parecidas, no enterrar el mejor resultado.
    """
    from app.models import Company, Document, DocumentChunk

    db, collection = _db()
    otra = Company(
        ticker="OTRA", name="Otra Co", exchange="TEST", currency="USD",
        sector="Industrials", industry="Test", company_type="standard",
        valuation_model="standard_dcf", special_sources=[],
        special_risks=[], factor_tags=[],
    )
    db.add(otra)
    db.flush()
    filing = Document(
        company_id=otra.id, title="10-K de Otra Co",
        source_type="sec_filing", source_url="https://www.sec.gov/otra",
    )
    db.add(filing)
    db.flush()
    db.add(DocumentChunk(
        document_id=filing.id, chunk_index=0,
        text="Entre los comparables del sector figuran ACME y otras "
             "compañías con modelos de negocio distintos al nuestro.",
    ))
    _doc(
        db, collection, title="Carta sobre ACME", author="Ada Inversora",
        ticker="ACME",
        chunk_text="ACME despliega su constelación: ACME firma contratos, "
                   "ACME financia los satélites y ACME cobra por enlace.",
    )
    db.commit()

    response = UniversalSearchService().search(
        db, "ACME", include_vector=False,
    )
    titles = [row["title"] for row in response["results"]]
    assert titles[0] == "Carta sobre ACME"
    assert "10-K de Otra Co" in titles  # sigue como evidencia, no se oculta


def test_ticker_exacto_puntua_aunque_el_fragmento_no_lo_repita():
    """El documento de la empresa no desaparece si el texto usa su nombre."""
    db, collection = _db()
    _doc(
        db, collection, title="Informe de la constelación", ticker="ACME",
        chunk_text="La compañía firma contratos de enlace directo al móvil.",
    )
    _doc(
        db, collection, title="Notas del sector",
        chunk_text="ACME aparece citada una vez entre los comparables.",
    )
    db.commit()

    response = UniversalSearchService().search(
        db, "ACME", entity_types={"knowledge_chunk"}, include_vector=False,
    )
    titles = [row["title"] for row in response["results"]]
    assert titles[0] == "Informe de la constelación"


def test_busqueda_por_autor_titulo_y_metadatos_sin_coincidencia_en_fragmento():
    """El FTS mira la identidad del documento, no solo el fragmento.

    En PostgreSQL la condición era solo sobre ``chunk.content``: buscar
    al autor, el título o el nombre de fichero no devolvía el documento
    si el fragmento no repetía el término (SQLite lo ocultaba porque
    allí no se filtraba). El candidato debe entrar y puntuar.
    """
    db, collection = _db()
    _doc(
        db, collection, title="Carta a los accionistas", author="Ada Inversora",
        chunk_text="La asignación de capital manda en la casa.",
        metadata={"filename": "carta-accionistas-2019.pdf"},
    )
    _doc(
        db, collection, title="Notas del sector", author="Otra Persona",
        chunk_text="El sector crece con disciplina.",
    )
    db.commit()

    for query in ("inversora", "accionistas", "carta-accionistas-2019"):
        response = UniversalSearchService().search(
            db, query, entity_types={"knowledge_chunk"}, include_vector=False,
        )
        titles = [row["title"] for row in response["results"]]
        assert titles and titles[0] == "Carta a los accionistas", query

    # La lista de documentos también encuentra por metadatos y colección.
    por_fichero = KnowledgeLibraryService.search_documents(
        db, "carta-accionistas-2019"
    )
    assert [item["title"] for item in por_fichero["items"]] == [
        "Carta a los accionistas"
    ]
    por_coleccion = KnowledgeLibraryService.search_documents(db, "cartas")
    assert {item["title"] for item in por_coleccion["items"]} == {
        "Carta a los accionistas", "Notas del sector",
    }


def test_version_sustituida_no_aparece_en_busqueda():
    """is_latest=false es la copia vieja: no es un resultado buscable."""
    db, collection = _db()
    _doc(
        db, collection, title="Carta vigente",
        chunk_text="Disciplina de capital, versión vigente.",
        metadata={"upload": {"is_latest": True}},
    )
    _doc(
        db, collection, title="Carta sustituida",
        chunk_text="Disciplina de capital, versión sustituida.",
        metadata={"upload": {"is_latest": False}},
    )
    db.commit()

    response = UniversalSearchService().search(
        db, "disciplina capital", entity_types={"knowledge_chunk"},
        include_vector=False,
    )
    assert [row["title"] for row in response["results"]] == ["Carta vigente"]
    lista = KnowledgeLibraryService.search_documents(db, "disciplina")
    assert [item["title"] for item in lista["items"]] == ["Carta vigente"]


def test_candidatos_fts_ordenados_antes_del_limite():
    """El límite de candidatos se aplica tras ordenar, no sobre un
    subconjunto arbitrario: la sentencia lleva ORDER BY determinista
    (rango FTS en PostgreSQL, id como desempate)."""
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.models import KnowledgeChunk

    class _Bind:
        class dialect:
            name = "postgresql"

    class _Db:
        bind = _Bind()

    statement = UniversalSearchService._fts_columns(
        select(KnowledgeChunk),
        [KnowledgeChunk.content, KnowledgeChunk.section_title],
        "capital",
        _Db(),
        order_by=KnowledgeChunk.id,
    ).limit(300)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "ts_rank" in sql
    assert sql.index("ORDER BY") < sql.index("LIMIT")
    assert "concat_ws" in sql


def test_url_language_and_section_survive_final_ranking():
    db, collection = _db()
    document, chunk = _doc(db, collection, title="Carta sintética",
                           source_url="https://example.invalid/fundnotes", ticker="ACME",
                           chunk_text="Capital y gestión.", metadata={"filename": "manuscript.pdf"})
    document.language = "nl"
    chunk.section_title = "Pensioenplanning"
    db.commit()
    for query in ("fundnotes", "nl", "Pensioenplanning", "manuscript", "ACME", "capital fundnotes"):
        response = UniversalSearchService().search(
            db, query, entity_types={"knowledge_chunk"}, include_vector=False,
        )
        assert [row["entity_id"] for row in response["results"]] == [chunk.id], query


def test_postgres_text_lane_matches_migration_gin_and_identity_lane_is_bounded():
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    class _Bind:
        class dialect:
            name = "postgresql"

    captured = []

    class _Result:
        def all(self):
            return [(1, 0.5)]

    class _Db:
        bind = _Bind()

        def execute(self, statement):
            captured.append(statement)
            return _Result()

    service = UniversalSearchService()
    service._lane_rows_with_deadline = lambda db, lane, timeout: (captured.append(lane), ([(2, 0.7)], False))[1]
    statement = service._indexed_fts_with_identity(
        select(KnowledgeChunk, KnowledgeDocument).join(KnowledgeDocument),
        KnowledgeChunk.content, [KnowledgeChunk.section_title, KnowledgeDocument.source_url],
        "capital fundnotes", _Db(), row_id=KnowledgeChunk.id,
    )
    lanes = [str(x.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})) for x in captured]
    assert len(lanes) == 2 and all("LIMIT 300" in lane for lane in lanes)
    assert "to_tsvector('simple', coalesce(knowledge_chunks.content, '')) @@ " in lanes[0]
    assert "CASE WHEN" in lanes[1] and "knowledge_documents.source_url" in lanes[1]
    sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "fts_best" in sql


def test_postgres_negation_prefilters_with_gin_but_verifies_both_columns_before_limits():
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    class _Bind:
        class dialect:
            name = "postgresql"

    captured = []

    class _Result:
        def all(self):
            return [(1, 0.5)]

    class _Db:
        bind = _Bind()

        def execute(self, statement):
            captured.append(statement)
            return _Result()

    service = UniversalSearchService()
    service._lane_rows_with_deadline = lambda db, lane, timeout: (captured.append(lane), ([(2, 0.7)], False))[1]
    service._indexed_fts_with_identity(
        select(KnowledgeChunk, KnowledgeDocument).join(KnowledgeDocument),
        KnowledgeChunk.content, [KnowledgeDocument.title], "capital -borrador", _Db(),
        row_id=KnowledgeChunk.id,
    )
    body_lane, identity_lane = [
        str(x.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for x in captured
    ]
    assert "to_tsvector('simple', coalesce(knowledge_chunks.content, '')) @@ CAST(nullif(nullif(querytree(" in body_lane
    for lane in (body_lane, identity_lane):
        predicate = lane.split("LIMIT 300", 1)[0]
        assert " || to_tsvector('simple', concat_ws" in predicate
        assert "@@ websearch_to_tsquery('simple', 'capital -borrador')" in predicate


def test_busqueda_ticker_es_entidad_no_subcadena_ni_mencion():
    """Buscar un ticker devuelve primero los documentos DE la empresa.

    Re-test Biblioteca: «ASTS» devolvía 63 documentos porque el ILIKE
    por subcadena casa «asts» dentro de «forecasts/contrasts» en
    cartas genéricas, y las partes de la tesis salían 4-3-2-1 por
    fecha de ingesta. Regla general para cualquier ticker: infijo no
    es coincidencia, ticker exacto primero, partes en orden y
    menciones de pasada al final ordenadas por nº de menciones.
    """
    db, collection = _db()
    for parte in (4, 3, 2, 1):  # se ingieren en ese orden
        _doc(
            db, collection, title=f"Tesis CAST, parte {parte}", ticker="CAST",
            document_type="own_thesis",
            chunk_text="La constelación firma contratos de enlace directo.",
        )
    _doc(
        db, collection, title="Carta genérica de mercado",
        author="Howard Ejemplo",
        chunk_text="Our forecasts and broadcast contrasts lasted years.",
    )
    _doc(
        db, collection, title="Notas del sector",
        chunk_text="CAST aparece citada una vez entre los comparables.",
    )
    _doc(
        db, collection, title="Informe de comparables",
        chunk_text="CAST compite con CAST en precio; CAST firma y CAST cobra.",
    )
    db.commit()

    resultado = KnowledgeLibraryService.search_documents(db, "CAST")
    titulos = [item["title"] for item in resultado["items"]]
    assert titulos == [
        "Tesis CAST, parte 1",
        "Tesis CAST, parte 2",
        "Tesis CAST, parte 3",
        "Tesis CAST, parte 4",
        "Informe de comparables",  # más menciones reales que la nota
        "Notas del sector",
    ]
    # La carta genérica solo casaba como infijo: fuera también del total.
    assert resultado["total"] == 6


def test_fragmentos_llevan_chunk_index_y_la_entidad_encabeza():
    """El fragmento sabe su posición y el documento de la empresa va
    primero aunque su texto no repita el símbolo."""
    db, collection = _db()
    _doc(
        db, collection, title="Carta genérica", author="Howard Ejemplo",
        chunk_text="ACME se cita una vez entre muchos comparables del sector.",
    )
    _doc(
        db, collection, title="Informe de la constelación", ticker="ACME",
        chunk_text="La compañía firma contratos de enlace directo al móvil.",
    )
    db.commit()

    response = UniversalSearchService().search(
        db, "ACME", entity_types={"knowledge_chunk"}, include_vector=False,
    )
    assert response["results"][0]["title"] == "Informe de la constelación"
    assert response["results"][0]["metadata"]["chunk_index"] == 0
