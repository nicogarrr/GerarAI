"""Preguntas sobre doctrina con citas rehidratadas desde la biblioteca del tenant."""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from urllib.parse import quote, urlsplit, urlunsplit

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import current_language
from app.llm import LLMRequest, Message, ResponseFormat
from app.llm.chat_provider import create_chat_llm_provider
from app.llm.json import parse_json_response
from app.llm.model_aliases import is_owner_approved_model
from app.models import KnowledgeChunk, KnowledgeDocument
from app.services import knowledge_analysis
from app.services.llm_output_guard import inspect_text
from app.services.prompt_registry import get_prompt

_PROMPT = get_prompt("knowledge_chat", allow_remote=False)


def _prompt():
    """i18n B: resuelve el prompt en el idioma activo de la peticion.

    La constante de modulo queda en espanol (los tests la fijan); cada
    llamada pasa por ``get_prompt`` para heredar el idioma del scope.
    """
    return get_prompt("knowledge_chat", allow_remote=False)


logger = logging.getLogger(__name__)
STOP = frozenset([
    "que", "qué", "dice", "dicen", "sobre", "de", "del", "la", "el", "los", "las", "un", "una", "y", "en", "por", "para", "como", "cómo", "what", "does", "say", "about", "the", "and", "on", "is", "a", "an", "investment", "investing", "inversión", "inversor", "cartas", "carta", "biblioteca", "buffett", "magallanes",
    # Palabras corrientes de pregunta: sin ellas un solo termino generico
    # ("sentido", "tiene") recupera fragmentos irrelevantes.
    "tiene", "tienen", "tenemos", "sentido", "cuándo", "cuando", "hace", "hacen",
    "puede", "pueden", "podemos", "debe", "deben", "debería", "quiero", "saber",
    "mejor", "peor", "bueno", "buena", "buenos", "momento", "cosa", "cosas",
    "importante", "importantes", "según", "segun", "forma", "manera", "caso",
    "casos", "vez", "veces", "hay", "más", "mas", "muy", "cada", "siempre",
    "nunca", "porque", "entre", "desde", "hasta", "donde", "dónde", "cuales",
    "cuáles", "cual", "cuál", "son", "ser", "es", "está", "están", "unos",
    "unas", "este", "esta", "esto", "ese", "esa", "eso", "piensa", "piensan",
])

# Puente ES->EN sin LLM: gran parte del corpus (Buffett, Marks, Munger) esta
# en ingles y una pregunta en castellano no la alcanza por texto. Frases
# primero (margen de seguridad), luego palabras sueltas.
_ES_EN_GLOSSARY: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("margen de seguridad", ("margin of safety",)),
    ("circulo de competencia", ("circle of competence",)),
    ("círculo de competencia", ("circle of competence",)),
    ("flujo de caja", ("cash flow",)),
    ("valor intrinseco", ("intrinsic value",)),
    ("valor intrínseco", ("intrinsic value",)),
    ("recomprar", ("repurchase", "buyback")),
    ("recompras", ("repurchase", "buyback")),
    ("recompra", ("repurchase", "buyback")),
    ("acciones", ("share", "stock")),
    ("accion", ("share", "stock")),
    ("beneficio", ("earnings", "profit")),
    ("beneficios", ("earnings", "profit")),
    ("deuda", ("debt",)),
    ("dividendo", ("dividend",)),
    ("dividendos", ("dividend",)),
    ("valoracion", ("valuation",)),
    ("valoración", ("valuation",)),
    ("negocio", ("business",)),
    ("negocios", ("business",)),
    ("precio", ("price",)),
    ("riesgo", ("risk",)),
    ("foso", ("moat",)),
    ("calidad", ("quality",)),
    ("crecimiento", ("growth",)),
    ("gestor", ("manager",)),
    ("gestores", ("manager",)),
    ("cartera", ("portfolio",)),
    ("invertir", ("invest",)),
    ("inversion", ("invest",)),
    ("inversión", ("invest",)),
    ("tesis", ("thesis",)),
    ("resultados", ("results", "earnings")),
    ("empresa", ("company", "business")),
    ("empresas", ("company", "business")),
    ("barato", ("cheap",)),
    ("barata", ("cheap",)),
    ("largo plazo", ("long term", "long-term")),
    ("contable", ("accounting",)),
    ("contabilidad", ("accounting",)),
    ("mercado", ("market",)),
)


