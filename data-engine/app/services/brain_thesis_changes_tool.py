"""Cerebro: cambios de tesis viva leídos en el chat (solo lectura).

La tarjeta de cambio de la ficha ya muestra cita exacta, supuesto afectado,
importe/peso y decisión guardada, pero el Cerebro no leía ``ThesisChange``:
«¿qué cambió en mi tesis de X y qué decidí?» caía en el flujo general. Aquí
se expone esa misma lectura, por tenant y sin escribir nada:

- cambio (tipo, dirección, materialidad, fecha, resumen) con dedup por
  resumen normalizado (misma ingesta múltiple no se cuenta dos veces);
- cita exacta y fuente desde ``ClaimEvidence`` (emparejado por afirmación
  afectada + tipo de relación + cercanía temporal, igual que la tarjeta;
  fuera de 1 h no se adjunta nada: mejor sin cita que la de otro suceso);
- supuesto afectado = afirmación enlazada y métricas afectadas;
- versión publicada de la tesis (la del cambio si está publicada; si no,
  la última publicada, declarando cuál);
- importe y peso en cartera con la misma regla que Cartera (peso solo si
  todo el denominador está valorado; si no, N/D declarado);
- decisión guardada = estado del aviso enlazado (reconocido/cerrado con
  fecha) o «sin decisión guardada» si sigue abierto;
- huella de la evidencia (sha256 de cita+fuente) y huella del aviso.

Sin cambios guardados se declara; no se inventa ningún cambio.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models.entities import (
    Claim,
    ClaimEvidence,
    Company,
    Position,
    ResearchAlert,
    ResearchReview,
    ThesisChange,
    ThesisVersion,
)
from app.schemas import ChatResponse
from app.services.position_value import gross_weight_pct, position_base_value

_ASKS_CHANGES_RE = re.compile(
    r"(?i)(?:qu[eé]\s+(?:ha\s+)?cambi\w*|cambios?\s+de\s+(?:mi\s+|la\s+)?tesis"
    r"|qu[eé]\s+decid[ií]|decisi[oó]n\s+(?:guardada|sobre\s+el\s+aviso)"
    r"|what\s+changed\s+in\s+my\s+thesis|thesis\s+changes|what\s+did\s+i\s+decide)"
    r"[^.]{0,60}\btesis\b|\btesis\b[^.]{0,60}(?:cambi\w*|decid\w*)"
    r"|what\s+changed\s+in\s+my\s+thesis|thesis\s+changes"
)

_EVIDENCE_TYPE_BY_CHANGE = {
    "claim_supported": "supports",
    "claim_contradiction": "contradicts",
    "claim_superseded": "supersedes",
    "claim_stale": "context",
    "claim_uncertain": "uncertain",
    "earnings_update": None,
}

_DIRECTION_ES = {
    "positive": "a favor",
    "negative": "en contra",
    "mixed": "mixto",
    "neutral": "neutro",
}


def asks_thesis_changes(question: str) -> bool:
    return bool(_ASKS_CHANGES_RE.search((question or "").strip()))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _dedupe_key(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()[:200]


def _evidence_for(
    db: Session, tenant: int, changes: list[ThesisChange]
) -> dict[int, list[dict[str, Any]]]:
    claim_ids = sorted({cid for c in changes for cid in (c.affected_claim_ids or [])})
    if not claim_ids:
        return {}
    claims = {
        c.id: c
        for c in db.scalars(
            select(Claim).where(Claim.id.in_(claim_ids), Claim.tenant_id == tenant)
        ).all()
    }
    rows = db.scalars(
        select(ClaimEvidence)
        .where(ClaimEvidence.claim_id.in_(claim_ids), ClaimEvidence.tenant_id == tenant)
        .order_by(ClaimEvidence.created_at)
    ).all()
    by_claim: dict[int, list[ClaimEvidence]] = {}
    for row in rows:
        by_claim.setdefault(row.claim_id, []).append(row)
    out: dict[int, list[dict[str, Any]]] = {}
    for change in changes:
        if change.change_type not in _EVIDENCE_TYPE_BY_CHANGE:
            continue
        wanted = _EVIDENCE_TYPE_BY_CHANGE[change.change_type]
        picked: list[dict[str, Any]] = []
        for claim_id in change.affected_claim_ids or []:
            claim = claims.get(claim_id)
            if claim is None or change.created_at is None:
                continue
            candidates = [
                e
                for e in by_claim.get(claim_id, [])
                if (wanted is None or e.evidence_type == wanted)
                and e.created_at is not None
                and abs(_aware(e.created_at) - _aware(change.created_at)) <= timedelta(hours=1)
            ]
            if not candidates:
                continue
            evidence = min(
                candidates, key=lambda e: abs(_aware(e.created_at) - _aware(change.created_at))
            )
            fingerprint = hashlib.sha256(
                f"{evidence.quote or ''}|{evidence.source_url or ''}".encode()
            ).hexdigest()[:16]
            picked.append(
                {
                    "claim_id": claim_id,
                    "assumption": claim.statement,
                    "claim_status": claim.status,
                    "evidence_type": evidence.evidence_type,
                    "quote": evidence.quote,
                    "source_url": evidence.source_url,
                    "evidence_fingerprint": fingerprint,
                    "created_at": evidence.created_at.isoformat() if evidence.created_at else None,
                }
            )
        if picked:
            out[change.id] = picked
    return out


def _decisions_for(
    db: Session, tenant: int, changes: list[ThesisChange]
) -> dict[int, dict[str, Any]]:
    change_ids = [c.id for c in changes]
    if not change_ids:
        return {}
    reviews = db.scalars(
        select(ResearchReview).where(
            ResearchReview.tenant_id == tenant,
            ResearchReview.thesis_change_id.in_(change_ids),
        )
    ).all()
    review_to_change = {r.id: r.thesis_change_id for r in reviews}
    if not review_to_change:
        return {}
    alerts = db.scalars(
        select(ResearchAlert)
        .where(
            ResearchAlert.tenant_id == tenant,
            ResearchAlert.review_id.in_(list(review_to_change)),
        )
        .order_by(ResearchAlert.id.desc())
    ).all()
    out: dict[int, dict[str, Any]] = {}
    for alert in alerts:
        change_id = review_to_change.get(alert.review_id)
        if change_id is None or change_id in out:
            continue
        if alert.status == "acknowledged":
            decision, when = "mantener_tesis", alert.acknowledged_at
        elif alert.status == "resolved":
            decision, when = "cerrar_aviso", alert.resolved_at
        else:
            decision, when = None, None
        out[change_id] = {
            "alert_id": alert.id,
            "alert_status": alert.status,
            "alert_fingerprint": alert.fingerprint,
            "decision": decision,
            "decided_at": when.isoformat() if when else None,
        }
    return out


def _published_version(
    db: Session, tenant: int, company: Company, change: ThesisChange
) -> dict[str, Any] | None:
    version = None
    basis = None
    if change.to_version_id:
        candidate = db.scalar(
            select(ThesisVersion).where(
                ThesisVersion.id == change.to_version_id,
                ThesisVersion.tenant_id == tenant,
                ThesisVersion.company_id == company.id,
            )
        )
        if candidate is not None and candidate.status == "published":
            version, basis = candidate, "version_del_cambio"
    if version is None:
        version = db.scalars(
            select(ThesisVersion)
            .where(
                ThesisVersion.tenant_id == tenant,
                ThesisVersion.company_id == company.id,
                ThesisVersion.status == "published",
            )
            .order_by(ThesisVersion.version.desc())
        ).first()
        basis = "ultima_publicada" if version is not None else None
    if version is None:
        return None
    return {
        "thesis_version_id": version.id,
        "version": version.version,
        "status": version.status,
        "rating": version.rating,
        "basis": basis,
    }


def _holding(db: Session, tenant: int, company: Company) -> dict[str, Any]:
    book = list(
        db.scalars(
            select(Position).where(Position.tenant_id == tenant, Position.quantity != 0)
        ).all()
    )
    own = [p for p in book if p.company_id == company.id]
    if not own:
        return {"held": False, "value": None, "currency": None, "weight_pct": None, "as_of": None}
    book_values = [position_base_value(p) for p in book]
    own_values = [v for p, v in zip(book, book_values, strict=True) if p.company_id == company.id]
    bases = {p.base_currency or "EUR" for p in book}
    value = (
        float(sum((v for v in own_values if v is not None), Decimal(0)))
        if all(v is not None for v in own_values)
        else None
    )
    # Peso solo con todo el denominador valorado y una sola divisa base:
    # una suma parcial no es el peso en cartera (misma regla que Cartera).
    complete = all(v is not None for v in book_values) and len(bases) == 1
    # Base bruta canonica de Cartera, cortos incluidos en numerador y
    # denominador: antes el libro era solo largos y un largo de 150 con
    # un corto de -50 en otra empresa pesaba 100 % aqui y 75 % en
    # Cartera; la propia posicion corta ni constaba como tenida.
    weight = gross_weight_pct(value, book_values) if complete else None
    as_of = max((p.as_of for p in own if p.as_of), default=None)
    return {
        "held": True,
        "value": value,
        "currency": next(iter(bases)) if len(bases) == 1 else None,
        "weight_pct": weight,
        "as_of": as_of.isoformat() if as_of else None,
        "position_ids": [p.id for p in own],
    }


def thesis_changes_context(
    db: Session, tenant: int, company: Company, *, limit: int = 5
) -> dict[str, Any]:
    """Cambios de tesis guardados con cita, supuesto, versión, importe/peso
    y decisión. Solo lectura, por tenant."""
    rows = list(
        db.scalars(
            select(ThesisChange)
            .where(ThesisChange.tenant_id == tenant, ThesisChange.company_id == company.id)
            .order_by(ThesisChange.created_at.desc(), ThesisChange.id.desc())
            .limit(limit * 4)
        ).all()
    )
    visible: list[ThesisChange] = []
    seen: set[str] = set()
    for row in rows:
        key = _dedupe_key(row.summary)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        visible.append(row)
        if len(visible) >= limit:
            break
    evidence = _evidence_for(db, tenant, visible)
    decisions = _decisions_for(db, tenant, visible)
    changes = [
        {
            "thesis_change_id": c.id,
            "change_type": c.change_type,
            "impact_direction": c.impact_direction,
            "materiality_score": c.materiality_score,
            "summary": c.summary,
            "affected_claim_ids": c.affected_claim_ids or [],
            "affected_metrics": c.affected_metrics or [],
            "requires_review": c.requires_review,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "evidence": evidence.get(c.id, []),
            "published_version": _published_version(db, tenant, company, c),
            "decision": decisions.get(c.id),
        }
        for c in visible
    ]
    return {
        "status": "ok" if changes else "sin_cambios",
        "ticker": company.ticker,
        "changes": changes,
        "holding": _holding(db, tenant, company),
    }


def answer_thesis_changes_question(
    db: Session, question: str, tenant: int, company: Company | None
) -> ChatResponse | None:
    if not asks_thesis_changes(question) or company is None:
        return None
    ctx = thesis_changes_context(db, tenant, company)
    english = _english()
    holding = ctx["holding"]
    if not ctx["changes"]:
        line = (
            f"{company.ticker}: no saved thesis changes; nothing to decide from stored data."
            if english
            else f"{company.ticker}: sin cambios de tesis guardados; no hay decisión que contar desde los datos guardados."
        )
        return ChatResponse(
            answer=line,
            sources=[],
            model="deterministic",
            prompt_version="brain-thesis-changes-v1",
            confidence=0,
            llm_trace={"path": "thesis_changes_empty", "provider_calls": 0, "generated": False},
        )
    lines = [f"Cambios guardados en tu tesis de {company.ticker} (más reciente primero):"]
    if holding["held"]:
        if holding["value"] is not None:
            weight = (
                f"{str(holding['weight_pct']).replace('.', ',')} % de tu cartera"
                if holding["weight_pct"] is not None
                else "peso N/D (denominador incompleto)"
            )
            lines.append(
                f"En cartera: {holding['value']:,.2f} {holding['currency'] or ''}, {weight}"
                + (f", a {holding['as_of']}." if holding["as_of"] else ".")
            )
        else:
            lines.append("En cartera, pero sin valor completo guardado: importe y peso N/D.")
    else:
        lines.append("Sin posición abierta guardada en esta empresa.")
    sources: list[dict] = []
    for change in ctx["changes"]:
        direction = _DIRECTION_ES.get(change["impact_direction"], change["impact_direction"])
        lines.append(
            f"- [{change['created_at'] or 'sin fecha'}] {change['summary']} "
            f"(dirección {direction}, materialidad {change['materiality_score']}) "
            f"[thesis_change:{change['thesis_change_id']}]"
        )
        for item in change["evidence"]:
            lines.append(f"  Supuesto afectado: {item['assumption']}")
            if item["quote"]:
                lines.append(f"  Cita exacta: «{item['quote']}»")
            if item["source_url"]:
                lines.append(f"  Fuente: {item['source_url']}")
                sources.append(
                    {
                        "type": "thesis_change_evidence",
                        "id": change["thesis_change_id"],
                        "title": f"{company.ticker}: cita del cambio de tesis",
                        "url": item["source_url"],
                    }
                )
            lines.append(f"  Huella de la evidencia: {item['evidence_fingerprint']}")
        if change["affected_metrics"]:
            lines.append(f"  Métricas afectadas: {', '.join(change['affected_metrics'])}")
        version = change["published_version"]
        if version:
            lines.append(
                f"  Versión publicada: v{version['version']} ({version['rating']})"
                f" [thesis_version:{version['thesis_version_id']}]"
            )
        decision = change["decision"]
        if decision and decision["decision"]:
            label = "mantener la tesis" if decision["decision"] == "mantener_tesis" else "cerrar el aviso"
            lines.append(
                f"  Decisión guardada: {label}"
                + (f" el {decision['decided_at']}" if decision["decided_at"] else "")
                + f" (huella del aviso {decision['alert_fingerprint']})."
            )
        else:
            lines.append("  Sin decisión guardada: el aviso sigue abierto o no hay aviso enlazado.")
    return ChatResponse(
        answer="\n".join(lines),
        sources=sources,
        model="deterministic",
        prompt_version="brain-thesis-changes-v1",
        confidence=0,
        llm_trace={"path": "thesis_changes", "provider_calls": 0, "generated": False},
    )
