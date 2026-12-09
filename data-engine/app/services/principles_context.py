"""Resumen compacto y aislado por tenant de principios y lecciones aprobadas.

Solo lectura y solo elementos ``status == "approved"``: los propuestos,
rechazados, fusionados o sustituidos nunca entran como reglas activas del
usuario. Todo elemento sale etiquetado como ``OFICIAL`` (aprobado y guardado
por el usuario en GerarAI, nunca inferido).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models.entities import Company, DecisionLesson, InvestmentPrinciple

DEFAULT_BUDGET_CHARS = 600
PROVENANCE_TAG = "OFICIAL"
_MAX_FETCH = 24


def _clip(text: str | None, limit: int) -> str:
    clean = " ".join((text or "").split())
    if limit <= 0:
        return ""
    if len(clean) <= limit:
        return clean
    if limit == 1:
        return "…"
    return clean[: limit - 1].rstrip() + "…"


def _valid_tenant_id(db: Session, tenant_id: int | None) -> int | None:
    session_tid = db.info.get("tenant_id")
    resolved = tenant_id if tenant_id is not None else session_tid
    if type(resolved) is not int or resolved <= 0:
        return None
    if session_tid is not None and session_tid != resolved:
        return None
    return resolved


def approved_principles(
    db: Session,
    *,
    tenant_id: int | None = None,
    company_id: int | None = None,
    limit: int = 10,
) -> list[InvestmentPrinciple]:
    """Principios aprobados y vigentes del tenant (globales + de ``company_id``)."""
    tid = _valid_tenant_id(db, tenant_id)
    if tid is None:
        return []
    rows = list(
        db.scalars(
            select(InvestmentPrinciple)
            .where(
                InvestmentPrinciple.tenant_id == tid,
                InvestmentPrinciple.status == "approved",
                InvestmentPrinciple.superseded_by_id.is_(None),
            )
            .order_by(
                desc(InvestmentPrinciple.approved_at),
                desc(InvestmentPrinciple.id),
            )
            .limit(_MAX_FETCH)
        ).all()
    )
    if company_id is not None:
        filtered = [
            p
            for p in rows
            if not p.applies_to_company_ids or company_id in p.applies_to_company_ids
        ]
        filtered.sort(
            key=lambda p: (0 if p.applies_to_company_ids and company_id in p.applies_to_company_ids else 1)
        )
        return filtered[:limit]
    return rows[:limit]


def approved_lessons(
    db: Session,
    *,
    tenant_id: int | None = None,
    company_id: int | None = None,
    limit: int = 10,
) -> list[tuple[DecisionLesson, str | None]]:
    """Lecciones aprobadas del tenant, con el ticker asociado si existe."""
    tid = _valid_tenant_id(db, tenant_id)
    if tid is None:
        return []
    rows = list(
        db.execute(
            select(DecisionLesson, Company.ticker)
            .outerjoin(Company, Company.id == DecisionLesson.company_id)
            .where(
                DecisionLesson.tenant_id == tid,
                DecisionLesson.status == "approved",
            )
            .order_by(
                desc(DecisionLesson.created_at),
                desc(DecisionLesson.id),
            )
            .limit(_MAX_FETCH)
        ).all()
    )
    if company_id is not None:
        rows.sort(
            key=lambda pair: (
                0
                if pair[0].company_id == company_id
                else (1 if pair[0].company_id is None else 2)
            )
        )
    return [(lesson, ticker) for lesson, ticker in rows[:limit]]


def _pack_lines(lines: list[str], budget: int) -> tuple[list[str], bool]:
    """Recorta una lista de lineas para respetar ``budget`` caracteres exactos."""
    if budget <= 0 or not lines:
        return [], bool(lines)
    kept: list[str] = []
    used = 0
    truncated = False
    for line in lines:
        extra = len(line) + (1 if kept else 0)
        if used + extra <= budget:
            kept.append(line)
            used += extra
            continue
        remaining = budget - used - (1 if kept else 0)
        if not kept and remaining >= 20:
            kept.append(_clip(line, remaining))
        truncated = True
        break
    return kept, truncated


def format_principles_and_lessons(
    db: Session,
    *,
    tenant_id: int | None = None,
    company_id: int | None = None,
    max_chars: int = DEFAULT_BUDGET_CHARS,
) -> dict[str, Any]:
    """Devuelve resumen compacto (<= ``max_chars``) y datos estructurados ``OFICIAL``."""
    tid = _valid_tenant_id(db, tenant_id)
    if tid is None:
        return {
            "provenance": PROVENANCE_TAG,
            "principles": [],
            "lessons": [],
            "principles_lines": [],
            "lessons_lines": [],
            "summary": "",
            "truncated": False,
            "budget_chars": max_chars,
        }

    principles = approved_principles(db, tenant_id=tid, company_id=company_id)
    lessons = approved_lessons(db, tenant_id=tid, company_id=company_id)

    p_items: list[dict[str, Any]] = []
    p_raw_lines: list[str] = []
    for p in principles:
        scope = "empresa" if (company_id is not None and p.applies_to_company_ids) else "global"
        p_items.append(
            {
                "id": p.id,
                "category": p.category,
                "principle": p.principle,
                "conditions": list(p.application_conditions or []),
                "exceptions": list(p.exceptions or []),
                "author": p.author,
                "scope": scope,
                "provenance": PROVENANCE_TAG,
            }
        )
        p_raw_lines.append(
            f"- [{PROVENANCE_TAG}] {p.category}: {_clip(p.principle, 110)}."
        )

    l_items: list[dict[str, Any]] = []
    l_raw_lines: list[str] = []
    for lesson, ticker in lessons:
        label = ticker or "General"
        l_items.append(
            {
                "id": lesson.id,
                "ticker": ticker,
                "taxonomy": lesson.taxonomy,
                "lesson": lesson.lesson,
                "future_application": lesson.future_application,
                "provenance": PROVENANCE_TAG,
            }
        )
        rule = _clip(lesson.future_application, 60)
        rule_suffix = f" Regla: {rule}" if rule else ""
        l_raw_lines.append(
            f"- [{PROVENANCE_TAG}] {label} ({lesson.taxonomy}): {_clip(lesson.lesson, 90)}.{rule_suffix}"
        )

    p_budget = max_chars // 2 if l_raw_lines else max_chars
    l_budget = max_chars - p_budget if p_raw_lines else max_chars
    p_lines, p_trunc = _pack_lines(p_raw_lines, p_budget)
    used_p = sum(len(x) for x in p_lines) + max(len(p_lines) - 1, 0)
    # Si principios uso menos de su mitad, cede el resto a lecciones.
    l_lines, l_trunc = _pack_lines(
        l_raw_lines, max(l_budget, max_chars - used_p - (1 if p_lines else 0))
    )
    all_lines = [*p_lines, *l_lines]
    packed_all, all_trunc = _pack_lines(all_lines, max_chars)
    summary = "\n".join(packed_all)
    return {
        "provenance": PROVENANCE_TAG,
        "principles": p_items,
        "lessons": l_items,
        "principles_lines": p_lines,
        "lessons_lines": l_lines,
        "summary": summary,
        "truncated": p_trunc or l_trunc or all_trunc,
        "budget_chars": max_chars,
    }