def _terms(question: str) -> list[str]:
    base = [w for w in re.findall(r"\w+", question.lower()) if len(w) > 2 and w not in STOP]
    expanded = list(base)
    # Flexion: la pregunta dice "recomprar" y la carta dice "recompras".
    for word in base:
        for ending in ("ar", "er", "ir", "ando", "iendo"):
            if word.endswith(ending) and len(word) - len(ending) >= 4:
                expanded.append(word[: -len(ending)])
                break
    folded_question = _fold(question)
    for spanish, english in _ES_EN_GLOSSARY:
        if spanish in folded_question or spanish in base:
            expanded.extend(english)
    return list(dict.fromkeys(expanded))[:16]


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _phrase_priority(question: str, terms: list[str]):
    """Los fragmentos con la frase exacta ("margin of safety") van antes del tope de
    120 candidatos: con terminos sueltos comunes ("margen", "seguridad") el orden por
    id los dejaba fuera. Solo reordena candidatos, no relaja ningun filtro."""
    folded = _fold(question)
    phrases = [t for t in terms if " " in t]
    phrases += [es for es, _ in _ES_EN_GLOSSARY if " " in es and es in folded]
    phrases = list(dict.fromkeys(phrases))
    if not phrases:
        return KnowledgeChunk.id * 0
    return case((or_(*[KnowledgeChunk.content.icontains(p, autoescape=True) for p in phrases]), 0), else_=1)


