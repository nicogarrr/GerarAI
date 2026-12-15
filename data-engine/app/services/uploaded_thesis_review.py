"""Revision de una tesis subida: el Cerebro corrige con fuente, no reescribe.

Dos comprobaciones deterministas sobre los fragmentos del documento:

1. PER citado en el texto frente al PER actual canonico (precio / BPA
   diluido TTM, la misma definicion de la ficha; ``load_screener_ratios``).
   Si se desvia mas del 20 %, hallazgo ``per_desactualizado`` con la cita
   exacta del documento (fragmento y pagina) y la procedencia del dato
   actual. Sin PER actual fiable no se inventa: se declara sin_datos.
2. Noticias posteriores a la tesis que pueden invalidarla (recorte de
   guias, profit warning, fraude, quiebra, dilucion...): titular, fecha,
   fuente y URL de ``news_events`` de la empresa. Son candidatas a
   invalidacion para que el autor decida, nunca un veredicto automatico.

El resultado se guarda en ``metadata.review`` del documento y lo expone la
Biblioteca; el texto original del autor no se toca.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, KnowledgeChunk, KnowledgeDocument, NewsEvent

PER_DEVIATION_THRESHOLD = 0.20
MAX_FINDINGS = 20

# «PER de 18», «P/E 18,5x», «cotiza a 18 veces beneficios», «18x PER».
_PER_PATTERNS = (
    re.compile(
        r"\b(?:PER|P/E|precio[- ]beneficio|price[- ]earnings)\b[^0-9]{0,24}"
        r"(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:x|veces)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:x|veces)\s+(?:el\s+)?(?:PER|beneficios?|earnings)\b",
        re.IGNORECASE,
    ),
)

_INVALIDATION_TERMS = (
    "profit warning", "recorte de guias", "recorta guias", "rebaja guias",
    "guidance cut", "cuts guidance", "lowered guidance", "fraude", "fraud",
    "quiebra", "bankruptcy", "chapter 11", "suspension de pagos",
    "ampliacion de capital", "dilucion", "dilution", "offering",
    "demanda colectiva", "class action", "sec investigation",
    "investigacion de la sec", "restatement", "reformulacion",
    "going concern", "despidos masivos", "mass layoffs",
)


def _fold(text: str) -> str:
    import unicodedata

    return "".join(
        char
        for char in unicodedata.normalize("NFKD", (text or "").lower())
        if not unicodedata.combining(char)
    )


def extract_per_claims(chunks: list[KnowledgeChunk]) -> list[dict[str, Any]]:
    """Cifras de PER afirmadas en el documento, con su cita exacta."""
    claims: list[dict[str, Any]] = []
    seen: set[float] = set()
    for chunk in chunks:
        for pattern in _PER_PATTERNS:
            for match in pattern.finditer(chunk.content or ""):
                try:
                    value = float(match.group(1).replace(",", "."))
                except ValueError:
                    continue
                if not (1 <= value <= 500) or value in seen:
                    continue
                seen.add(value)
                start = max(0, match.start() - 90)
                quote = " ".join((chunk.content or "")[start:match.end() + 90].split())
                claims.append({
                    "claimed_per": value,
                    "quote": quote[:280],
                    "chunk_index": chunk.chunk_index,
                    "page_number": chunk.page_number,
                })
                if len(claims) >= 10:
                    return claims
    return claims


def review_uploaded_thesis(db: Session, document: KnowledgeDocument) -> dict[str, Any]:
    """Revisa la tesis y persiste el resultado en ``metadata.review``."""
    chunks = list(
        db.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.knowledge_document_id == document.id)
            .order_by(KnowledgeChunk.chunk_index)
            .limit(1000)
        ).all()
    )
    findings: list[dict[str, Any]] = []
    ticker = (document.ticker or "").strip().upper() or None
    company = (
        db.scalar(select(Company).where(Company.ticker == ticker)) if ticker else None
    )

    # 1) PER citado vs PER actual canonico.
    claims = extract_per_claims(chunks)
    current_per: float | None = None
    per_provenance: dict[str, Any] = {}
    if ticker and claims:
        try:
            from app.services.screener_fundamentals import load_screener_ratios

            ratios = load_screener_ratios(db, {ticker}).get(ticker) or {}
            raw_per = ratios.get("pe")
            current_per = float(raw_per) if isinstance(raw_per, (int, float)) and raw_per > 0 else None
            provenance = ratios.get("ratioProvenance") or ratios.get("provenance") or {}
            facts = provenance.get("facts") if isinstance(provenance, dict) else None
            if isinstance(facts, dict) and isinstance(facts.get("pe"), dict):
                per_provenance = facts["pe"]
        except Exception:
            current_per = None
    for claim in claims:
        if current_per is None:
            findings.append({
                "kind": "per_sin_dato_actual",
                **claim,
                "message": (
                    "La tesis cita un PER pero no hay PER actual fiable de "
                    f"{ticker or 'la empresa'} para contrastarlo."
                ),
                "source": None,
            })
            continue
        deviation = abs(claim["claimed_per"] - current_per) / current_per
        if deviation > PER_DEVIATION_THRESHOLD:
            findings.append({
                "kind": "per_desactualizado",
                **claim,
                "current_per": round(current_per, 2),
                "deviation_pct": round(deviation * 100, 1),
                "message": (
                    f"La tesis cita un PER de {claim['claimed_per']:g} y el PER "
                    f"actual de {ticker} es {current_per:.1f} "
                    f"({deviation * 100:.0f} % de diferencia): la valoracion "
                    "de la tesis parte de una cifra ya no vigente."
                ),
                "source": {
                    "label": "PER actual (precio / BPA diluido, definicion de la ficha)",
                    "ticker": ticker,
                    "provenance": per_provenance or None,
                },
            })

    # 2) Noticias posteriores que pueden invalidar la tesis.
    if company is not None:
        since = None
        if document.publication_date is not None:
            since = datetime.combine(document.publication_date, time.min, tzinfo=UTC)
        elif document.created_at is not None:
            since = document.created_at
            if since.tzinfo is None:
                since = since.replace(tzinfo=UTC)
        query = (
            select(NewsEvent)
            .where(NewsEvent.company_id == company.id)
            .order_by(NewsEvent.date.desc())
            .limit(200)
        )
        if since is not None:
            query = query.where(NewsEvent.date > since - timedelta(days=1))
        for event in db.scalars(query).all():
            haystack = _fold(f"{event.title} {event.summary or ''}")
            matched = [term for term in _INVALIDATION_TERMS if _fold(term) in haystack]
            if not matched and not (event.affected_thesis or event.requires_update):
                continue
            findings.append({
                "kind": "noticia_posible_invalidacion",
                "message": (
                    "Noticia posterior a la tesis que puede invalidar sus "
                    f"supuestos ({', '.join(matched[:3]) or 'marcada como relevante'}): "
                    f"{event.title}"
                ),
                "source": {
                    "label": event.source,
                    "title": event.title,
                    "url": event.url,
                    "date": event.date.isoformat() if event.date else None,
                },
            })
            if len(findings) >= MAX_FINDINGS:
                break

    review = {
        "checked_at": datetime.now(UTC).isoformat(),
        "ticker": ticker,
        "per_claims": len(claims),
        "current_per": round(current_per, 2) if current_per is not None else None,
        "findings": findings[:MAX_FINDINGS],
        "status": "con_hallazgos" if findings else "sin_hallazgos",
    }
    meta = dict(document.metadata_ or {})
    meta["review"] = review
    document.metadata_ = meta
    db.commit()
    return review
