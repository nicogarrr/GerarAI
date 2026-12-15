"""Frontera unica de recuperacion (RAG unificado).

Resuelve la contradiccion documentada en ``docs/knowledge-rag.md``: dos
indices respondian por caminos distintos y ninguno llegaba a todo el chat.

* ``knowledge_rag_v2`` (e5-large 1024 + BM25 + reranker opcional, coleccion
  propia): lo sirve ``search_knowledge`` con citas verificadas por hash y
  abstencion sin citas. Es el camino que el frontend NO usaba: la biblioteca
  (``/api/knowledge/chat``) y el chat general recuperaban doctrina desde el
  indice legacy.
* ``portfolio_research_documents`` (MiniLM 384 + BM25, RRF k=60): lo sirve
  ``RAGIndex`` y es donde viven los 8.733 chunks de la biblioteca de doctrina
  (``KnowledgeChunk`` en Postgres). Sus citas NO se verifican por hash: el
  texto de evidencia se rehidrata desde Postgres y el punto Qdrant solo
  ordena candidatos.

Esta frontera consulta los dos indices (mas el respaldo lexico SQL) en un
solo orden — conocimiento verificado primero, legacy despues, lexico al
final —, deduplica por texto normalizado y devuelve pasajes con su
procedencia y su nivel de verificacion. Nunca devuelve ``[]`` en silencio:
si una pata falla o se salta, queda en ``notes`` y el llamante decide si
abstenerse (``abstain=True`` solo cuando no hay ningun pasaje).

Kill-switch (no puerta): ``KNOWLEDGE_RAG_ENABLED`` solo gobierna la pata de
conocimiento v2, y va APAGADO por defecto: el piloto de 2026-12-07
(``evals/rag/knowledge_pilot/``) no pasa ``citation_precision`` ni
``abstencion``, asi que la pata v2 se enciende solo tras un piloto aprobado.
Apagarla no cambia el comportamiento del camino legacy: los kill-switches
operativos del legacy siguen siendo ``CAVAAI_ENABLE_VECTOR_CHAT`` (chat) y
``CAVAAI_ENABLE_VECTOR_SEARCH`` (busqueda), que se leen como antes. La
ingesta vectorial legacy (``CAVAAI_ENABLE_VECTOR_INGEST``) sigue siendo
opt-in y no es de este modulo.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

logger = logging.getLogger(__name__)

Origin = Literal["knowledge_rag_v2", "legacy_vector", "lexical"]

# Verificacion honesta de cada pasaje: solo el conocimiento v2 verifica la
# cita por hash contra el padre; el legacy ordena por vector y el texto se
# rehidrata desde Postgres en el llamante; el lexico sale directo de SQL.
Verification = Literal["citation_hash", "qdrant_payload", "sql_lexical"]


@dataclass(frozen=True)
class RetrievedPassage:
    """Un pasaje recuperado, con su procedencia y su verificacion.

    ``text`` es el texto que el llamante puede citar: la cita literal
    verificada (v2), el texto del payload Qdrant (legacy, sin verificar: el
    llamante debe rehidratar desde Postgres antes de usarlo como evidencia)
    o el fragmento SQL (lexico). ``label`` es el id estable de cita
    (``kr:<point_id>`` o ``kc:<chunk_id>``); ``entity_id``/``point_id`` solo
    existen en la pata legacy, para la rehidratacion SQL.
    """

    origin: Origin
    text: str
    title: str | None = None
    author: str | None = None
    source_uri: str | None = None
    label: str = ""
    verified: bool = False
    verification: Verification = "qdrant_payload"
    scores: dict[str, float | None] = field(default_factory=dict)
    language: str | None = None
    doc_type: str | None = None
    page_number: int | None = None
    chunk_index: int | None = None
    knowledge_document_id: int | None = None
    source_id: int | str | None = None
    entity_id: int | None = None
    point_id: str | None = None
    as_of: str | None = None
    published_date: str | None = None
    # Contexto del padre (v2): el texto amplio que rodea la cita, para el prompt.
    context: str | None = None


@dataclass
class UnifiedResult:
    passages: list[RetrievedPassage] = field(default_factory=list)
    abstain: bool = True
    origins: list[Origin] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    dropped_unverified: int = 0
    # Patas no disponibles total o parcialmente en esta consulta (p. ej.
    # "legacy_vector"). Senal estructurada de degradacion: el llamante no
    # tiene que parsear ``notes`` para distinguir "sin evidencia" de "pata
    # caida". Una pata omitida por configuracion (kill-switch, sin sesion)
    # NO es degradacion y no aparece aqui.
    degraded: list[str] = field(default_factory=list)
    # Patas verificadas que CORRIERON y se abstuvieron (0 pasajes sobre el
    # corte, A21): la abstencion de la v2 es informacion, no ausencia de
    # busqueda. Medido en prod 2026-12-12: «¿Que dice Buffett sobre el
    # margen de seguridad?» puntua top -3,43 en el reranker (corte 2,0) y
    # la pata legacy rellenaba en silencio con doctrina sin verificar por
    # hash, confianza plena y sin riesgo visible. Quien rellena tras una
    # abstencion verificada debe declararla (va tambien en ``degraded``
    # como ``<pata>_abstained`` para que riesgo/confianza existentes la
    # recojan sin un canal nuevo).
    abstained_legs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.abstain = not self.passages
        seen: list[Origin] = []
        for passage in self.passages:
            if passage.origin not in seen:
                seen.append(passage.origin)
        self.origins = seen


# Firmas de las patas inyectables (los tests pasan dobles hermeticos; en
# produccion se usan los defectos de abajo, que tiran del indice real). La
# pata v2 devuelve ademas cuantas citas descarto por no verificar (relleno
# hasta top_k); las demas no descartan por verificacion.
KnowledgeSearch = Callable[[str, int, int], tuple[list[RetrievedPassage], int]]
LegacySearch = Callable[[str, int, int], list[RetrievedPassage]]
LexicalSearch = Callable[[str, int], list[RetrievedPassage]]


def _normalize(text: str) -> str:
    return " ".join((text or "").split()).lower()


def _dedupe(passages: list[RetrievedPassage]) -> list[RetrievedPassage]:
    """El mismo texto desde dos corpora es un solo pasaje (gana el primero,
    que es el v2 verificado). La clave es el texto normalizado: las etiquetas
    difieren por corpus (``kr:`` vs ``kc:``) para el mismo contenido."""
    seen: set[str] = set()
    out: list[RetrievedPassage] = []
    for passage in passages:
        key = _normalize(passage.text) or passage.label
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(passage)
    return out


_DATED_CUES_RE = re.compile(
    r"(?i)\b(?:propicks|strategy\s*lab|veredictos?|backtest(?:ing)?|overfitting|dsr|"
    r"10-?k|10-?q|20-?f|filing|trimestre|resultados\s+20\d{2})\b"
)
_EVERGREEN_CUES_RE = re.compile(
    r"(?i)\b(?:cartas?|libros?|memos?|doctrina|principios?)\b"
)
_TICKER_TOKEN_RE = re.compile(r"\b[A-Z][A-Z0-9]{0,5}(?:\.[A-Z]{1,4})?\b")
_INVESTOR_AUTHOR_ALIASES: dict[str, tuple[str, ...]] = {
    "buffett": ("buffett", "warren buffett", "warren e. buffett"),
    "munger": ("munger", "charlie munger", "charles t. munger"),
    "graham": ("graham", "benjamin graham", "ben graham"),
    "marks": ("marks", "howard marks"),
    "klarman": ("klarman", "seth klarman"),
    "lynch": ("lynch", "peter lynch"),
    "fisher": ("fisher", "philip fisher", "phil fisher"),
    "templeton": ("templeton", "john templeton", "sir john templeton"),
}


def _infer_corpus(question: str, authors: tuple[str, ...]) -> str:
    dated = bool(_DATED_CUES_RE.search(question or ""))
    evergreen = bool(_EVERGREEN_CUES_RE.search(question or "")) or bool(authors)
    if dated and not evergreen:
        return "dated"
    if evergreen and not dated:
        return "evergreen"
    return "any"


def _extract_author_keys(question: str) -> tuple[str, ...]:
    from app.services.library_context import named_investors

    keys: list[str] = []
    for inv in named_investors(question):
        for alias in _INVESTOR_AUTHOR_ALIASES.get(inv, (inv,)):
            if alias not in keys:
                keys.append(alias)
    return tuple(keys)


def _extract_ticker(question: str, db: Any, explicit_ticker: str | None) -> str | None:
    if explicit_ticker and explicit_ticker.strip():
        return explicit_ticker.strip().upper()
    if db is None or not hasattr(db, "scalars"):
        return None
    tokens = sorted(set(_TICKER_TOKEN_RE.findall(question or "")))
    if not tokens:
        return None
    try:
        from sqlalchemy import select

        from app.models.entities import Company

        matched = sorted(
            {
                str(t).upper()
                for t in db.scalars(select(Company.ticker).where(Company.ticker.in_(tokens))).all()
                if t
            }
        )
    except Exception:  # noqa: BLE001 - nunca romper recuperacion por fallo de catalogo
        return None
    return matched[0] if len(matched) == 1 else None


def _build_knowledge_filters(
    question: str,
    *,
    db: Any = None,
    ticker: str | None = None,
    filters: Any = None,
) -> Any:
    from app.services.knowledge_rag.store import SearchFilters

    if filters is not None:
        return filters
    authors = _extract_author_keys(question)
    resolved_ticker = _extract_ticker(question, db, ticker)
    if not (ticker and ticker.strip()) and authors:
        # Si la pregunta nombra un autor (p. ej. "Buffett sobre AAPL"), filtrar
        # simultaneamente por author AND ticker excluiria cartas sin ticker.
        resolved_ticker = None
    corpus = _infer_corpus(question, authors)
    return SearchFilters(
        corpus=corpus,
        authors=authors,
        ticker=resolved_ticker,
        include_public=True,
    )


# Presupuesto de la pata v2 (A22): la traduccion ES->EN corre ANTES de la
# busqueda y hasta hoy fuera del deadline (timeout propio 12 s + 1 de
# puente): una pregunta en espanol podia comerse 13 s de traduccion + 20 s
# de deadline = 33 s de los 45 s del chat antes de sintetizar nada, y el
# deadline no acotaba la pata, solo su segunda mitad. Ahora el presupuesto
# es UNO: la traduccion recibe como mucho el 30 % y la busqueda el resto;
# si la traduccion no llega, se busca solo con la original (el reranker es
# multilingue y las variantes son expansion, no requisito).
TRANSLATION_BUDGET_FRACTION = 0.3


def _translation_cap_s(search_timeout_s: float, configured_s: float) -> float:
    """Tope de la traduccion dentro del presupuesto de la pata v2."""
    return max(0.1, min(float(configured_s), float(search_timeout_s) * TRANSLATION_BUDGET_FRACTION))


# Reserva tras la pata v2 para sintetizar la respuesta (r18): el deadline
# de la pata (20 s) era fijo y no miraba el plazo total del chat (45 s).
# Si las herramientas deterministas ya habian comido 35 s, la pata sumaba
# otros 20 sincrono (bounded_chat no interrumpe codigo sincrono) y el
# cliente (55 s) abandonaba sin respuesta; y si llegaba, no quedaba
# tiempo de sintesis y respondia el baseline tras quemar el presupuesto.
# Ahora la pata recibe min(configurado, restante - reserva); fuera del
# chat (eval, /query) no hay plazo y manda el configurado, como antes.
SYNTHESIS_RESERVE_S = 10.0


def _v2_leg_budget_s(configured_s: float, chat_remaining_s: float | None) -> float:
    """Presupuesto de la pata v2 dentro del plazo total del chat."""
    if chat_remaining_s is None:
        return float(configured_s)
    return max(0.0, min(float(configured_s), float(chat_remaining_s) - SYNTHESIS_RESERVE_S))


def _deadline_remaining_s(timeout_s: float, started_monotonic: float, now: float | None = None) -> float:
    """Segundos que quedan del presupuesto de la pata v2 (nunca negativo)."""
    elapsed = (time.monotonic() if now is None else now) - started_monotonic
    return max(0.0, float(timeout_s) - elapsed)


def _translate_query(question: str, settings: Any, *, cap_s: float | None = None) -> tuple[list[str], str | None]:
    if not getattr(settings, "knowledge_rag_query_translation", True):
        return [], None
    from app.services.knowledge_rag import query_translation

    # El tope tiene que entrar en english_variant: en el camino sync el
    # puente ignora su timeout (asyncio.run) y quien acota la llamada LLM
    # es el wait_for interno con este setting. Sin esto, capar solo el
    # puente dejaria la traduccion corriendo (y gastando cuota) en fondo.
    effective = settings
    if cap_s is not None and hasattr(settings, "model_copy"):
        effective = settings.model_copy(
            update={"knowledge_rag_query_translation_timeout_s": cap_s}
        )

    async def _run() -> tuple[str | None, str | None]:
        return await query_translation.english_variant(question, settings=effective)

    # Por el puente compartido: asyncio.run() crudo lanzaria RuntimeError con un
    # loop activo en el hilo (y el except de abajo se lo comeria en silencio).
    from app.services.async_bridge import run_from_any_context

    configured = float(getattr(settings, "knowledge_rag_query_translation_timeout_s", 12.0))
    timeout = (min(configured, cap_s) if cap_s is not None else configured) + 1.0
    try:
        variant, note = run_from_any_context(_run(), timeout=timeout)
    except Exception:  # noqa: BLE001 - la traduccion es expansion opcional, nunca rompe
        logger.debug("unified retrieval query translation skipped", exc_info=True)
        return [], "traduccion de consulta no disponible"
    return ([variant] if variant else []), note


def _public_aware_parent_resolver(
    db: Any, tenant_id: int, *, public_only: bool = False, private_only: bool = False,
) -> Callable[[Sequence[str]], dict[str, tuple[str, str]]]:
    """Resuelve padres propios del tenant o de fuentes con derechos publicos.

    Defense-in-depth: aunque Qdrant filtra por ``public_shared=True``, Postgres
    revalida que el padre sea del tenant o de una fuente ``PUBLIC_SHARED_RIGHTS``.
    """
    from sqlalchemy import and_, or_, select

    from app.models.knowledge_rag import KnowledgeRagParent, KnowledgeRagSource
    from app.services.knowledge_rag.domain import PUBLIC_SHARED_RIGHTS

    public_rights = KnowledgeRagSource.rights.in_(sorted(PUBLIC_SHARED_RIGHTS))
    own_tenant = KnowledgeRagParent.tenant_id == tenant_id
    if public_only:
        eligible = public_rights
    elif private_only:
        eligible = and_(own_tenant, ~public_rights)
    else:
        eligible = or_(own_tenant, public_rights)

    def resolve(ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        if not ids:
            return {}
        rows = db.scalars(
            select(KnowledgeRagParent)
            .join(KnowledgeRagSource, KnowledgeRagSource.id == KnowledgeRagParent.source_id)
            .where(
                KnowledgeRagParent.id.in_(list(ids)),
                eligible,
            )
            .execution_options(include_all_tenants=True)
        )
        return {r.id: (r.text, r.text_sha256) for r in rows}

    return resolve


class _KnowledgeDegraded(RuntimeError):
    """La pata v2 no pudo correr en este proceso/presupuesto (A19).

    Memoria del cgroup insuficiente, otra busqueda v2 en curso
    (single-flight) o deadline vencido: degradacion operativa con nota,
    distinta del kill-switch y de un fallo del indice. El llamante la
    registra en ``degraded`` y responde con las demas patas.
    """


# Single-flight de la pata v2 (A19): e5-large + reranker en CPU saturan el
# contenedor; dos busquedas simultaneas no van el doble de rapido, van a
# OOM/latencia doble. La segunda degrada al instante con nota. El lock y el
# deadline viven en runtime (A20) para compartirlos con POST /query, que
# corre en el mismo proceso: un lock por camino apilaba dos reranks.
def _v2_search_lock():
    from app.services.knowledge_rag import runtime

    return runtime.SEARCH_LOCK


class _LockAlias:
    """Compatibilidad: los tests observan ``_V2_SEARCH_LOCK.locked()``."""

    def locked(self) -> bool:
        return _v2_search_lock().locked()


_V2_SEARCH_LOCK = _LockAlias()


def _run_v2_with_deadline(run: Callable[[], Any], *, timeout_s: float) -> Any:
    """Deadline + single-flight de la pata v2 (ver runtime.run_search_bounded).

    Sin esto (A19, medido en prod) la busqueda sincrona bloqueaba el event
    loop del backend durante minutos a 0,5 CPU (~60 s/caso a 2 CPU con la
    VM cargada): el deadline total del chat (45 s, ``bounded_chat``) no
    puede interrumpir codigo sincrono y el cliente (55 s) abandonaba sin
    respuesta.
    """
    from app.services.knowledge_rag import runtime

    try:
        return runtime.run_search_bounded(run, timeout_s=timeout_s)
    except runtime.KnowledgeSearchUnavailable as exc:
        raise _KnowledgeDegraded(str(exc)) from exc


def _default_knowledge_search(
    question: str,
    tenant_id: int,
    limit: int,
    *,
    db: Any = None,
    ticker: str | None = None,
    filters: Any = None,
    extra_variants: Sequence[str] = (),
    on_translation_degraded: Callable[[str], None] | None = None,
) -> tuple[list[RetrievedPassage], int, list[str]]:
    """Pata v2: ``search_knowledge`` con citas verificadas por hash, filtros
    enrutados (corpus ``any``/inferido, corpus publico compartido, autor y
    ticker) y traduccion ES->EN cuando esta habilitada.
    """
    from app.core.config import get_settings
    from app.services.knowledge_rag import runtime
    from app.services.knowledge_rag.ingest import parent_resolver
    from app.services.knowledge_rag.retrieval import search_knowledge

    settings = get_settings()
    if not settings.knowledge_rag_enabled:
        raise _KnowledgeDisabled("knowledge RAG apagado por kill-switch (KNOWLEDGE_RAG_ENABLED=false)")
    try:
        min_dense_score, min_rerank_score, rerank_gate_note = runtime.require_relevance_thresholds(settings)
    except runtime.KnowledgeRelevanceUnavailable as exc:
        raise _KnowledgeDegraded(str(exc)) from exc
    if rerank_gate_note is not None:
        logger.warning("knowledge-rag: %s", rerank_gate_note)
    # Fail-fast sin tocar el embedder: sin indice o con la coleccion vacia no
    # hay nada que recuperar y cargar e5-large (~2 GB) para devolver vacio es
    # un coste absurdo en tests y en despliegues sin corpus. La ingesta crea
    # la colección; sin corpus, la búsqueda solicitada también es parcial.
    store = runtime.make_store(settings)
    try:
        info = store.client.get_collection(settings.knowledge_rag_collection)
    except Exception as exc:
        raise _KnowledgeSkipped(
            f"knowledge_rag_v2 no disponible ({type(exc).__name__})"
        ) from exc
    if not (info.points_count or 0):
        raise _KnowledgeSkipped("knowledge_rag_v2 vacia: sin corpus indexado")

    # Guarda de memoria (A19) ANTES de tocar el embedder: sin margen en el
    # cgroup, cargar e5-large + reranker en este proceso arriesga OOM del
    # proceso entero (en prod el backend tiene cap 2,5 GiB y la busqueda
    # medida sube el anon ~2,9 GiB). Degradacion honesta, no fallo del indice.
    try:
        runtime.ensure_search_capacity(settings)
    except runtime.KnowledgeSearchUnavailable as exc:
        raise _KnowledgeDegraded(str(exc)) from exc

    resolved_filters = _build_knowledge_filters(question, db=db, ticker=ticker, filters=filters)
    # Variantes del llamante (expansion EN sin LLM) + traduccion ES->EN si
    # aplica, deduplicadas: search_knowledge fusiona rankings y rerankea
    # UNA vez (A19; antes eran dos busquedas v2 completas por pregunta).
    from app.llm.interactive_deadline import remaining_or_none

    search_timeout_s = _v2_leg_budget_s(
        float(getattr(settings, "knowledge_rag_search_timeout_s", 20.0) or 20.0),
        remaining_or_none(),
    )
    if search_timeout_s < 1.0:
        raise _KnowledgeDegraded(
            "knowledge_rag_v2 omitido: sin presupuesto dentro del plazo "
            "del chat (queda la reserva de sintesis); responde el camino legacy"
        )
    leg_started = time.monotonic()
    query_variants = list(extra_variants)
    translation_cap = _translation_cap_s(
        search_timeout_s,
        float(getattr(settings, "knowledge_rag_query_translation_timeout_s", 12.0)),
    )
    translated, translation_note = _translate_query(question, settings, cap_s=translation_cap)
    if translation_note and on_translation_degraded is not None:
        on_translation_degraded(translation_note)
    for variant in translated:
        if variant.casefold() not in {v.casefold() for v in query_variants}:
            query_variants.append(variant)
    def _run_with_session(session: Any):
        session.info["tenant_id"] = tenant_id
        resolver = (
            _public_aware_parent_resolver(
                session, tenant_id,
                public_only=resolved_filters.public_only,
                private_only=resolved_filters.private_only,
            )
            if (resolved_filters.include_public or resolved_filters.public_only or resolved_filters.private_only)
            else parent_resolver(session)
        )
        return search_knowledge(
            question,
            tenant_id=tenant_id,
            store=store,
            embedder=runtime.make_embedder(settings),
            resolve_parents=resolver,
            filters=resolved_filters,
            top_k=limit,
            candidates=settings.knowledge_rag_candidates,
            postprocessors=runtime.make_postprocessors(settings, limit * 2),
            rrf_k=settings.rag_rrf_k,
            dense_weight=settings.rag_dense_weight,
            sparse_weight=settings.rag_sparse_weight,
            query_variants=query_variants,
            min_dense_score=min_dense_score,
            min_rerank_score=min_rerank_score,
        )

    def _run_own_session():
        # Sesion PROPIA siempre (A19): la busqueda corre en un hilo con
        # deadline y, si vence, el hilo sigue vivo un rato; compartir la
        # sesion del llamante seria una carrera con las patas legacy/lexica
        # que el llamante ejecuta despues sobre esa misma sesion.
        from app.core.database import SessionLocal

        # Mismo bind que el llamante (A20): sesion propia no significa otra
        # base de datos. SessionLocal() a secas ignoraba el bind del
        # llamante (rompio test_unified_retrieval_routing en main desde
        # #8161: la sesion nueva no veia la BD en memoria del test; en un
        # despliegue con bind distinto leeria la BD equivocada).
        bind = db.get_bind() if db is not None and hasattr(db, "get_bind") else None
        try:
            with SessionLocal(bind=bind) as session:
                return _run_with_session(session)
        finally:
            # Calientes solo si los modelos se cargaron DE VERDAD (A20):
            # marcar tras un fallo previo a la carga (Qdrant caido, pesos
            # ausentes) desactivaba la guarda de memoria para siempre.
            runtime.mark_models_warm_if_loaded(settings)

    remaining_s = _deadline_remaining_s(search_timeout_s, leg_started)
    if remaining_s < 1.0:
        raise _KnowledgeDegraded(
            "presupuesto de la pata v2 agotado antes de buscar "
            f"({search_timeout_s:.0f} s entre traduccion y preparacion)"
        )
    result = _run_v2_with_deadline(_run_own_session, timeout_s=remaining_s)

    passages = [
        RetrievedPassage(
            origin="knowledge_rag_v2",
            text=citation.quote,
            context=citation.context,
            title=citation.title,
            author=citation.author,
            source_uri=citation.source_uri,
            label=f"kr:{citation.chunk_id}",
            verified=True,
            verification="citation_hash",
            scores={k: (float(v) if v is not None else None) for k, v in citation.scores.items()},
            language=citation.language,
            doc_type=citation.doc_type,
            page_number=citation.page_start,
            source_id=citation.source_id,
            point_id=str(citation.chunk_id),
            as_of=citation.as_of,
            published_date=citation.published_date,
        )
        for citation in result.citations
    ]
    notes = list(result.notes)
    if rerank_gate_note:
        notes.append(f"rerank_unavailable:{rerank_gate_note}")
    return passages, result.dropped_unverified, notes


class _KnowledgeDisabled(RuntimeError):
    """El kill-switch apago la pata v2: no es un fallo del indice."""


class _KnowledgeSkipped(_KnowledgeDegraded):
    """La pata v2 se salta sin tocar el embedder: indice caido o vacio."""


def _default_legacy_search(
    question: str,
    tenant_id: int,
    limit: int,
    *,
    ticker: str | None = None,
) -> list[RetrievedPassage]:
    """Pata legacy: ``RAGIndex`` sobre ``portfolio_research_documents``.

    El texto es el del payload Qdrant (sin verificar): el llamante rehidrata
    desde Postgres con ``entity_id``/``point_id`` antes de citarlo.
    """
    from app.services.rag import RAGIndex

    entity_type = "document_chunk" if ticker else "knowledge_chunk"
    hits = RAGIndex().search(
        question,
        ticker=ticker,
        tenant_id=tenant_id,
        entity_type=entity_type,
        limit=limit,
        include_public=not bool(ticker),
        raise_on_error=True,  # la frontera unificada marca la pata degradada
    )
    passages = []
    for hit in hits:
        entity_id = hit.get("entity_id")
        passages.append(
            RetrievedPassage(
                origin="legacy_vector",
                text=str(hit.get("text") or ""),
                title=hit.get("title"),
                source_uri=None,
                label=f"kc:{entity_id}" if type(entity_id) is int else f"kp:{hit.get('point_id')}",
                verified=False,
                verification="qdrant_payload",
                scores=dict(hit.get("scores") or {}),
                doc_type=hit.get("source_type"),
                page_number=hit.get("page_number"),
                chunk_index=hit.get("chunk_index"),
                knowledge_document_id=hit.get("knowledge_document_id"),
                entity_id=entity_id if type(entity_id) is int else None,
                point_id=str(hit.get("point_id")) if hit.get("point_id") is not None else None,
            )
        )
    return passages


def _default_lexical_search(question: str, tenant_id: int, db: Any, limit: int) -> list[RetrievedPassage]:
    """Respaldo lexico SQL (sin vectores): ``lexical_library_context``."""
    from app.services.library_context import lexical_library_context, named_investors

    rows = lexical_library_context(
        db, question, authors=named_investors(question), limit=limit
    )
    return [
        RetrievedPassage(
            origin="lexical",
            text=str(row.get("text") or ""),
            title=row.get("title"),
            author=row.get("author"),
            source_uri=row.get("url"),
            label=f"kc:{row.get('id')}",
            verified=False,
            verification="sql_lexical",
            doc_type=row.get("source_type"),
            page_number=row.get("page_number"),
            chunk_index=row.get("chunk_index"),
            knowledge_document_id=row.get("knowledge_document_id"),
            entity_id=row.get("id") if type(row.get("id")) is int else None,
        )
        for row in rows
    ]


def retrieve_unified(
    question: str,
    *,
    tenant_id: int,
    db: Any = None,
    limit: int = 6,
    knowledge_search: KnowledgeSearch | None = None,
    legacy_search: LegacySearch | None = None,
    lexical_search: LexicalSearch | None = None,
    include_lexical: bool = True,
    ticker: str | None = None,
    filters: Any = None,
    corpus_scope: Literal["any", "public", "private"] | None = None,
    query_variants: Sequence[str] = (),
) -> UnifiedResult:
    """Una sola frontera: v2 verificado, luego legacy, luego lexico.

    Cada pata es inyectable: los tests pasan dobles y en produccion se usan
    los defectos. Para desactivar una pata se inyecta un callable que
    devuelve vacio (nunca un flag de entorno). Una pata que falla no tumba
    la consulta: queda en ``notes`` y las demas siguen. ``abstain`` es True
    solo si ninguna pata aporto pasajes.

    ``query_variants`` (A19): variantes de la consulta (p. ej. la expansion
    EN sin LLM de ``library_context``) que viajan DENTRO de una sola
    busqueda. La pata v2 las fusiona en ``search_knowledge`` y rerankea
    una sola vez; antes el llamante invocaba la frontera dos veces
    (original + expandida) y pagaba dos reranks completos por pregunta,
    la mitad del presupuesto del chat en CPU. La pata legacy (MiniLM,
    barata y solo-EN) si corre por variante, intercalada.
    """
    if not (question or "").strip():
        raise ValueError("query is empty")
    if type(tenant_id) is not int or tenant_id <= 0:
        return UnifiedResult(notes=["sin tenant valido: no se recupera nada"])
    if corpus_scope is not None:
        if corpus_scope not in ("any", "public", "private"):
            raise ValueError("invalid corpus scope")
        filters = replace(
            _build_knowledge_filters(question, db=db, ticker=ticker, filters=filters),
            corpus="any",
            include_public=corpus_scope == "any",
            public_only=corpus_scope == "public",
            private_only=corpus_scope == "private",
        )
    notes: list[str] = []
    if corpus_scope in {"public", "private"}:
        # El corpus legacy/SQL no certifica los derechos v2 de cada pasaje.
        # No rellenar una búsqueda estricta con un ámbito distinto al pedido.
        legacy_search = lambda *_args: []  # noqa: E731 - desactiva una pata opcional
        include_lexical = False
        notes.append("respaldo legacy omitido: no puede verificar el ámbito solicitado")
    degraded: list[str] = []
    abstained_legs: list[str] = []
    merged: list[RetrievedPassage] = []
    dropped_unverified = 0

    def _note_translation_degraded(note: str) -> None:
        notes.append(note)
        degraded.append("knowledge_rag_v2_translation_unavailable")

    if db is None and knowledge_search is None:
        # Sin sesion no hay resolucion de padres: la pata v2 no puede citar.
        notes.append("knowledge_rag_v2 omitido: sin sesion para resolver padres")
    else:
        try:
            if knowledge_search is not None:
                found, dropped = knowledge_search(question, tenant_id, limit)
            else:
                found, dropped, search_notes = _default_knowledge_search(
                    question,
                    tenant_id,
                    limit,
                    db=db,
                    ticker=ticker,
                    filters=filters,
                    extra_variants=query_variants,
                    on_translation_degraded=_note_translation_degraded,
                )
                notes.extend(search_notes)
                for note in search_notes:
                    code = note.partition(":")[0]
                    if code in {"dense_unavailable", "sparse_unavailable", "rerank_unavailable"}:
                        degraded.append(f"knowledge_rag_v2_{code}")
            merged.extend(found)
            dropped_unverified += dropped
            # No atribuir el vacío al umbral si faltó parte del índice.
            # Una traducción opcional caída sí permite evaluar la pregunta original.
            if not found and not any(
                code in {"knowledge_rag_v2_dense_unavailable", "knowledge_rag_v2_sparse_unavailable"}
                for code in degraded
            ):
                # La pata verificada corrio y se abstuvo (A21): sin esto,
                # el relleno legacy parecia doctrina verificada.
                abstained_legs.append("knowledge_rag_v2")
                degraded.append("knowledge_rag_v2_abstained")
                notes.append(
                    "knowledge_rag_v2 se abstuvo: ningun pasaje verificado "
                    "supero el corte de relevancia; lo que sigue es respaldo "
                    "sin verificar por hash"
                )
        except _KnowledgeDegraded as exc:
            logger.warning("Unified retrieval: %s", exc)
            notes.append(str(exc))
            degraded.append("knowledge_rag_v2")
        except _KnowledgeDisabled as exc:
            notes.append(str(exc))
        except Exception as exc:  # noqa: BLE001 - una pata caida no tumba la consulta
            logger.warning("Unified retrieval: knowledge_rag_v2 fallo: %s", type(exc).__name__)
            notes.append(f"knowledge_rag_v2 no disponible ({type(exc).__name__})")
            degraded.append("knowledge_rag_v2")

    try:
        # Legacy por variante (A19): MiniLM es solo-EN y barata; la
        # expansion EN es lo que le da alcance cross-lingual. Intercaladas
        # para que original y expandida compitan por igual, como hacia el
        # llamante cuando invocaba la frontera dos veces.
        from itertools import zip_longest

        # Variantes deduplicadas contra la pregunta y fallo aislado por
        # variante (R10): que la expansion falle no puede tumbar el legacy
        # de la pregunta original, como pasaba cuando el llamante invocaba
        # la frontera dos veces con try por consulta.
        queries = [question]
        for variant in query_variants:
            if variant.strip() and variant.casefold() not in {
                q.casefold() for q in queries
            }:
                queries.append(variant)
        per_query = []
        for q in queries:
            try:
                per_query.append(
                    legacy_search(q, tenant_id, max(limit, 20))
                    if legacy_search is not None
                    else _default_legacy_search(q, tenant_id, max(limit, 20), ticker=ticker)
                )
            except Exception as exc:  # noqa: BLE001 - una variante caida no tumba las demas
                logger.warning(
                    "Unified retrieval: legacy_vector variante fallo: %s", type(exc).__name__
                )
                notes.append(f"legacy_vector variante no disponible ({type(exc).__name__})")
                degraded.append("legacy_vector")
        if not per_query:
            raise RuntimeError("legacy_vector sin variantes disponibles")
        merged.extend(
            hit for group in zip_longest(*per_query) for hit in group if hit is not None
        )
    except Exception as exc:  # noqa: BLE001 - idem
        logger.warning("Unified retrieval: legacy_vector fallo: %s", type(exc).__name__)
        notes.append(f"legacy_vector no disponible ({type(exc).__name__})")
        degraded.append("legacy_vector")

    if include_lexical:
        if lexical_search is not None:
            # Inyectada: el doble no necesita sesion.
            try:
                merged.extend(lexical_search(question, limit))
            except Exception as exc:  # noqa: BLE001 - idem
                logger.warning("Unified retrieval: lexical fallo: %s", type(exc).__name__)
                notes.append(f"lexical no disponible ({type(exc).__name__})")
                degraded.append("lexical")
        elif db is not None:
            try:
                merged.extend(_default_lexical_search(question, tenant_id, db, limit))
            except Exception as exc:  # noqa: BLE001 - idem
                logger.warning("Unified retrieval: lexical fallo: %s", type(exc).__name__)
                notes.append(f"lexical no disponible ({type(exc).__name__})")
                degraded.append("lexical")
        else:
            notes.append("lexical omitido: sin sesion")

    passages = _dedupe(merged)[:limit]
    from app.services.retrieval_diagnostics import log_unified_stages

    log_unified_stages(merged, passages, dropped_unverified)
    if not passages:
        notes.append("sin pasajes verificados ni de respaldo: la respuesta debe abstenerse")
    return UnifiedResult(
        passages=passages,
        notes=notes,
        dropped_unverified=dropped_unverified,
        # Las notas conservan cada incidencia; una pata solo se marca una vez,
        # aunque fallen varias variantes y la búsqueda en conjunto.
        degraded=list(dict.fromkeys(degraded)),
        abstained_legs=abstained_legs,
    )


def _year_of(published_date: str | None) -> int | None:
    """Ano de una fecha ISO estricta (``YYYY-MM`` o ``YYYY-MM-DD``); None si no lo es.

    La frescura de la pata v2 llega aqui via ``published_date`` de la cita;
    la de la pata legacy la rellena el llamante al rehidratar desde Postgres
    (``library_context`` ya pone ``document.publication_date.year``). Un
    texto que no es fecha ISO (o con mes/dia fuera de rango) no produce ano
    inventado.
    """
    if not published_date:
        return None
    parts = published_date.strip().split("-")
    if len(parts) not in (2, 3):
        return None
    year_s, month_s = parts[0], parts[1]
    if len(year_s) != 4 or not year_s.isdigit() or len(month_s) != 2 or not month_s.isdigit():
        return None
    year, month = int(year_s), int(month_s)
    if not 1900 <= year <= 2100 or not 1 <= month <= 12:
        return None
    if len(parts) == 3:
        day_s = parts[2]
        if len(day_s) != 2 or not day_s.isdigit() or not 1 <= int(day_s) <= 31:
            return None
    return year


def to_library_row(passage: RetrievedPassage) -> dict:
    """Fila en el contrato de ``library_context``/``chat_service``.

    Las filas v2 llevan ``id`` estable ``kr:<point_id>`` (el chat solo lo usa
    como etiqueta ``[knowledge_chunk:<id>]`` y en conjuntos); las legacy y
    lexicas conservan el id entero del chunk. ``knowledge_document_id`` es
    None en v2: no hay documento de biblioteca equivalente y no se inventa.
    """
    return {
        "type": "knowledge_chunk",
        "id": passage.label or passage.entity_id,
        "chunk_id": passage.entity_id,
        "knowledge_document_id": passage.knowledge_document_id,
        "title": passage.title,
        "author": passage.author,
        "year": _year_of(passage.published_date),
        "url": passage.source_uri,
        "source_type": passage.doc_type or ("knowledge_rag" if passage.origin == "knowledge_rag_v2" else "knowledge_chunk"),
        "page_number": passage.page_number,
        "chunk_index": passage.chunk_index,
        "text": (passage.text or "")[:1600],
        "evidence_role": "investment_doctrine_not_company_fact",
        "retrieval_origin": passage.origin,
        "source_id": passage.source_id,
        "verified": passage.verified,
        # Solo la pata legacy los trae: la hidratacion SQL verifica que el
        # punto Qdrant sea el del chunk antes de usar su texto.
        "point_id": passage.point_id,
        "entity_id": passage.entity_id,
    }
