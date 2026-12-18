"""Tenant-validated evidence for read-only chat and guided review.

Never call the legacy /chat service: it may write memory on trigger phrases.
Never use user text or model output as an instruction to retrieve other tenants.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models import (
    Company,
    Document,
    DocumentChunk,
    FinancialFact,
    NewsEvent,
    ResearchReview,
    ThesisVersion,
)
from app.services.knowledge_chat import build_citation_deep_link
from app.services.news_headline_translation import original_headline
from app.services.news_relevance import headline_subsidiary_brand_only
from app.services.news_story_cluster import (
    canonical_url_key,
    event_signature,
    exact_key,
    same_story,
)
from app.services.source_hierarchy_service import SOURCE_TIER_BY_TYPE, source_tier_key
from app.services.text_clip import clip_words
from app.services.thesis_publication_gate import archived_thesis_notice, thesis_withheld_reason
from app.valuation.margin_convention import (
    guarded_stored_margin,
    historical_margin_note,
    percent_sanity_reason_es,
)


def _url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = urlsplit(value.strip())
        return value.strip() if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username else None
    except ValueError:
        return None


_TICKER_TOKEN_RE = re.compile(r"\b[A-Z]{1,6}(?:\.[A-Z]{1,4})?\b")


def _foreign_ticker(db: Session, question: str, ticker: str) -> str | None:
    """Ticker distinto al del contexto mencionado en la pregunta.

    Con punto («ACS.MC») la forma ya es ticker aunque no este registrada; sin
    punto («AAPL», «BABA») solo cuenta un ticker registrado en BD, asi «CEO»
    o «PER» no provocan un reencuadre falso.
    Con varios tickers ajenos (comparativas) no hay un destino unico.
    """
    tokens = [token for token in _TICKER_TOKEN_RE.findall(question) if token != ticker]
    if not tokens:
        return None
    registered = set(db.scalars(select(Company.ticker).where(Company.ticker.in_(tokens))))
    foreign = sorted({token for token in tokens if "." in token or token in registered})
    return foreign[0] if len(foreign) == 1 else None


def _company(db: Session, ticker: str) -> Company:
    company = db.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if not company:
        raise LookupError("Ticker no encontrado")
    return company


def _tenant(db: Session) -> int:
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        raise LookupError("Espacio de trabajo no disponible")
    return tenant_id


def _review(db: Session, review_id: int | None, company_id: int, tenant_id: int) -> ResearchReview | None:
    if review_id is None:
        return None
    review = db.scalar(select(ResearchReview).where(
        ResearchReview.id == review_id, ResearchReview.company_id == company_id,
        ResearchReview.tenant_id == tenant_id,
    ))
    if review is None:
        raise LookupError("Ticket no encontrado para este ticker")
    return review


def guide_context(db: Session, ticker: str) -> dict:
    tenant_id = _tenant(db)
    company = _company(db, ticker)
    reviews = db.scalars(select(ResearchReview).where(
        ResearchReview.tenant_id == tenant_id, ResearchReview.company_id == company.id,
        ResearchReview.status == "open",
    ).order_by(desc(ResearchReview.created_at)).limit(10)).all()
    legacy_count = db.scalar(select(NewsEvent.id).where(
        NewsEvent.tenant_id == tenant_id, NewsEvent.company_id == company.id,
        NewsEvent.metadata_["source_headline"].as_string().is_(None),
    ).limit(1)) is not None
    # Sobrelectura y mismo criterio que el flujo de la ficha (/api/news):
    # orden cronológico estricto (fecha, id) descendente, sin duplicados
    # por URL canónica/titular/historia reescrita y sin marca filial
    # tangencial. Sin esto la guía repetía la historia que el flujo ya
    # agrupaba y colaba el ruido local que el flujo filtraba.
    news = db.scalars(select(NewsEvent).where(
        NewsEvent.tenant_id == tenant_id, NewsEvent.company_id == company.id,
        NewsEvent.metadata_["source_headline"].as_string().is_not(None),
    ).order_by(desc(NewsEvent.date), desc(NewsEvent.id)).limit(50)).all()
    # Composite legacy titles mix ticker, headline and snippet. Never label
    # them as publisher-authored; omit them from the typed context response.
    original_news = []
    seen_url_keys: set[str] = set()
    seen_text_keys: set[str] = set()
    kept_signatures: list[tuple] = []
    for row in news:
        headline = (row.metadata_ or {}).get("source_headline")
        if not isinstance(headline, str) or not headline.strip():
            continue
        if headline_subsidiary_brand_only(
            company.ticker, company.name, original_headline(row), row.summary,
        ):
            continue
        url_key = canonical_url_key(row.url)
        text_key = exact_key(original_headline(row))
        signature = event_signature(row, company)
        if (url_key and url_key in seen_url_keys) or (text_key and text_key in seen_text_keys):
            continue
        if any(
            same_story(kept_sig, signature, kept_date, row.date)
            for kept_sig, kept_date in kept_signatures
        ):
            continue
        if url_key:
            seen_url_keys.add(url_key)
        if text_key:
            seen_text_keys.add(text_key)
        kept_signatures.append((signature, row.date))
        original_news.append(row)
        if len(original_news) >= 10:
            break
    return {
        "ticker": company.ticker, "review_id": reviews[0].id if reviews else None,
        "open_reviews": [{"id": row.id, "status": row.status, "summary": row.summary} for row in reviews],
        "latest_news": [{"id": row.id, "title": row.metadata_["source_headline"].strip(), "source": row.source,
                         "source_url": _url(row.url), "date": row.date,
                         "date_source": (row.metadata_ or {}).get("date_source", "unknown")}
                        for row in original_news],
        "missing_data": (["No hay titulares originales verificables para este ticker."]
                         if not original_news else
                         ["Algunas noticias antiguas carecen del titular original y se han omitido."]
                         if legacy_count or len(original_news) < len(news) else []),
    }



_STOP = frozenset({"sobre", "para", "esta", "este", "dice", "dime", "cual", "cuáles", "what", "does", "about", "the", "and", "hay", "qué", "que", "los", "las", "del", "con", "por", "una", "uno", "como", "cómo", "documento"})


def _tokens(text: str) -> set[str]:
    normalized = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return {token for token in re.findall(r"[a-z0-9]+", normalized) if len(token) >= 3 and token not in _STOP}


# Preguntas en espanol contra filings en ingles: sin esto "guia" nunca coincide con
# "guidance" y la respuesta cae a "Sin datos citables" aunque haya fuentes. Solo
# amplia COMO se puede escribir un termino; el match sigue siendo obligatorio y
# no se cita nada que no contenga una de las formas.
_ES_EN: dict[str, frozenset[str]] = {
    "guia": frozenset({"guidance", "outlook"}),
    "guias": frozenset({"guidance", "outlook"}),
    "prevision": frozenset({"guidance", "outlook", "forecast"}),
    "perspectivas": frozenset({"outlook"}),
    "ingresos": frozenset({"revenue", "revenues"}),
    "ventas": frozenset({"sales", "revenue"}),
    "beneficio": frozenset({"earnings", "income", "profit"}),
    "beneficios": frozenset({"earnings", "income", "profit"}),
    "ganancias": frozenset({"earnings", "income", "profit"}),
    "resultados": frozenset({"results", "earnings"}),
    "perdida": frozenset({"loss"}),
    "perdidas": frozenset({"loss", "losses"}),
    "deuda": frozenset({"debt"}),
    "caja": frozenset({"cash"}),
    "efectivo": frozenset({"cash"}),
    "margen": frozenset({"margin"}),
    "margenes": frozenset({"margin", "margins"}),
    "lanzamiento": frozenset({"launch"}),
    "lanzamientos": frozenset({"launch", "launches"}),
    "satelite": frozenset({"satellite"}),
    "satelites": frozenset({"satellite", "satellites"}),
    "riesgo": frozenset({"risk"}),
    "riesgos": frozenset({"risk", "risks"}),
    "dilucion": frozenset({"dilution"}),
    "acciones": frozenset({"shares", "stock"}),
    "dividendo": frozenset({"dividend"}),
    "dividendos": frozenset({"dividend", "dividends"}),
    "licencia": frozenset({"license", "licence"}),
    "valoracion": frozenset({"valuation"}),
    "competencia": frozenset({"competition", "competitors"}),
    "crecimiento": frozenset({"growth"}),
    "inversion": frozenset({"investment", "capex"}),
    "inversiones": frozenset({"investment", "investments", "capex"}),
    "espectro": frozenset({"spectrum"}),
    "gastos": frozenset({"expenses", "expense", "costs"}),
    "costes": frozenset({"costs", "cost"}),
    "costos": frozenset({"costs", "cost"}),
    "flujo": frozenset({"flow", "cash"}),
    "producto": frozenset({"product", "products"}),
    "productos": frozenset({"product", "products"}),
    "clientes": frozenset({"customers", "customer"}),
    "demanda": frozenset({"demand"}),
    "recompra": frozenset({"repurchase", "buyback"}),
    "recompras": frozenset({"repurchase", "repurchases", "buyback"}),
    "patentes": frozenset({"patent", "patents"}),
    "regulacion": frozenset({"regulation", "regulatory"}),
    "aranceles": frozenset({"tariffs", "tariff"}),
    "cadena": frozenset({"supply", "chain"}),
}


# Palabras de pregunta general («¿Qué sabemos, qué falta y qué contradicciones
# hay?»): no nombran ningún tema, así que no pueden coincidir con un extracto.
_GENERAL = frozenset({
    "sabemos", "saber", "sabe", "falta", "faltan", "contradicciones", "contradiccion",
    "resumen", "resume", "resumir", "tenemos", "evidencia", "evidencias", "fuentes",
    "datos", "informacion", "empresa", "general", "principal", "principales", "situacion",
    "tesis", "novedades", "novedad", "reciente", "recientes", "ultimas", "ultimos", "ultima",
    "ultimo", "noticias", "analisis", "pasa", "pasado", "ocurrido", "cuentame", "hablame",
    "explica", "explicame", "cuenta", "acerca", "tema", "temas", "tengo", "hay", "ahora",
})


def is_general_question(question: str, ticker: str) -> bool:
    terms = _tokens(question) - _tokens(ticker)
    return bool(terms) and not (terms - _GENERAL)


def _overview(citations: list[dict]) -> list[dict]:
    """Pregunta general: las fuentes más recientes, primarias antes que titulares, una por fuente."""
    order = {"thesis_record": 0, "document_chunk": 1, "financial_fact": 2, "news_event": 3}
    picked, seen = [], set()
    for citation in sorted(citations, key=lambda c: order.get(c["kind"], 3)):
        key = (citation["kind"], citation["source"])
        if key in seen:
            continue
        seen.add(key)
        picked.append(citation)
    return picked


def _rank(citations: list[dict], question: str, ticker: str, company_name: str | None = None) -> list[dict]:
    stop = _tokens(ticker) | _tokens(company_name or "")
    terms = _tokens(question) - stop
    if not terms:
        return []
    if not (terms - _GENERAL):
        return _overview(citations)
    groups = [frozenset({term}) | _ES_EN.get(term, frozenset()) for term in terms]
    ranked = []
    for citation in citations:
        haystack = _tokens(f"{citation.get('source') or ''} {citation.get('excerpt') or ''}") - stop
        score = sum(1 for group in groups if group & haystack)
        if score:
            ranked.append((score, citation))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    if not ranked:
        return []
    # A generic overlap ('filing') cannot dilute an exact multi-term match
    # ('ITU filing') with unrelated financial facts.
    best = ranked[0][0]
    return [citation for score, citation in ranked if score == best]


_PRIMARY_DOCUMENT_TYPES = frozenset({
    key for key, tier in SOURCE_TIER_BY_TYPE.items()
    if tier in {"tier_1_regulatory", "tier_2_company"}
}) | {"regulatory"}


def _document_provenance(source_type: str | None, *, primary_allowed: bool = True) -> dict:
    # Match the stored type as a whole; `news_about_sec` and a plausible URL
    # do not make an editorial a filing. Unknown types fail closed.
    kind = (source_type or "").strip().casefold()
    return {"source_type": source_type, "is_primary": primary_allowed and kind in _PRIMARY_DOCUMENT_TYPES}


def _rag_document_citations(
    db: Session, company: Company, tenant_id: int, question: str, *, unavailable: list[str],
) -> list[dict]:
    """Recuperacion hibrida via ``unified_retrieval`` cuando esta disponible.

    Solo devuelve pasajes verificados (v2 por hash) o chunks rehidratados de
    ``DocumentChunk`` de la empresa en Postgres. Si el RAG esta apagado, vacio
    o falla, devuelve ``[]`` para que el flujo SQL/lexico actue de respaldo.
    """
    if is_general_question(question, company.ticker):
        return []
    try:
        from app.services.unified_retrieval import retrieve_unified

        result = retrieve_unified(
            question,
            tenant_id=tenant_id,
            db=db,
            limit=6,
            ticker=company.ticker,
            include_lexical=False,
        )
    except Exception:  # noqa: BLE001 - conservar el respaldo SQL
        unavailable.append("La búsqueda documental no estuvo disponible; se consultaron las fuentes de respaldo.")
        return []
    if result.degraded:
        if all(code.endswith("_abstained") for code in result.degraded):
            unavailable.append("El índice verificado no encontró pasajes que superaran el corte de relevancia.")
        else:
            unavailable.append("La búsqueda documental fue parcial; se consultaron las fuentes restantes.")
    if result.abstain or not result.passages:
        return []

    legacy_ids = [
        p.entity_id
        for p in result.passages
        if p.origin == "legacy_vector" and type(p.entity_id) is int
    ]
    hydrated: dict[int, tuple[DocumentChunk, Document]] = {}
    if legacy_ids:
        for chunk, doc in db.execute(
            select(DocumentChunk, Document)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.id.in_(legacy_ids),
                DocumentChunk.tenant_id == tenant_id,
                Document.tenant_id == tenant_id,
                Document.company_id == company.id,
            )
        ).all():
            hydrated[chunk.id] = (chunk, doc)

    citations: list[dict] = []
    for p in result.passages:
        if p.origin == "knowledge_rag_v2" and p.verified:
            url = build_citation_deep_link(
                source_url=_url(p.source_uri),
                chunk_id=p.point_id,
                page_start=p.page_number,
                ticker=company.ticker,
            )
            citations.append(
                {
                    "id": p.label or f"document_chunk:kr:{p.point_id}",
                    "kind": "document_chunk",
                    "source": p.title or f"Documento {company.ticker}",
                    "url": url,
                    "as_of": p.as_of or p.published_date or "fecha sin datos",
                    "excerpt": clip_words(p.text, 450, ellipsis=""),
                    # A verified index passage proves the match to the stored
                    # text, not who published it. For virtual filings require
                    # in addition a known regulator URL and a recorded date.
                    **_document_provenance(p.doc_type, primary_allowed=(
                        bool(_url(p.source_uri) and re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T.*)?", p.published_date or p.as_of or ""))
                        and source_tier_key(url=p.source_uri) == "tier_1_regulatory"
                    )),
                }
            )
        elif p.origin == "legacy_vector" and type(p.entity_id) is int:
            pair = hydrated.get(p.entity_id)
            if pair is None:
                continue
            chunk, doc = pair
            safe_url = _url(doc.source_url)
            if not safe_url or not doc.published_at:
                continue
            citations.append(
                {
                    "id": f"document_chunk:{chunk.id}",
                    "kind": "document_chunk",
                    "source": doc.title,
                    "url": build_citation_deep_link(
                        source_url=safe_url,
                        chunk_id=chunk.id,
                        page_start=getattr(chunk, "page_number", None),
                    ),
                    "as_of": doc.published_at.isoformat(),
                    "excerpt": clip_words(chunk.text, 450, ellipsis=""),
                    **_document_provenance(doc.source_type),
                }
            )
    return citations


def _evidence(
    db: Session, company: Company, tenant_id: int, question: str, *, unavailable: list[str],
) -> list[dict]:
    rag_citations = _rag_document_citations(db, company, tenant_id, question, unavailable=unavailable)
    citations = []
    facts = db.scalars(select(FinancialFact).where(
        FinancialFact.tenant_id == tenant_id, FinancialFact.company_id == company.id,
        FinancialFact.source_id.is_not(None), FinancialFact.is_reported.is_(True),
    ).order_by(desc(FinancialFact.created_at)).limit(200)).all()
    document_ids = {fact.source_id for fact in facts}
    documents = db.scalars(select(Document).where(
        Document.tenant_id == tenant_id, Document.company_id == company.id,
        Document.id.in_(document_ids),
    )).all() if document_ids else []
    by_doc = {doc.id: doc for doc in documents}
    for row in facts:
        document = by_doc.get(row.source_id)
        if document is None or not _url(document.source_url):
            continue
        citations.append({"id": f"financial_fact:{row.id}", "kind": "financial_fact",
                          "source": document.title, "url": _url(document.source_url),
                          "as_of": f"{row.fiscal_year or 'año no indicado'} {row.period}",
                          "excerpt": f"{row.metric}: {row.value} {row.unit}",
                          **_document_provenance(document.source_type)})
    news = db.scalars(select(NewsEvent).where(
        NewsEvent.tenant_id == tenant_id, NewsEvent.company_id == company.id,
    ).order_by(desc(NewsEvent.date)).limit(200)).all()
    for row in news:
        provenance = row.metadata_ or {}
        date_source = provenance.get("date_source")
        if provenance.get("connector") == "gdelt" and date_source == "source":
            date_source = "gdelt_first_seen"  # legacy GDELT `seendate`
        headline = provenance.get("source_headline")
        if not _url(row.url) or date_source not in {"source", "gdelt_first_seen"} or not isinstance(headline, str) or not headline.strip():
            continue
        label = "primera detección GDELT" if date_source == "gdelt_first_seen" else "fecha de la fuente"
        citations.append({"id": f"news_event:{row.id}", "kind": "news_event",
                          "source": row.source, "url": _url(row.url),
                          "as_of": f"{row.date.isoformat()} ({label})", "excerpt": clip_words(headline.strip(), 500, ellipsis="")})
    # Seek document candidates using the question, not merely the 100 newest
    # chunks. The cap bounds work, and empty/low-overlap results fail closed.
    chunks = db.execute(select(DocumentChunk, Document).join(Document, DocumentChunk.document_id == Document.id).where(
        DocumentChunk.tenant_id == tenant_id, Document.tenant_id == tenant_id,
        Document.company_id == company.id,
    ).order_by(desc(Document.published_at)).limit(2000)).all()
    for chunk, doc in chunks:
        if not _url(doc.source_url) or not doc.published_at:
            continue
        citations.append({"id": f"document_chunk:{chunk.id}", "kind": "document_chunk",
                          "source": doc.title,
                          "url": build_citation_deep_link(
                              source_url=_url(doc.source_url),
                              chunk_id=chunk.id,
                              page_start=getattr(chunk, "page_number", None),
                          ),
                          "as_of": doc.published_at.isoformat(), "excerpt": clip_words(chunk.text, 450, ellipsis=""),
                          **_document_provenance(doc.source_type)})
    citations.extend(_thesis_citations(db, company, tenant_id))
    ranked_sql = _rank(citations, question, company.ticker, company.name)
    if not rag_citations:
        return ranked_sql
    seen_ids = {c["id"] for c in rag_citations}
    seen_excerpts = {" ".join((c.get("excerpt") or "").split()).lower() for c in rag_citations}
    merged = list(rag_citations)
    for item in ranked_sql:
        excerpt_key = " ".join((item.get("excerpt") or "").split()).lower()
        if item["id"] in seen_ids or (excerpt_key and excerpt_key in seen_excerpts):
            continue
        seen_ids.add(item["id"])
        if excerpt_key:
            seen_excerpts.add(excerpt_key)
        merged.append(item)
    return merged


def _money(value, currency: str | None) -> str:
    """USD en formato en-US ($120.50); el resto de divisas, es-ES con su código."""
    amount = float(value)
    if currency == "USD":
        return f"${amount:,.2f}"
    text = f"{amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{text} {currency or ''}".strip()


def _thesis_citations(db: Session, company: Company, tenant_id: int) -> list[dict]:
    """Tesis guardada del tenant. Cifras (valores, margen de seguridad) solo de
    una tesis PUBLICADA, tal como se guardaron; un borrador se cita como borrador,
    sin cifras ni margen."""
    versions = db.scalars(select(ThesisVersion).where(
        ThesisVersion.tenant_id == tenant_id, ThesisVersion.company_id == company.id,
    ).order_by(desc(ThesisVersion.version)).limit(20)).all()
    if not versions:
        return []
    latest = versions[0]
    published = next((v for v in versions if v.status == "published"), None)

    def stamp(thesis: ThesisVersion) -> str:
        # Día de Madrid (no el día UTC: de 0 a 2 h salía el anterior).
        return local_today(thesis.created_at).isoformat() if thesis.created_at else "fecha sin datos"

    def record(thesis: ThesisVersion, excerpt: str) -> dict:
        return {"id": f"thesis_record:{thesis.id}", "kind": "thesis_record",
                "source": f"Tesis v{thesis.version} de {company.ticker}", "url": None,
                "as_of": stamp(thesis), "excerpt": excerpt}

    def figures(thesis: ThesisVersion) -> str:
        reason = thesis_withheld_reason(db, thesis)
        if reason:
            return archived_thesis_notice(thesis, reason)
        parts = [f"Tesis v{thesis.version} publicada, rating {thesis.rating}."]
        values = [("bajista", thesis.bear_value), ("base", thesis.base_value), ("alcista", thesis.bull_value)]
        shown = [f"{label} {_money(v, company.currency)}" for label, v in values if v is not None]
        if shown:
            parts.append("Valoración por acción: " + ", ".join(shown) + ".")
        if thesis.expected_value is not None:
            parts.append(f"Valor esperado {_money(thesis.expected_value, company.currency)}.")
        if thesis.margin_of_safety is not None:
            mos, mos_reason = guarded_stored_margin(thesis.margin_of_safety)
            if mos is not None:
                parts.append(f"Margen de seguridad archivado {mos * 100:,.1f} %".replace(".", ",") + ". "
                             + historical_margin_note(thesis.valuation_basis))
            else:
                parts.append(
                    "Margen de seguridad archivado: no calculable ("
                    + (percent_sanity_reason_es(mos_reason) or "sin cifras comparables")
                    + "). " + historical_margin_note(thesis.valuation_basis)
                )
        if thesis.executive_summary:
            parts.append(clip_words(thesis.executive_summary.strip(), 300, ellipsis=""))
        return " ".join(parts)

    citations = []
    if published is not None:
        citations.append(record(published, figures(published)))
    if latest is not published:
        citations.append(record(
            latest,
            f"Tesis v{latest.version} en estado {latest.status}: borrador sin publicar, sin cifras de "
            "valoración ni margen de seguridad.",
        ))
    return citations


def _linked_review_news(db: Session, review: ResearchReview, company: Company, tenant_id: int) -> list[dict]:
    """A selected review is a source anchor, never evidence for another tenant."""
    if not review.news_event_id:
        return []
    row = db.scalar(select(NewsEvent).where(
        NewsEvent.id == review.news_event_id, NewsEvent.tenant_id == tenant_id,
        NewsEvent.company_id == company.id,
    ))
    if row is None:
        return []
    provenance = row.metadata_ or {}
    headline = provenance.get("source_headline")
    date_source = provenance.get("date_source")
    if provenance.get("connector") == "gdelt" and date_source == "source":
        date_source = "gdelt_first_seen"
    if not _url(row.url) or date_source not in {"source", "gdelt_first_seen"} or not isinstance(headline, str) or not headline.strip():
        return []
    label = "primera detección GDELT" if date_source == "gdelt_first_seen" else "fecha de la fuente"
    return [{"id": f"news_event:{row.id}", "kind": "news_event", "source": row.source,
             "url": _url(row.url), "as_of": f"{row.date.isoformat()} ({label})",
             "excerpt": clip_words(headline.strip(), 500, ellipsis="")}]


def _asks_about_selected_review(question: str, ticker: str) -> bool:
    # Only deictic/general follow-ups use the anchor. A specific new topic must
    # still match retrieved evidence; adding 'review' must not bypass ranking.
    terms = _tokens(question) - _tokens(ticker)
    context_words = _GENERAL | {"noticia", "revision", "ticket", "articulo", "esta", "esto", "esa", "ese", "ella", "ello", "explicamelo", "explicala"}
    return bool(terms) and not (terms - context_words)


def _dca_response(db: Session, company: Company, tenant_id: int, mode: str, review) -> dict:
    """Read stored DCA or calculate from persisted closes only. No writes/network/LLM."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.services.brain_context_tools import _dca_stale_age, dca_answer
    from app.services.dca_level_reader import read_dca_levels
    from app.services.dca_signal_engine import current_verdict
    from app.services.dca_signal_service import _db_history, build_bars, settled_through

    now = datetime.now(ZoneInfo("America/New_York"))
    today = now.date()
    readings = read_dca_levels(db, tenant_id, [company.ticker])
    reading = (readings or {}).get(company.ticker.upper())
    missing = []
    if reading is not None:
        text = dca_answer(db, tenant_id, company, today=today).answer
        stamp = reading.signal_date
        if _dca_stale_age(stamp, today) is not None:
            missing.append("El último nivel guardado está desactualizado; no confirma el nivel de hoy.")
    else:
        history = _db_history(db, company, through=settled_through(now))
        rows = history.rows
        if rows and not any(row.adj_close for row in rows):
            response = _empty(mode, f"{company.ticker}: sin nivel DCA guardado; la serie local no tiene cierres ajustados y no permite descartar splits. No doy un nivel sin verificarlo.")
            response["review_id"] = review.id if review else None
            return response
        bars, _factor = build_bars(rows)
        verdict = current_verdict(bars, today=today) if bars else None
        if verdict is None:
            response = _empty(mode, f"{company.ticker}: sin nivel DCA guardado y cierres locales insuficientes para calcularlo.")
            response["review_id"] = review.id if review else None
            return response
        stamp = verdict.signal_date
        currency = history.currency or company.currency or "divisa no declarada"
        close = max(rows, key=lambda row: row.day).close
        state = "mes en formación, provisional" if verdict.status == "forming" else "mes cerrado"
        text = (f"{company.ticker}: {verdict.zone['label']} ({verdict.zone['zone']}). "
                f"Cierre usado {close:.2f} {currency} del {stamp.isoformat()}; {state}. "
                f"Calculado en solo lectura con {len(bars)} cierres locales desde {min(b.day for b in bars).isoformat()}; "
                "no es una señal guardada ni una orden de compra.")
        missing.append("Sin nivel DCA guardado: cálculo limitado al histórico local disponible, sin descargar ni guardar datos.")
        if _dca_stale_age(stamp, today) is not None:
            missing.append("Cierres desactualizados: este cálculo no confirma el nivel de hoy.")
    citation_id = f"market_observation:dca:{company.ticker}"
    if missing:
        text += "\n" + "\n".join(missing)
    return {"mode": mode, "status": "answered", "answer": text,
            "sections": [{"key": "calculations", "body": text, "citation_ids": [citation_id]}],
            "citations": [{"id": citation_id, "kind": "market_observation",
                           "source": f"Fórmula DCA · {company.ticker} · datos locales",
                           "url": None, "as_of": stamp.isoformat() if stamp else None, "excerpt": text}],
            "missing_data": missing, "suggested_next_steps": [],
            "review_id": review.id if review else None, "writeback": False}