def retrieve(db: Session, question: str, *, scope: str, author: str | None = None,
             document_id: int | None = None, collection_id: int | None = None,
             ticker: str | None = None) -> tuple[list, str]:
    from app.services.retrieval_diagnostics import log_library_modes

    tenant = db.info.get("tenant_id")
    if tenant is None:
        log_library_modes(0, 0, 0)
        return [], "sin_datos"
    # Base comun de la lectura: estado y filtros de alcance/obra. El tenant se
    # anade solo en la rama privada; la semantica puede sumar el corpus publico.
    # Los documentos sin versionado siguen siendo visibles (NULL); filtrar
    # antes del límite evita que las versiones retiradas consuman candidatos.
    current_version = KnowledgeDocument.metadata_["upload"]["is_latest"].as_boolean().is_not(False)
    statement = select(KnowledgeChunk, KnowledgeDocument).join(
        KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id
    ).where(KnowledgeDocument.status == "ready", current_version)
    if scope == "letters":
        statement = statement.where(KnowledgeDocument.document_type == "fund_letter")
    if author:
        statement = statement.where(KnowledgeDocument.author == author)
    if document_id:
        statement = statement.where(KnowledgeDocument.id == document_id)
    if collection_id:
        statement = statement.where(KnowledgeDocument.collection_id == collection_id)
    if ticker:
        # Filtro por empresa (W-G7): solo documentos enlazados a ese ticker
        # (normalizado en mayusculas por normalize_knowledge_ticker).
        statement = statement.where(KnowledgeDocument.ticker == ticker)
    # Una coleccion concreta es un limite duro: nunca se completa con el
    # catalogo publico. Sin coleccion, la semantica busca tenant OR publico;
    # el privado de otro tenant lo corta la verificacion SQL de abajo.
    include_public = collection_id is None
    own_statement = statement.where(
        KnowledgeChunk.tenant_id == tenant, KnowledgeDocument.tenant_id == tenant
    )
    # El lookup de tenant del request puede haber abierto ya una transacción.
    # Esta operación es de solo lectura: cerrar ANTES del embedder/Qdrant.
    db.rollback()
    ids = []
    # Sin puerta por flag: la busqueda vectorial legacy siempre se intenta y
    # RAGIndex.search devuelve [] si el indice no responde; el respaldo
    # lexico SQL de abajo cubre. Ver unified_retrieval (la frontera unificada
    # con el v2 verificado vive en el chat general; aqui el contrato de filas
    # SQL de la biblioteca no admite pasajes v2 sin documento equivalente).
    from app.services.rag import RAGIndex
    try:
        hits = RAGIndex().search(
            question, tenant_id=tenant, entity_type="knowledge_chunk", limit=40,
            include_public=include_public,
        )
    except Exception as exc:
        logger.warning("Knowledge retrieval unavailable: %s", type(exc).__name__)
        hits = []
    ids = [h.get("entity_id") for h in hits if isinstance(h.get("entity_id"), int)]
    # Solo tras terminar todo el I/O vectorial se abre la lectura SQL.
    terms = _terms(question)
    lexical = []
    if terms:
        lexical = list(db.execute(own_statement.where(or_(
            *[KnowledgeChunk.content.icontains(term, autoescape=True) for term in terms]
        )).order_by(_phrase_priority(question, terms), KnowledgeChunk.id).limit(120)).all())
        covered = sorted(
            (
                # Una frase exacta ("margin of safety") pesa mas que dos palabras sueltas.
                (sum((2 if " " in t else 1) for t in terms if _fold(t) in _fold(row[0].content)), row)
                for row in lexical
            ),
            key=lambda item: -item[0],
        )
        best = covered[0][0] if covered else 0
        if best >= 2:
            # Un solo termino comun no basta: sin este suelo la respuesta a
            # "cuando tiene sentido recomprar acciones" era un fragmento sobre
            # camiones que solo compartia una palabra generica.
            covered = [item for item in covered if item[0] >= 2]
        lexical = [row for _, row in covered]
    semantic = []
    if ids:
        if include_public:
            # Los ids vienen de un filtro Qdrant tenant OR public_shared; la
            # puerta real se revalida aqui contra Postgres (defensa en
            # profundidad): propio del tenant, o publico redistribuible.
            from app.services.knowledge_library_service import (
                is_publicly_shareable_knowledge_doc,
            )

            candidates = db.execute(
                statement.where(KnowledgeChunk.id.in_(ids))
                .execution_options(include_all_tenants=True)
            ).all()
            verified = {
                c.id: (c, d)
                for c, d in candidates
                if (c.tenant_id == tenant and d.tenant_id == tenant)
                or (c.tenant_id == d.tenant_id and is_publicly_shareable_knowledge_doc(d))
            }
        else:
            verified = {
                c.id: (c, d)
                for c, d in db.execute(own_statement.where(KnowledgeChunk.id.in_(ids))).all()
            }
        semantic = [verified[i] for i in ids if i in verified]
    # Alternar conserva resultados semánticos y lexicales; no lee el texto del vector como evidencia.
    chosen = []
    seen = set()
    for i in range(max(len(semantic), min(len(lexical), 6))):
        for group in (semantic, lexical):
            if i < len(group) and group[i][0].id not in seen:
                chosen.append(group[i])
                seen.add(group[i][0].id)
            if len(chosen) >= 6:
                log_library_modes(len(semantic), len(lexical), len(chosen))
                return chosen, "semantica_y_texto" if semantic else "solo_texto"
    if chosen:
        log_library_modes(len(semantic), len(lexical), len(chosen))
        return chosen, "semantica_y_texto" if semantic else "solo_texto"
    # Fallback de solo lectura al catálogo público verificado (metadata.public is True
    # y licencia explícita) solo si el tenant no obtuvo fragmentos propios ni filtró por
    # colección privada. Nunca filtra libros privados, notas ni own_thesis.
    if terms and collection_id is None:
        from app.services.knowledge_library_service import (
            PUBLIC_KNOWLEDGE_DOCUMENT_TYPES,
            is_publicly_shareable_knowledge_doc,
        )

        shared_stmt = (
            select(KnowledgeChunk, KnowledgeDocument)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.knowledge_document_id)
            .where(
                KnowledgeDocument.status == "ready",
                current_version,
                KnowledgeDocument.document_type.in_(sorted(PUBLIC_KNOWLEDGE_DOCUMENT_TYPES)),
            )
            .execution_options(include_all_tenants=True)
        )
        if scope == "letters":
            shared_stmt = shared_stmt.where(KnowledgeDocument.document_type == "fund_letter")
        if author:
            shared_stmt = shared_stmt.where(KnowledgeDocument.author == author)
        if document_id:
            shared_stmt = shared_stmt.where(KnowledgeDocument.id == document_id)
        if ticker:
            shared_stmt = shared_stmt.where(KnowledgeDocument.ticker == ticker)
        shared_candidates = list(
            db.execute(
                shared_stmt.where(
                    or_(*[KnowledgeChunk.content.icontains(term, autoescape=True) for term in terms])
                )
                .order_by(_phrase_priority(question, terms), KnowledgeChunk.id)
                .limit(120)
            ).all()
        )
        shared_scored = sorted(
            (
                (sum((2 if " " in t else 1) for t in terms if _fold(t) in _fold(row[0].content)), row)
                for row in shared_candidates
                if is_publicly_shareable_knowledge_doc(row[1])
            ),
            key=lambda item: -item[0],
        )
        if shared_scored and shared_scored[0][0] >= 2:
            shared_scored = [item for item in shared_scored if item[0] >= 2]
        log_library_modes(0, len(shared_scored), min(len(shared_scored), 6))
        return [row for _, row in shared_scored[:6]], "solo_texto"
    log_library_modes(len(semantic), len(lexical), len(chosen))
    return chosen, "semantica_y_texto" if semantic else "solo_texto"


