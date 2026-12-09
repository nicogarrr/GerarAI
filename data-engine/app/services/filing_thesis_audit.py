"""Auditoría de solo lectura entre deltas de filings/promesas y la tesis activa.

Compara el último documento oficial (y su diff en ``filing_changes``) más las
``ManagementPromise`` de la empresa contra:
- la ``ThesisVersion`` activa (``claims`` e ``invalidation_rules``), y
- los ``InvestmentPrinciple`` aprobados del usuario.

Reglas de veracidad:
- Solo lectura: nunca modifica ni persiste registros en BD.
- Aislamiento estricto de tenant (``*tenant_filters`` en todas las consultas).
- Toda cita textual incluida en el veredicto pasa verificación literal
  (verbatim) contra los chunks del filing o las promesas guardadas.
- Separación estricta de procedencia: ``OFICIAL`` / ``INFERIDO`` / ``SIN_DATOS``.
- Línea base 100 % determinista; capa opcional de 1 llamada LLM €0 con
  degradación segura al baseline determinista si el modelo falla o inventa.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.llm import LLMRequest, Message, ResponseFormat, parse_json_response
from app.llm.adapters import DisabledProvider
from app.llm.base import LLMProvider
from app.models import (
    Claim,
    Company,
    Document,
    DocumentChunk,
    FinancialFact,
    InvestmentPrinciple,
    ManagementPromise,
    ThesisVersion,
)
from app.services.chat_synthesis_service import _ungrounded_figures
from app.services.filing_changes import comparable, compare_sections, normalized, reported_period
from app.services.thesis_invalidation_rules import (
    METRIC_PREFIX,
    PER_SHARE_METRICS,
    SHARE_COUNT_METRICS,
    describe_rule,
    normalize_rules,
)
from app.services.ttm_fundamentals import FLOW_METRICS

logger = logging.getLogger(__name__)

_STOPWORDS = frozenset(
    {
        "para",
        "como",
        "pero",
        "sobre",
        "entre",
        "desde",
        "hasta",
        "esta",
        "este",
        "estos",
        "estas",
        "cada",
        "todo",
        "toda",
        "todos",
        "todas",
        "with",
        "from",
        "that",
        "this",
        "into",
        "their",
        "have",
        "will",
        "more",
        "less",
        "than",
        "when",
        "where",
        "which",
        "empresa",
        "company",
        "tesis",
        "thesis",
    }
)
_NEGATIVE_DELTA_RE = re.compile(
    r"(?i)\b(?:risk|adverse\w*|declin\w*|decreas\w*|impairment|litigation|investigati\w*|"
    r"headwind\w*|uncertain\w*|default|covenant|diluti\w*|slowdown|lower\s+guidance|"
    r"revis\w*\s+down|cut\w*|shortfall|loss(?:es)?|deterior\w*|riesgo|ca[ií]da|descenso|"
    r"deterioro|incertidumbre|recorte|rebaja|litigio|diluci[oó]n|incumpl\w*)\b"
)
_PRINCIPLE_DOMAINS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("debt", ("deuda", "debt", "apalanc", "leverage", "covenant", "net_debt", "interest")),
    ("dilution", ("diluc", "dilution", "shares", "acciones", "sbc", "emisi", "buyback")),
    ("margins", ("margen", "margin", "roic", "ebitda", "fcf", "rentabilidad", "pricing")),
    ("governance", ("related", "vinculad", "directiv", "management", "governance", "insider", "promesa")),
    ("guidance", ("guidance", "perspectiv", "previsi", "outlook", "forecast", "objetivo")),
    ("risk", ("riesgo", "risk", "litig", "regulat", "concentr", "cliente", "customer")),
)


def _tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ0-9_]{4,}", (text or "").lower())
        if tok not in _STOPWORDS
    }


def verify_verbatim_quote(quote: str | None, corpus_texts: Sequence[str]) -> str | None:
    """Devuelve la cita si aparece literalmente (espacios normalizados) en ``corpus_texts``."""
    cleaned = normalized(quote or "")
    if len(cleaned) < 12:
        return None
    for text in corpus_texts:
        if cleaned in normalized(text or ""):
            return cleaned
    return None


def _active_thesis(db: Session, company_id: int) -> ThesisVersion | None:
    published = db.scalar(
        select(ThesisVersion)
        .where(
            *tenant_filters(db, ThesisVersion),
            ThesisVersion.company_id == company_id,
            ThesisVersion.status == "published",
        )
        .order_by(desc(ThesisVersion.version), desc(ThesisVersion.id))
        .limit(1)
    )
    if published is not None:
        return published
    return db.scalar(
        select(ThesisVersion)
        .where(
            *tenant_filters(db, ThesisVersion),
            ThesisVersion.company_id == company_id,
        )
        .order_by(desc(ThesisVersion.version), desc(ThesisVersion.id))
        .limit(1)
    )


def _latest_and_prior_documents(
    db: Session, company_id: int, document: Document | None
) -> tuple[Document | None, Document | None]:
    if document is not None:
        latest = document
    else:
        latest = db.scalar(
            select(Document)
            .where(*tenant_filters(db, Document), Document.company_id == company_id)
            .order_by(desc(Document.published_at), desc(Document.created_at), desc(Document.id))
            .limit(1)
        )
    if latest is None:
        return None, None
    meta = latest.metadata_ or {}
    form = meta.get("form")
    period = reported_period(meta)
    prior: Document | None = None
    candidates = db.scalars(
        select(Document)
        .where(
            *tenant_filters(db, Document),
            Document.company_id == company_id,
            Document.id != latest.id,
        )
        .order_by(desc(Document.published_at), desc(Document.created_at), desc(Document.id))
        .limit(25)
    ).all()
    for cand in candidates:
        cand_meta = cand.metadata_ or {}
        if period and form and comparable(meta, cand_meta):
            prior = cand
            break
    if prior is None and form:
        prior = next(
            (c for c in candidates if (c.metadata_ or {}).get("form") == form),
            None,
        )
    return latest, prior


def _doc_chunks(db: Session, doc: Document | None, *, limit: int = 300) -> list[dict]:
    if doc is None:
        return []
    rows = db.scalars(
        select(DocumentChunk)
        .where(*tenant_filters(db, DocumentChunk), DocumentChunk.document_id == doc.id)
        .order_by(DocumentChunk.chunk_index)
        .limit(limit)
    ).all()
    return [{"id": r.id, "chunk_index": r.chunk_index, "text": r.text} for r in rows]


def _evaluate_invalidation_rules(
    db: Session, company: Company, thesis: ThesisVersion | None
) -> list[dict[str, Any]]:
    if thesis is None:
        return []
    try:
        rules = normalize_rules(thesis.invalidation_rules or [])
    except ValueError:
        return []
    out: list[dict[str, Any]] = []
    for rule in rules:
        metric = str(rule.get("metric") or "")
        if not metric.startswith(METRIC_PREFIX):
            continue
        metric_name = metric[len(METRIC_PREFIX) :].strip()
        stmt = select(FinancialFact).where(
            *tenant_filters(db, FinancialFact),
            FinancialFact.company_id == company.id,
            FinancialFact.metric == metric_name,
        )
        if metric_name in FLOW_METRICS:
            stmt = stmt.where(
                or_(
                    FinancialFact.fiscal_quarter.is_(None),
                    FinancialFact.fiscal_quarter == "FY",
                )
            )
        latest_fact = db.scalar(
            stmt.order_by(desc(FinancialFact.fiscal_year), desc(FinancialFact.id)).limit(1)
        )
        rule_label = describe_rule(rule)
        if latest_fact is None or latest_fact.value is None:
            out.append(
                {
                    "metric": metric_name,
                    "rule": rule_label,
                    "status": "SIN_DATOS",
                    "observed": None,
                    "threshold": float(rule["threshold"]),
                    "operator": str(rule["operator"]),
                    "citation": None,
                }
            )
            continue
        observed = Decimal(latest_fact.value)
        if metric_name in PER_SHARE_METRICS or metric_name in SHARE_COUNT_METRICS:
            observed = Decimal(latest_fact.value)
        threshold = Decimal(str(rule["threshold"]))
        op = str(rule["operator"])
        crossed = {
            ">": observed > threshold,
            "<": observed < threshold,
            ">=": observed >= threshold,
            "<=": observed <= threshold,
            "==": observed == threshold,
            "!=": observed != threshold,
        }[op]
        out.append(
            {
                "metric": metric_name,
                "rule": rule_label,
                "status": "crossed" if crossed else "not_crossed",
                "observed": float(observed),
                "threshold": float(threshold),
                "operator": op,
                "period": latest_fact.period,
                "citation": f"financial_fact:{latest_fact.id}",
            }
        )
    return out


def _domain_tags(text: str) -> set[str]:
    low = (text or "").lower()
    return {
        domain
        for domain, keywords in _PRINCIPLE_DOMAINS
        if any(kw in low for kw in keywords)
    }


def _extract_diff_entries(diff_payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(diff_payload, dict):
        return []
    entries: list[dict[str, Any]] = []
    for sec in diff_payload.get("sections") or []:
        if not isinstance(sec, dict) or sec.get("status") != "changed":
            continue
        sec_key = str(sec.get("section") or "")
        for change in sec.get("changes") or []:
            if not isinstance(change, dict):
                continue
            after_quotes = [
                str(u.get("text") or "")
                for u in (change.get("after") or [])
                if isinstance(u, dict) and u.get("text")
            ]
            before_quotes = [
                str(u.get("text") or "")
                for u in (change.get("before") or [])
                if isinstance(u, dict) and u.get("text")
            ]
            entries.append(
                {
                    "section": sec_key,
                    "kind": str(change.get("kind") or "modified"),
                    "before": before_quotes,
                    "after": after_quotes,
                }
            )
    return entries


class FilingThesisAuditService:
    """Auditoría determinista de deltas de filings vs tesis y principios del usuario."""

    def audit(
        self,
        db: Session,
        company: Company,
        *,
        document: Document | None = None,
    ) -> dict[str, Any]:
        tenant_id = db.info.get("tenant_id")
        if tenant_id is None:
            raise ValueError("Tenant context is required for filing thesis audit")
        if document is not None:
            if document.tenant_id != tenant_id or document.company_id != company.id:
                raise ValueError("Document does not belong to active tenant or company")

        thesis = _active_thesis(db, company.id)
        claims = list(
            db.scalars(
                select(Claim)
                .where(*tenant_filters(db, Claim), Claim.company_id == company.id)
                .order_by(desc(Claim.materiality_score), desc(Claim.id))
                .limit(50)
            ).all()
        )
        latest_doc, prior_doc = _latest_and_prior_documents(db, company.id, document)
        latest_chunks = _doc_chunks(db, latest_doc)
        prior_chunks = _doc_chunks(db, prior_doc)

        stored_fi = (latest_doc.metadata_ or {}).get("filing_intelligence") if latest_doc else None
        diff_payload = stored_fi.get("diff") if isinstance(stored_fi, dict) else None
        if diff_payload is None and latest_chunks and prior_chunks:
            diff_payload = compare_sections(latest_chunks, prior_chunks)
        diff_entries = _extract_diff_entries(diff_payload)

        promises = list(
            db.scalars(
                select(ManagementPromise)
                .where(
                    *tenant_filters(db, ManagementPromise),
                    ManagementPromise.company_id == company.id,
                )
                .order_by(desc(ManagementPromise.promise_date), desc(ManagementPromise.id))
                .limit(20)
            ).all()
        )
        principles = list(
            db.scalars(
                select(InvestmentPrinciple)
                .where(
                    *tenant_filters(db, InvestmentPrinciple),
                    InvestmentPrinciple.status == "approved",
                )
                .order_by(desc(InvestmentPrinciple.confidence), desc(InvestmentPrinciple.id))
                .limit(50)
            ).all()
        )
        matching_principles = [
            p
            for p in principles
            if not p.applies_to_company_ids or company.id in (p.applies_to_company_ids or [])
        ]

        corpus_texts: list[str] = [
            *(c["text"] for c in latest_chunks),
            *(c["text"] for c in prior_chunks),
            *(p.promise for p in promises if p.promise),
            *(p.management_explanation for p in promises if p.management_explanation),
        ]

        confirmed_claims: list[dict[str, Any]] = []
        contradicted_or_weakened: list[dict[str, Any]] = []

        # 1. Reglas estructuradas de invalidación contra FinancialFact oficial.
        rule_checks = _evaluate_invalidation_rules(db, company, thesis)
        for check in rule_checks:
            if check["status"] == "crossed":
                contradicted_or_weakened.append(
                    {
                        "kind": "invalidation_rule",
                        "statement": check["rule"],
                        "reason": (
                            f"Métrica {check['metric']} observada en {check['observed']} "
                            f"({check.get('period') or 'N/D'}), cruza umbral {check['operator']} {check['threshold']}."
                        ),
                        "severity": "high",
                        "verbatim_quote": None,
                        "citation": check["citation"],
                        "provenance": "OFICIAL",
                    }
                )
            elif check["status"] == "not_crossed":
                confirmed_claims.append(
                    {
                        "kind": "invalidation_rule",
                        "statement": check["rule"],
                        "reason": (
                            f"Métrica {check['metric']} observada en {check['observed']} "
                            f"({check.get('period') or 'N/D'}), dentro del rango de la tesis."
                        ),
                        "verbatim_quote": None,
                        "citation": check["citation"],
                        "provenance": "OFICIAL",
                    }
                )

        # 2. Reconciliación con ManagementPromise.
        promise_deltas: list[dict[str, Any]] = []
        for row in promises:
            verified_quote = verify_verbatim_quote(row.promise, corpus_texts)
            entry = {
                "promise_id": row.id,
                "promise": row.promise,
                "promise_date": row.promise_date.isoformat() if row.promise_date else None,
                "expected_period": row.expected_period,
                "status": row.status,
                "target_value": float(row.target_value) if row.target_value is not None else None,
                "actual_value": float(row.actual_value) if row.actual_value is not None else None,
                "unit": row.unit,
                "verbatim_quote": verified_quote,
                "citation": f"management_promise:{row.id}",
                "provenance": "OFICIAL",
            }
            promise_deltas.append(entry)
            if row.status == "met":
                confirmed_claims.append(
                    {
                        "kind": "management_promise",
                        "statement": row.promise,
                        "reason": f"Promesa cumplida ({row.expected_period}).",
                        "verbatim_quote": verified_quote,
                        "citation": f"management_promise:{row.id}",
                        "provenance": "OFICIAL",
                    }
                )
            elif row.status in {"missed", "partial"}:
                contradicted_or_weakened.append(
                    {
                        "kind": "management_promise",
                        "statement": row.promise,
                        "reason": (
                            "Promesa no cumplida"
                            if row.status == "missed"
                            else "Promesa parcialmente cumplida"
                        )
                        + f" ({row.expected_period}).",
                        "severity": "high" if row.status == "missed" else "medium",
                        "verbatim_quote": verified_quote,
                        "citation": f"management_promise:{row.id}",
                        "provenance": "OFICIAL",
                    }
                )

        # 3. Deltas textuales de guidance en el filing.
        guidance_changes: list[dict[str, Any]] = []
        for entry in diff_entries:
            if entry["section"] != "guidance":
                continue
            after_verified = [
                q for raw in entry["after"] if (q := verify_verbatim_quote(raw, corpus_texts))
            ]
            before_verified = [
                q for raw in entry["before"] if (q := verify_verbatim_quote(raw, corpus_texts))
            ]
            if after_verified or before_verified:
                guidance_changes.append(
                    {
                        "kind": entry["kind"],
                        "before": before_verified,
                        "after": after_verified,
                        "citation": f"document:{latest_doc.id}" if latest_doc else None,
                        "provenance": "OFICIAL",
                    }
                )

        # 4. Claims de la tesis contrastadas contra deltas del filing y chunks.
        delta_quotes = [
            (entry["section"], q)
            for entry in diff_entries
            for raw in entry["after"]
            if (q := verify_verbatim_quote(raw, corpus_texts))
        ]
        chunk_texts_verified = [
            q for c in latest_chunks if (q := verify_verbatim_quote(c["text"][:350], corpus_texts))
        ]
        for claim in claims:
            c_tokens = _tokens(claim.statement)
            matched_delta = next(
                (
                    (sec, quote)
                    for sec, quote in delta_quotes
                    if len(c_tokens & _tokens(quote)) >= 2
                ),
                None,
            )
            matched_chunk = next(
                (
                    quote
                    for quote in chunk_texts_verified
                    if len(c_tokens & _tokens(quote)) >= 2
                ),
                None,
            )
            if claim.status in {"contradicted", "stale"}:
                quote = matched_delta[1] if matched_delta else matched_chunk
                contradicted_or_weakened.append(
                    {
                        "kind": "claim",
                        "claim_id": claim.id,
                        "statement": claim.statement,
                        "reason": (
                            "Claim contradicha en los registros"
                            if claim.status == "contradicted"
                            else "Claim desactualizada respecto al último periodo"
                        ),
                        "severity": "high" if claim.status == "contradicted" else "medium",
                        "verbatim_quote": quote,
                        "citation": f"claim:{claim.id}",
                        "provenance": "OFICIAL" if quote else "INFERIDO",
                    }
                )
            elif matched_delta is not None and _NEGATIVE_DELTA_RE.search(matched_delta[1]):
                contradicted_or_weakened.append(
                    {
                        "kind": "claim",
                        "claim_id": claim.id,
                        "statement": claim.statement,
                        "reason": f"Nuevo texto en sección '{matched_delta[0]}' sugiere riesgo o debilitamiento.",
                        "severity": "medium",
                        "verbatim_quote": matched_delta[1],
                        "citation": f"document:{latest_doc.id}" if latest_doc else f"claim:{claim.id}",
                        "provenance": "INFERIDO",
                    }
                )
            elif claim.status == "verified" or matched_chunk is not None:
                quote = matched_delta[1] if matched_delta else matched_chunk
                confirmed_claims.append(
                    {
                        "kind": "claim",
                        "claim_id": claim.id,
                        "statement": claim.statement,
                        "reason": "Afirmación respaldada por evidencia verificada o coincidente con el filing.",
                        "verbatim_quote": quote,
                        "citation": f"claim:{claim.id}",
                        "provenance": "OFICIAL" if claim.status == "verified" and quote else "INFERIDO",
                    }
                )

        # 5. Tensiones con principios aprobados del usuario.
        principle_tensions: list[dict[str, Any]] = []
        related_party_quotes = [
            q
            for sec, q in delta_quotes
            if sec == "related_parties"
        ]
        for principle in matching_principles:
            p_tags = _domain_tags(f"{principle.category} {principle.principle} {principle.exact_fragment}")
            p_tokens = _tokens(f"{principle.principle} {principle.exact_fragment}")
            matched_issue = None
            for issue in contradicted_or_weakened:
                issue_text = f"{issue.get('statement', '')} {issue.get('reason', '')} {issue.get('verbatim_quote') or ''}"
                if (p_tags & _domain_tags(issue_text)) or len(p_tokens & _tokens(issue_text)) >= 2:
                    matched_issue = issue
                    break
            if matched_issue is not None:
                principle_tensions.append(
                    {
                        "principle_id": principle.id,
                        "category": principle.category,
                        "principle": principle.principle,
                        "exact_fragment": principle.exact_fragment,
                        "tension_reason": f"Choca con señal del último filing/tesis: {matched_issue['reason']}",
                        "evidence_quote": matched_issue.get("verbatim_quote"),
                        "citation": f"investment_principle:{principle.id}",
                        "provenance": "INFERIDO",
                    }
                )
                continue
            if "governance" in p_tags and related_party_quotes:
                principle_tensions.append(
                    {
                        "principle_id": principle.id,
                        "category": principle.category,
                        "principle": principle.principle,
                        "exact_fragment": principle.exact_fragment,
                        "tension_reason": "Cambio detectado en partes relacionadas del último filing.",
                        "evidence_quote": related_party_quotes[0],
                        "citation": f"investment_principle:{principle.id}",
                        "provenance": "INFERIDO",
                    }
                )

        guidance_provenance = (
            "OFICIAL"
            if (guidance_changes or promise_deltas)
            else "SIN_DATOS"
        )
        guidance_delta = {
            "status": "changed" if guidance_changes else ("ok" if promise_deltas else "SIN_DATOS"),
            "provenance": guidance_provenance,
            "filing_section_changes": guidance_changes,
            "promises": promise_deltas,
        }

        all_items = [*confirmed_claims, *contradicted_or_weakened, *principle_tensions]
        prov_counts = {
            "OFICIAL": sum(1 for item in all_items if item.get("provenance") == "OFICIAL")
            + (1 if guidance_provenance == "OFICIAL" else 0),
            "INFERIDO": sum(1 for item in all_items if item.get("provenance") == "INFERIDO"),
            "SIN_DATOS": 1 if guidance_provenance == "SIN_DATOS" else 0,
        }
        has_any = bool(latest_doc or thesis or promises or claims)
        overall_status = (
            "SIN_DATOS"
            if not has_any
            else "ok"
            if (latest_doc is not None and thesis is not None)
            else "partial"
        )
        as_of_dt = (
            (latest_doc.published_at or latest_doc.created_at)
            if latest_doc is not None
            else (thesis.created_at if thesis is not None else None)
        )
        return {
            "ticker": company.ticker,
            "thesis_version_id": thesis.id if thesis else None,
            "thesis_version": thesis.version if thesis else None,
            "document_id": latest_doc.id if latest_doc else None,
            "previous_document_id": prior_doc.id if prior_doc else None,
            "as_of": as_of_dt.isoformat() if as_of_dt else None,
            "status": overall_status,
            "confirmed_claims": confirmed_claims,
            "contradicted_or_weakened_claims": contradicted_or_weakened,
            "guidance_delta": guidance_delta,
            "principle_tensions": principle_tensions,
            "provenance_summary": prov_counts,
            "llm_enhanced": False,
        }

    async def audit_with_llm(
        self,
        db: Session,
        company: Company,
        *,
        document: Document | None = None,
        provider: LLMProvider | None = None,
    ) -> dict[str, Any]:
        """Línea base determinista + mejora opcional de 1 llamada LLM €0 con cita verbatim."""
        baseline = self.audit(db, company, document=document)
        if provider is None or isinstance(provider, DisabledProvider):
            return baseline
        if baseline["status"] == "SIN_DATOS":
            return baseline

        latest_doc, prior_doc = _latest_and_prior_documents(db, company.id, document)
        corpus_texts = [
            *(c["text"] for c in _doc_chunks(db, latest_doc, limit=80)),
            *(c["text"] for c in _doc_chunks(db, prior_doc, limit=80)),
        ]
        if not corpus_texts:
            return baseline

        prompt_context = {
            "ticker": company.ticker,
            "confirmed_claims": baseline["confirmed_claims"][:8],
            "contradicted_or_weakened_claims": baseline["contradicted_or_weakened_claims"][:8],
            "guidance_delta": {
                "filing_section_changes": baseline["guidance_delta"]["filing_section_changes"][:5],
                "promises": baseline["guidance_delta"]["promises"][:5],
            },
            "principle_tensions": baseline["principle_tensions"][:6],
            "excerpts": [c[:400] for c in corpus_texts[:12]],
        }
        try:
            response = await provider.complete(
                LLMRequest(
                    task="chat",
                    temperature=0.0,
                    max_tokens=700,
                    response_format=ResponseFormat.json_object(),
                    messages=[
                        Message(
                            "system",
                            "Eres un auditor financiero en español. Devuelve SOLO JSON con "
                            "`summary` (string breve en español sin inventar cifras) y "
                            "`verified_notes` (lista de {statement, verbatim_quote, status}). "
                            "Cada `verbatim_quote` debe ser copia literal exacta de `excerpts`.",
                        ),
                        Message("user", str(prompt_context)),
                    ],
                )
            )
            parsed = parse_json_response(response.text)
            if not isinstance(parsed, dict):
                return baseline
            summary = str(parsed.get("summary") or "").strip()
            context_strings = [str(prompt_context)]
            if not summary or _ungrounded_figures(summary, context_strings):
                return baseline
            verified_notes: list[dict[str, Any]] = []
            for note in parsed.get("verified_notes") or []:
                if not isinstance(note, dict):
                    continue
                quote = verify_verbatim_quote(note.get("verbatim_quote"), corpus_texts)
                if quote is None:
                    continue
                verified_notes.append(
                    {
                        "statement": str(note.get("statement") or ""),
                        "verbatim_quote": quote,
                        "status": str(note.get("status") or "note"),
                        "provenance": "INFERIDO",
                    }
                )
            return {
                **baseline,
                "executive_audit_summary": summary,
                "llm_verified_notes": verified_notes,
                "llm_enhanced": True,
                "generated_at": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:  # noqa: BLE001 - fail closed al baseline determinista
            logger.debug("filing_thesis_audit llm fallback: %s", type(exc).__name__)
            return baseline