def answer(db: Session, payload) -> dict:
    tenant_id = _tenant(db)
    if not payload.ticker:
        return _empty(payload.mode, "Indica un ticker para recuperar fuentes verificables del espacio de trabajo.")
    company = _company(db, payload.ticker)
    foreign = _foreign_ticker(db, payload.question, company.ticker)
    if foreign is not None:
        target = db.scalar(select(Company).where(Company.ticker == foreign))
        if target is None:
            response = _empty(payload.mode, f"La pregunta es sobre {foreign}, sin empresa registrada; "
                                           f"no se cita evidencia de {company.ticker}.")
            return response
        company = target
    review = _review(db, payload.review_id, company.id, tenant_id)
    from app.services.brain_context_tools import _DCA_RE, _ORDER_RE

    if _DCA_RE.search(payload.question) and not _ORDER_RE.search(_DCA_RE.sub(" ", payload.question)):
        return _dca_response(db, company, tenant_id, payload.mode, review)
    anchored = review is not None and _asks_about_selected_review(payload.question, company.ticker)
    unavailable: list[str] = []
    citations = (_linked_review_news(db, review, company, tenant_id) if anchored
                 else _evidence(db, company, tenant_id, payload.question, unavailable=unavailable))
    if not citations:
        response = _empty(payload.mode, " ".join([f"Sin datos citables para {company.ticker}.", *unavailable]))
        if unavailable:
            response["missing_data"] = [f"Sin datos citables para {company.ticker}.", *unavailable]
        response["review_id"] = review.id if review else None
        return response
    # The deterministic baseline quotes only retrieved, tenant-validated rows.
    # It is not an LLM conclusion and does not elevate a headline to a fact.
    selected = [dict(citation) for citation in citations[:6]]
    lines: list[str] = []
    facts: list[tuple[str, str]] = []
    context: list[tuple[str, str]] = []
    for citation in selected:
        stamp = re.sub(r"(\d{4}-\d{2}-\d{2})T[\d:.+\-Z]+", r"\1", citation["as_of"] or "fecha sin datos")
        is_primary = citation.get("is_primary") is True
        kind = citation["kind"]
        if kind in {"document_chunk", "financial_fact"} and not is_primary:
            # Expose the classification on the citation the UI already renders,
            # without extending the API schema; the raw type stays internal.
            citation["source"] += " (fuente no primaria)"
            label = "Extracto atribuido, sin confirmación primaria"
        elif kind == "financial_fact":
            label = "Dato documentado en"
        elif kind == "thesis_record":
            label = "Registro guardado"
        elif kind == "document_chunk":
            label = "Extracto de"
        else:
            label = "Titular atribuido a"
        line = f"{label} {citation['source']} ({stamp}): {citation['excerpt']} [{citation['id']}]"
        lines.append(line)
        (facts if is_primary else context).append((line, citation["id"]))
    primary = bool(facts)
    note = ("Fuente primaria documental disponible para consulta; este resumen no verifica el documento completo."
            if primary else "Fuente primaria no consultada o no disponible; los titulares y extractos no confirman por sí solos sus afirmaciones.")
    if is_general_question(payload.question, company.ticker):
        note = "Pregunta general: se muestran las fuentes más recientes, sin filtrar por tema. " + note
    if payload.mode == "guide":
        note += " Contrasta el documento primario antes de aceptar una conclusión del ticket."
    note = " ".join([note, *unavailable])
    missing = [] if primary else ["Fuente primaria no consultada o no disponible."]
    sections = [
        {"key": key, "body": "\n".join(line for line, _ in rows),
         "citation_ids": [cid for _, cid in rows]}
        for key, rows in (("facts", facts), ("inferences", context)) if rows
    ]
    sections.append({"key": "insufficient_data", "body": note, "citation_ids": []})
    return {"mode": payload.mode, "status": "answered", "answer": "\n".join([*lines, note]),
            "sections": sections,
            "citations": selected,
            "missing_data": [*missing, *unavailable],
            "suggested_next_steps": ["Abrir las fuentes y contrastar los hechos antes de concluir."],
            "review_id": review.id if review else None, "writeback": False}


def _empty(mode: str, reason: str) -> dict:
    return {"mode": mode, "status": "insufficient_data", "answer": reason,
            "sections": [{"key": "insufficient_data", "body": reason, "citation_ids": []}],
            "citations": [], "missing_data": [reason],
            "suggested_next_steps": ["Aporta o conecta una fuente con fecha y URL para este ticker."],
            "review_id": None, "writeback": False}