_SKIP_PROSE_GUARD_KEYS = frozenset({"quote", "quotes", "source_url", "title", "author", "citation", "citations"})


def _iter_strings(node: object):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            if k in _SKIP_PROSE_GUARD_KEYS:
                continue
            yield from _iter_strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _iter_strings(v)


def build_citation_deep_link(
    *,
    source_url: str | None = None,
    chunk_id: int | str | None = None,
    page_start: int | None = None,
    thesis_version: int | str | None = None,
    ticker: str | None = None,
    cik: str | None = None,
    accession: str | None = None,
) -> str | None:
    """Construye una URL deep-link segura con ``#page=``, ``#chunk-``,
    ``thesis_version`` o URL de índice SEC EDGAR cuando hay metadatos.
    """
    base: str | None = None
    raw = (source_url or "").strip()
    if raw:
        try:
            parsed_raw = urlsplit(raw)
        except ValueError:
            parsed_raw = None
        if parsed_raw is not None and (
            (parsed_raw.scheme in {"http", "https"} and parsed_raw.hostname and not parsed_raw.username)
            or (not parsed_raw.scheme and not parsed_raw.netloc and raw.startswith("/research/"))
        ):
            base = raw

    if base is None and cik and accession:
        digits = "".join(ch for ch in str(cik) if ch.isdigit())
        acc = str(accession).strip()
        if digits and int(digits) and acc:
            from app.services.sec_filing_evidence import derive_index_url

            base = derive_index_url(digits, acc)

    if base is None and ticker and thesis_version is not None:
        clean_ticker = str(ticker).strip().upper()
        if clean_ticker:
            base = f"/research/{quote(clean_ticker, safe='')}?view=tesis"

    if base is None:
        return None

    parsed = urlsplit(base)
    query = parsed.query
    if thesis_version is not None and "thesis_version=" not in query:
        param = f"thesis_version={quote(str(thesis_version), safe='')}"
        query = f"{query}&{param}" if query else param

    fragment = parsed.fragment
    if not fragment:
        if type(page_start) is int and page_start >= 1:
            fragment = f"page={page_start}"
        elif chunk_id is not None and str(chunk_id).strip():
            fragment = f"chunk-{str(chunk_id).strip()}"

    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, fragment))


def _citation(chunk, document, quote: str) -> dict:
    chunk_meta = getattr(chunk, "metadata_", None) or {}
    doc_meta = getattr(document, "metadata_", None) or {}
    locator = getattr(chunk, "source_locator", None) or {}
    pages = {b.get("page") for b in chunk_meta.get("block_metadata", [])
             if isinstance(b, dict) and isinstance(b.get("page"), int)}
    page = chunk.page_number if len(pages) <= 1 else None
    raw_page_start = page if type(page) is int else locator.get("page_start") or chunk_meta.get("page_start")
    page_start = raw_page_start if type(raw_page_start) is int and raw_page_start >= 1 else None
    thesis_version = (
        doc_meta.get("thesis_version")
        or doc_meta.get("thesis_version_id")
        or locator.get("thesis_version")
    )
    deep_link = build_citation_deep_link(
        source_url=document.source_url,
        chunk_id=chunk.id,
        page_start=page_start,
        thesis_version=thesis_version,
        ticker=getattr(document, "ticker", None) or doc_meta.get("ticker"),
        cik=doc_meta.get("cik") or locator.get("cik"),
        accession=(
            doc_meta.get("accession")
            or doc_meta.get("accession_number")
            or locator.get("accession")
            or locator.get("accession_number")
        ),
    )
    # Version ID for an automatically indexed thesis only. Never infer one from a title.
    version_id = doc_meta.get("thesis_version_id")
    version_ref = {"thesis_version_id": version_id} if (
        document.document_type == "own_thesis" and doc_meta.get("auto") == "thesis"
        and type(version_id) is int and version_id > 0
        and type(doc_meta.get("thesis_version")) is int and doc_meta["thesis_version"] > 0
        and doc_meta.get("ticker") and doc_meta["ticker"] == getattr(document, "ticker", None)
    ) else {}
    return {**version_ref, "chunk_id": chunk.id, "document_id": document.id, "title": document.title,
            "author": document.author, "page_number": page,
            "chunk_index": chunk.chunk_index, "quote": quote, "source_url": deep_link,
            "publication_date": document.publication_date.isoformat() if document.publication_date else None,
            "document_type": document.document_type}


def degraded_analysis(result: dict) -> dict:
    """Sin análisis válido: solo los fragmentos recuperados, dicho con claridad."""
    result.pop("analysis", None)
    result.update(status="fragmentos", message="El análisis estructurado no está disponible ahora mismo. Estos son los fragmentos más relacionados de la biblioteca.")
    return result


def _verified_library_sources(
    db: Session, question: str, *, scope: str, author: str | None, ticker: str | None,
    diagnostics: dict | None = None,
) -> dict[int, dict]:
    from app.services.knowledge_rag.domain import DocType
    from app.services.knowledge_rag.store import SearchFilters
    from app.services.library_context import expand_query_en
    from app.services.unified_retrieval import retrieve_unified

    tenant_id = db.info.get("tenant_id")
    if type(tenant_id) is not int or tenant_id <= 0:
        return {}
    filters = SearchFilters(
        corpus="any", authors=(author,) if author else (), ticker=ticker,
        doc_types=(DocType.LETTER.value,) if scope == "letters" else (), include_public=True,
    )
    db.rollback()
    expanded = expand_query_en(question)
    result = retrieve_unified(
        question, db=db, tenant_id=tenant_id, limit=6, filters=filters,
        include_lexical=False, legacy_search=lambda *_: [],
        query_variants=[expanded] if expanded else [],
    )
    if diagnostics is not None:
        # CBR-04 (resto): una pata caída (denso/sparse/rerank/traducción) o
        # pasajes descartados por no verificar no pueden desaparecer porque
        # otra pata sí aportó fuentes: la búsqueda fue parcial y se declara.
        # La abstención no es una caída: sin fuentes ya se declara abajo.
        codes = [c for c in result.degraded if not c.endswith("_abstained")]
        if result.dropped_unverified:
            codes.append("knowledge_rag_v2_unverified_dropped")
        diagnostics["degraded"] = list(dict.fromkeys(codes))
    sources = {}
    for passage in result.passages:
        if not (
            passage.origin == "knowledge_rag_v2" and passage.verified
            and passage.verification == "citation_hash" and passage.point_id
            and type(passage.source_id) is int and passage.source_id > 0
        ):
            continue
        text = passage.text[:2200]
        # The model gets a request-local numeric key. The citation sent to the
        # client retains the actual v2 point and source IDs, not a SQL chunk ID.
        sources[len(sources) + 1] = {"text": text, "citation": {
            "source_kind": "knowledge_rag_v2", "source_id": passage.source_id,
            "chunk_id": passage.point_id, "document_id": None, "chunk_index": None,
            "title": passage.title or "Documento de Biblioteca", "author": passage.author,
            "page_number": passage.page_number, "quote": text,
            "source_url": build_citation_deep_link(source_url=passage.source_uri, page_start=passage.page_number),
            "publication_date": passage.published_date, "document_type": passage.doc_type or "",
        }}
    return sources


async def ask_library(db: Session, question: str, *, scope: str = "letters",
                      author: str | None = None, document_id: int | None = None,
                      collection_id: int | None = None, mode: str = "respuesta", provider=None,
                      ticker: str | None = None) -> dict:
    sources = {}
    degraded: list[str] = []
    # Never broaden a pinned document or private collection to the full index.
    # Migrated v2 sources do not all carry a trustworthy legacy document ID.
    if document_id is None and collection_id is None and getattr(get_settings(), "knowledge_rag_enabled", False):
        diagnostics: dict = {}
        try:
            sources = _verified_library_sources(
                db, question, scope=scope, author=author, ticker=ticker, diagnostics=diagnostics,
            )
        except Exception as exc:  # noqa: BLE001 - keep the SQL/legacy fallback
            logger.warning("Verified Library retrieval unavailable: %s", type(exc).__name__)
        degraded.extend(diagnostics.get("degraded", []))
        if not sources:
            # CBR-04: v2 encendido sin fuentes verificadas (caído, vacío o
            # abstención) y respaldo legacy: búsqueda parcial declarada,
            # nunca presentada como completa.
            if "knowledge_rag_v2" not in degraded:
                degraded.append("knowledge_rag_v2")
    retrieval = "knowledge_rag_v2"
    if not sources:
        rows, retrieval = retrieve(db, question, scope=scope, author=author,
                                  document_id=document_id, collection_id=collection_id,
                                  ticker=ticker)
        # Los modelos solo pueden citar el texto efectivamente enviado.
        sources = {c.id: {"text": c.content[:2200], "citation": _citation(c, d, c.content[:2200])} for c, d in rows}
    result = {"status": "sin_datos", "kind": "doctrina", "mode": mode, "retrieval": retrieval, "answers": [],
              "degraded": degraded,
              "message": "No hay fragmentos de la biblioteca para esta pregunta."}
    if not sources:
        db.rollback()
        return result
    # Termina la lectura antes de esperar al LLM: no retiene una conexión del pool.
    db.rollback()
    fallback = [{"text": None, "citation": source["citation"]} for source in sources.values()]
    result.update(status="fragmentos", answers=fallback,
                  message="Fragmentos encontrados. Síntesis no disponible.")
    if mode == "analisis":
        degraded_analysis(result)
    try:
        if provider is None:
            settings = get_settings()
            model = settings.opencode_go_model
            if not is_owner_approved_model(model, settings):
                result["message"] = (
                    "Fragmentos encontrados. Sintesis no disponible: el modelo "
                    "configurado para la biblioteca no es un modelo aprobado "
                    "(free verificado o suscripcion Go)."
                )
                return result
            # Ni overrides ni el fallback de OpenCode pueden salir de los
            # modelos aprobados (free verificado o Go del dueno). La cadena de
            # chat (OpenCode -> Groq -> Gemini) sí: sin ella, un 403 dejaba el
            # análisis siempre degradado.
            settings = settings.model_copy(update={"llm_model_overrides": {}, "opencode_go_fallback_model": ""})
            provider = create_chat_llm_provider(settings)
        else:
            model = "space-bunny-free"
        if mode == "analisis":
            response = await provider.complete(LLMRequest(
                model=model, task="chat", temperature=0, max_tokens=2600,
                metadata=knowledge_analysis.current_prompt().trace_metadata(),
                messages=[Message(role, content) for role, content in knowledge_analysis.build_messages(question, sources)],
                response_format=ResponseFormat.json_object()))
            if response.degraded:
                return degraded_analysis(result)
            analysis = knowledge_analysis.validate(parse_json_response(response.text), sources)
            if analysis is None:
                return degraded_analysis(result)
            # Son notas del servidor, no prosa del modelo. No deben hacer que
            # una respuesta inglesa parezca una mezcla de idiomas.
            analysis_text = " ".join(
                value for key, field in analysis.items()
                if key not in {"aviso", "probabilidades"}
                for value in _iter_strings(field)
            )
            if inspect_text(analysis_text, expected_language=current_language()):
                return degraded_analysis(result)
            result.update(status="ok", answers=[], analysis=analysis, message=None)
            return result
        response = await provider.complete(LLMRequest(
            model=model, task="chat", temperature=0, max_tokens=1600,
            metadata=_prompt().trace_metadata(),
            messages=[Message("system", _prompt().text),
                      Message("user", json.dumps({"question": question, "sources": [{"chunk_id": i, "text": source["text"], "author": source["citation"]["author"], "title": source["citation"]["title"]} for i, source in sources.items()]}, ensure_ascii=False))],
            response_format=ResponseFormat.json_object()))
        if response.degraded:
            return result
        payload = parse_json_response(response.text)
        if not isinstance(payload, dict) or not isinstance(payload.get("answers"), list):
            return result
        answers = []
        dropped = 0
        reasons: dict[str, int] = {}

        def drop(reason: str) -> None:
            nonlocal dropped
            dropped += 1
            reasons[reason] = reasons.get(reason, 0) + 1

        for item in payload.get("answers", [])[:6]:
            if not isinstance(item, dict):
                drop("item_no_objeto")
                continue
            # Los modelos devuelven a menudo chunk_id como cadena ("3" en vez
            # de 3): se acepta el entero literal, nunca un redondeo ni un float.
            raw_id = item.get("chunk_id")
            if isinstance(raw_id, str) and raw_id.isdecimal():
                raw_id = int(raw_id)
            if type(raw_id) is not int:
                drop("chunk_id_invalido")
                continue
            source = sources.get(raw_id)
            text = item.get("text")
            if not source:
                drop("chunk_id_no_enviado")
                continue
            if not isinstance(text, str):
                drop("texto_no_cadena")
                continue
            quote = knowledge_analysis.clean_quote(item.get("quote"), source["text"])
            if quote is None:
                drop("cita_no_literal_o_longitud")
                continue
            if not 1 <= len(text) <= 1400:
                drop("texto_longitud")
                continue
            # Cifras nuevas se rechazan en vez de presentarlas como verificadas.
            if not knowledge_analysis.quoted_figures_supported(text, quote):
                drop("cifras_fuera_de_la_cita")
                continue
            if inspect_text(text, expected_language=current_language()):
                drop("idioma_o_corrupcion")
                continue
            answers.append({"text": text, "citation": {**source["citation"], "quote": quote}})
        if answers:
            result.update(status="ok", answers=answers, message=None)
        elif payload.get("answers"):
            # El modelo respondio pero nada supero la verificacion de citas:
            # se dice, distinto de un fallo del proveedor o de cuota.
            logger.warning("Knowledge chat: %s respuestas descartadas en verificacion motivos=%s", dropped, reasons)
            result["message"] = (
                "Fragmentos encontrados. El modelo respondio pero sus respuestas "
                "no superaron la verificacion de citas. Los fragmentos citados "
                "son literales y siguen siendo validos."
            )
        elif payload.get("answers") == []:
            result.update(status="sin_datos", answers=[], message="Los fragmentos encontrados no responden a esta pregunta.")
    except Exception as exc:
        logger.warning("Knowledge chat synthesis unavailable: %s", type(exc).__name__)
        if mode == "analisis":
            return degraded_analysis(result)
        result["message"] = (
            "Fragmentos encontrados. Sintesis no disponible ahora mismo: el "
            "proveedor del modelo no respondio. Los fragmentos citados son "
            "literales y siguen siendo validos."
        )
    return result
