"""Puerta de completitud del informe de tesis (memo/PDF profesional).

Tras flag encendido por defecto (``THESIS_COMPLETENESS_GATE_ENABLED``, 2026-12-15): con el
flag apagado ningún consumidor cambia. Encendido, el memo descargable y el
PDF comprueban los bloques núcleo de un informe profesional sobre lo
persistido en ESTA versión (nada se recalcula ni se inventa):

1. veredicto y valoración por escenarios,
2. finanzas (resultados, histórico, caja y balance),
3. fuentes por afirmación y bibliografía,
4. hitos y cuellos de botella,
5. riesgos e invalidación,
6. posición declarada (solo en la descarga del propio usuario; en
   conocimiento/audio no se lee ninguna cartera y el bloque no aplica).

Si falta algún bloque aplicable, el documento NO se presenta como informe
profesional: lleva el rótulo «borrador incompleto» con la lista de
faltantes y dónde se buscó cada uno (mismo patrón de honestidad que el
borrador sin publicar y la tesis archivada: se declara, no se rellena).
La puerta no bloquea la descarga ni la publicación: bloquea presentarlo
como completo. La aprobación sigue siendo decisión humana.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import Claim, ClaimEvidence, Company, FinancialFact, Position, ThesisSection, ThesisVersion


def completeness_gate_enabled() -> bool:
    """Flag de la puerta; apagado = comportamiento actual idéntico."""
    return bool(getattr(get_settings(), "thesis_completeness_gate_enabled", False))


@dataclass(frozen=True)
class CompletenessBlock:
    """Un bloque núcleo: presente, ausente o no aplicable a esta descarga."""

    key: str
    label_es: str
    label_en: str
    present: bool
    applicable: bool
    # Qué se encontró (o qué subparte falta), en ambos idiomas.
    detail_es: str
    detail_en: str
    # Dónde se buscó: la lista de faltantes sin esto no es auditable.
    searched_es: str
    searched_en: str


@dataclass(frozen=True)
class CompletenessReport:
    blocks: tuple[CompletenessBlock, ...]
    # Resultado del barrido automático de descubrimiento si se ejecutó
    # (thesis_discovery_sweep.DiscoverySweep); None = no se pidió. Sin tipo
    # para no crear ciclo: el barrido importa CompletenessBlock de aquí.
    discovery: object | None = None

    @property
    def missing(self) -> tuple[CompletenessBlock, ...]:
        return tuple(b for b in self.blocks if b.applicable and not b.present)

    @property
    def complete(self) -> bool:
        return not self.missing

    def to_metadata(self) -> dict:
        """Resumen para la portada del PDF (claves estables, sin prosa)."""
        metadata = {
            "complete": self.complete,
            "missing": [b.key for b in self.missing],
            "blocks": {
                b.key: ("present" if b.present else "missing") if b.applicable else "not_applicable"
                for b in self.blocks
            },
        }
        if self.discovery is not None:
            metadata["discovery_sweep"] = self.discovery.to_metadata()  # type: ignore[attr-defined]
        return metadata


def _norm(text: object) -> str:
    """Minúsculas sin acentos, para casar títulos es/en sin inventar sinónimos."""
    raw = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in raw if not unicodedata.combining(ch)).lower()


def _headings(thesis: ThesisVersion, sections: list[ThesisSection]) -> list[str]:
    """Títulos con cuerpo persistido: análisis completo, secciones y narrativa."""
    titles: list[str] = []
    current: str | None = None
    has_body = False
    for line in (thesis.thesis_markdown or "").splitlines():
        match = re.match(r"^#{2,3}\s+(.*\S)\s*$", line)
        if match:
            if current and has_body:
                titles.append(current)
            current, has_body = match.group(1), False
        elif current and line.strip() and not line.strip().startswith(("|---", "---")):
            has_body = True
    if current and has_body:
        titles.append(current)
    for section in sections:
        if (section.body or "").strip():
            titles.append(f"{section.section_key} {section.title}")
    for item in thesis.narrative_sections or []:
        if isinstance(item, dict) and str(item.get("titulo") or "").strip() and any(
            str(p).strip() for p in (item.get("parrafos") or [])
        ):
            titles.append(str(item["titulo"]))
    return [_norm(t) for t in titles]


def _any_heading(headings: list[str], *needles: str) -> bool:
    return any(any(needle in title for needle in needles) for title in headings)


def _verdict_block(thesis: ThesisVersion) -> CompletenessBlock:
    missing_es: list[str] = []
    missing_en: list[str] = []
    rating = (thesis.rating or "").strip()
    if not rating or rating == "insufficient_data":
        missing_es.append("rating con veredicto")
        missing_en.append("a verdict rating")
    if not (thesis.hypothesis or "").strip() and not (thesis.executive_summary or "").strip():
        missing_es.append("hipótesis o resumen ejecutivo")
        missing_en.append("hypothesis or executive summary")
    for field, es, en in (
        ("bear_value", "valor bajista", "bear value"),
        ("base_value", "valor base", "base value"),
        ("bull_value", "valor alcista", "bull value"),
        ("expected_value", "valor esperado", "expected value"),
        ("current_price", "precio del modelo", "model price"),
        ("margin_of_safety", "margen de seguridad", "margin of safety"),
    ):
        if getattr(thesis, field) is None:
            missing_es.append(es)
            missing_en.append(en)
    probs = thesis.scenario_probabilities or {}
    values = [probs.get(k) for k in ("bear", "base", "bull")]
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values) or not (
        0.98 <= sum(float(v) for v in values if isinstance(v, (int, float))) <= 1.02
    ):
        missing_es.append("probabilidades bajista/base/alcista que sumen 100 %")
        missing_en.append("bear/base/bull probabilities summing to 100%")
    return CompletenessBlock(
        key="verdict_scenarios",
        label_es="Veredicto y valoración por escenarios",
        label_en="Verdict and scenario valuation",
        present=not missing_es,
        applicable=True,
        detail_es=("completo" if not missing_es else "falta: " + ", ".join(missing_es)),
        detail_en=("complete" if not missing_en else "missing: " + ", ".join(missing_en)),
        searched_es="rating, hipótesis/resumen, valores y probabilidades de la versión persistida",
        searched_en="the stored version's rating, hypothesis/summary, values and probabilities",
    )


_FINANCE_GROUPS = (
    ("resultados", "latest results", ("ultimos resultados", "latest results", "resultados trimestrales")),
    ("histórico financiero", "financial history", ("historico financiero", "financial history", "serie historica")),
    ("flujo de caja", "cash flow", ("flujo de caja", "cash flow", "free cash")),
    ("balance", "balance sheet", ("balance",)),
)


def _finance_block(headings: list[str]) -> CompletenessBlock:
    found = [g for g in _FINANCE_GROUPS if _any_heading(headings, *g[2])]
    absent = [g for g in _FINANCE_GROUPS if g not in found]
    # Profesional exige serie y solidez, no un solo apartado: 3 de 4 grupos.
    present = len(found) >= 3
    return CompletenessBlock(
        key="finances",
        label_es="Finanzas (resultados, histórico, caja y balance)",
        label_en="Finances (results, history, cash flow and balance sheet)",
        present=present,
        applicable=True,
        detail_es=(
            f"{len(found)}/4 grupos con apartado persistido"
            + ("" if present else "; faltan: " + ", ".join(g[0] for g in absent))
        ),
        detail_en=(
            f"{len(found)}/4 groups with a stored section"
            + ("" if present else "; missing: " + ", ".join(g[1] for g in absent))
        ),
        searched_es="encabezados del análisis completo, secciones y narrativa de la versión",
        searched_en="the version's full-analysis headings, sections and narrative",
    )


def _sources_block(db: Session, thesis: ThesisVersion) -> CompletenessBlock:
    total = db.scalar(
        select(func.count()).select_from(Claim).where(
            Claim.thesis_version_id == thesis.id, *tenant_filters(db, Claim)
        )
    ) or 0
    sourced = db.scalar(
        select(func.count(func.distinct(Claim.id)))
        .select_from(Claim)
        .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            (ClaimEvidence.source_url.is_not(None)) | (ClaimEvidence.document_id.is_not(None)),
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or 0
    quotes = db.scalar(
        select(func.count())
        .select_from(ClaimEvidence)
        .join(Claim, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            ClaimEvidence.quote.is_not(None),
            func.length(func.trim(ClaimEvidence.quote)) > 0,
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or 0
    # Cita exacta por afirmación: un enlace sin cita literal no respalda
    # la afirmación (antes bastaba el enlace y las citas solo se contaban).
    quoted_claims = db.scalar(
        select(func.count(func.distinct(Claim.id)))
        .select_from(Claim)
        .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            (ClaimEvidence.source_url.is_not(None)) | (ClaimEvidence.document_id.is_not(None)),
            ClaimEvidence.quote.is_not(None),
            func.length(func.trim(ClaimEvidence.quote)) > 0,
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or 0
    present = total > 0 and sourced >= total and quoted_claims >= total
    return CompletenessBlock(
        key="sources",
        label_es="Fuentes por afirmación y bibliografía",
        label_en="Sources per claim and bibliography",
        present=present,
        applicable=True,
        detail_es=(
            f"{sourced}/{total} afirmaciones con fuente enlazable; "
            f"{quoted_claims}/{total} con cita exacta de su fuente "
            f"({quotes} citas registradas)"
            + ("" if present else "; la bibliografía no respalda cada afirmación")
        ),
        detail_en=(
            f"{sourced}/{total} claims with a linkable source; "
            f"{quoted_claims}/{total} with an exact quote from their source "
            f"({quotes} quotes stored)"
            + ("" if present else "; the bibliography does not back every claim")
        ),
        searched_es="afirmaciones y evidencias (enlace o documento) de la versión",
        searched_en="the version's claims and evidence (link or document)",
    )


def _watch_items_count(db: Session, thesis: ThesisVersion) -> int:
    """Hitos persistidos de la tesis viva (si el modelo existe en esta rama)."""
    try:
        from app.models.entities import ThesisWatchItem
    except Exception:
        return 0
    # El modelo puede existir sin la tabla (migracion 0178 aun no aplicada
    # o BD de test parcial): sin tabla no hay hitos persistidos que contar.
    from sqlalchemy import inspect as sa_inspect

    if not sa_inspect(db.bind).has_table(ThesisWatchItem.__tablename__):
        return 0
    return db.scalar(
        select(func.count()).select_from(ThesisWatchItem).where(
            ThesisWatchItem.thesis_version_id == thesis.id,
            *tenant_filters(db, ThesisWatchItem),
        )
    ) or 0


def _milestones_block(
    db: Session, thesis: ThesisVersion, headings: list[str]
) -> CompletenessBlock:
    catalysts = [c for c in (thesis.catalysts or []) if isinstance(c, dict)]
    # A24: misma lectura de claves que thesis_watch (due_date incluido);
    # un catalizador fechado con due_date contaba como sin fecha aqui.
    dated = [
        c for c in catalysts
        if str(c.get("date") or c.get("when") or c.get("due_date") or "").strip()
    ]
    section = _any_heading(
        headings, "hitos", "cuello", "bottleneck", "milestone", "que vigilar", "what to watch"
    )
    watch_items = _watch_items_count(db, thesis)
    present = bool(dated) or section or watch_items > 0
    return CompletenessBlock(
        key="milestones_bottlenecks",
        label_es="Hitos y cuellos de botella",
        label_en="Milestones and bottlenecks",
        present=present,
        applicable=True,
        detail_es=(
            f"{len(dated)}/{len(catalysts)} catalizadores con fecha; "
            f"{watch_items} hitos persistidos de la tesis viva"
            + ("; apartado de hitos/vigilancia persistido" if section else "")
            + ("" if present else "; ningún hito fechado ni apartado de cuellos")
        ),
        detail_en=(
            f"{len(dated)}/{len(catalysts)} catalysts with a date; "
            f"{watch_items} stored live-thesis milestones"
            + ("; stored milestones/watch section" if section else "")
            + ("" if present else "; no dated milestone or bottleneck section")
        ),
        searched_es=(
            "catalizadores fechados, hitos persistidos de la tesis viva y "
            "apartados de hitos/cuellos de la versión"
        ),
        searched_en=(
            "dated catalysts, stored live-thesis milestones and the "
            "version's milestone/bottleneck sections"
        ),
    )


def _risks_block(thesis: ThesisVersion, headings: list[str]) -> CompletenessBlock:
    risks = _any_heading(headings, "riesgos", "risks", "red team")
    criteria = [c for c in (thesis.invalidation_criteria or []) if str(c).strip()]
    rules = [r for r in (thesis.invalidation_rules or []) if isinstance(r, dict)]
    missing_es, missing_en = [], []
    if not risks:
        missing_es.append("apartado de riesgos")
        missing_en.append("risks section")
    if not criteria and not rules:
        missing_es.append("criterios o reglas de invalidación")
        missing_en.append("invalidation criteria or rules")
    return CompletenessBlock(
        key="risks_invalidation",
        label_es="Riesgos e invalidación",
        label_en="Risks and invalidation",
        present=not missing_es,
        applicable=True,
        detail_es=(
            f"{len(criteria)} criterios y {len(rules)} reglas medibles de invalidación"
            + ("" if not missing_es else "; falta: " + ", ".join(missing_es))
        ),
        detail_en=(
            f"{len(criteria)} invalidation criteria and {len(rules)} measurable rules"
            + ("" if not missing_en else "; missing: " + ", ".join(missing_en))
        ),
        searched_es="apartados de riesgos y criterios/reglas de invalidación de la versión",
        searched_en="the version's risks sections and invalidation criteria/rules",
    )


def _position_block(
    db: Session, company: Company, *, include_position: bool
) -> CompletenessBlock:
    searched_es = "posiciones persistidas del usuario para esta compañía"
    searched_en = "the user's stored positions for this company"
    if not include_position:
        # Conocimiento/audio nunca leen cartera: no aplica, no es un faltante.
        return CompletenessBlock(
            key="position", label_es="Posición declarada", label_en="Declared position",
            present=False, applicable=False,
            detail_es="no aplica a esta descarga (no se lee ninguna cartera)",
            detail_en="not applicable to this download (no portfolio is read)",
            searched_es=searched_es, searched_en=searched_en,
        )
    if session_tenant_id(db) is None:
        return CompletenessBlock(
            key="position", label_es="Posición declarada", label_en="Declared position",
            present=False, applicable=True,
            detail_es="sin contexto de usuario: no se pudo leer la cartera",
            detail_en="no user context: the portfolio could not be read",
            searched_es=searched_es, searched_en=searched_en,
        )
    positions = [
        p for p in db.scalars(
            select(Position).where(
                Position.company_id == company.id, *tenant_filters(db, Position)
            )
        ).all() if p.quantity
    ]
    # Declarar «sin posición, tesis de seguimiento» también cierra el bloque:
    # lo profesional es que el informe lo diga, no que exista la posición.
    detail_es = (
        f"{len(positions)} posición(es) registrada(s) con cantidad"
        if positions
        else "sin posición registrada: el informe lo declara como seguimiento"
    )
    detail_en = (
        f"{len(positions)} recorded position(s) with quantity"
        if positions
        else "no recorded position: the report declares it a watchlist thesis"
    )
    return CompletenessBlock(
        key="position", label_es="Posición declarada", label_en="Declared position",
        present=True, applicable=True,
        detail_es=detail_es, detail_en=detail_en,
        searched_es=searched_es, searched_en=searched_en,
    )


def _bank_sector_block(
    db: Session, company: Company, *, created_at: datetime | None = None,
) -> CompletenessBlock:
    """Bloque sectorial bancario: sin CET1/NPL/ROTE/NIM/eficiencia/TBV
    la tesis de un banco NO está completa (auditoría 2026-12-14: SAN
    decía que no faltaban capas faltando el CET1). No aplicable al
    resto de sectores."""
    from app.services.bank_sector import (
        BANK_CORE_LABELS_EN,
        BANK_CORE_METRICS,
        bank_evidence_date,
        is_bank_company,
        reported_bank_annual,
    )

    if not is_bank_company(company):
        return CompletenessBlock(
            key="bank_sector_metrics",
            label_es="Métricas sectoriales bancarias",
            label_en="Bank sector metrics",
            present=False,
            applicable=False,
            detail_es="no es un banco",
            detail_en="not a bank",
            searched_es="marco de empresa resuelto",
            searched_en="resolved company framework",
        )
    today = datetime.now(UTC).date()
    cutoff = min(today, bank_evidence_date(created_at)) if created_at is not None else today
    facts = db.scalars(
        select(FinancialFact).where(
            *tenant_filters(db, FinancialFact),
            FinancialFact.company_id == company.id,
            FinancialFact.metric.in_([metric for metric, _ in BANK_CORE_METRICS]),
            FinancialFact.is_reported.is_(True),
        )
    )
    present_metrics = {fact.metric for fact in facts if reported_bank_annual(fact, as_of=cutoff)}
    missing = [metric for metric, _ in BANK_CORE_METRICS if metric not in present_metrics]
    labels = dict(BANK_CORE_METRICS)
    return CompletenessBlock(
        key="bank_sector_metrics",
        label_es="Métricas sectoriales bancarias",
        label_en="Bank sector metrics",
        present=not missing,
        applicable=True,
        detail_es="completo" if not missing else "falta: " + ", ".join(labels[key] for key in missing),
        detail_en="complete" if not missing else "missing: " + ", ".join(BANK_CORE_LABELS_EN[key] for key in missing),
        searched_es=f"datos anuales reportados hasta {cutoff.isoformat()} de CET1, NPL, ROTE, NIM, eficiencia y valor tangible",
        searched_en=f"annual reported facts through {cutoff.isoformat()} for CET1, NPL, ROTE, NIM, efficiency and tangible book",
    )


def evaluate_thesis_completeness(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    sections: list[ThesisSection] | None = None,
    include_position: bool = False,
    quality: bool = False,
    discovery: bool = False,
) -> CompletenessReport:
    """Evalúa los bloques núcleo sobre lo persistido; no escribe ni recalcula.

    ``quality=True`` (estándar profesional tras su flag) añade los bloques
    de calidad del benchmark a los de presencia: la puerta pasa de «está
    el bloque» a «el bloque cumple el estándar». ``discovery=True``
    (barrido automático tras su flag) ejecuta el descubrimiento sobre las
    fuentes ya ingeridas de la empresa y añade su bloque: sin barrido
    ejecutado sobre fuentes, «borrador incompleto». Sin ninguno de los
    dos, el informe es exactamente el de antes.
    """
    if sections is None:
        sections = list(
            db.scalars(
                select(ThesisSection)
                .where(ThesisSection.thesis_version_id == thesis.id)
                .order_by(ThesisSection.order_index, ThesisSection.id)
            ).all()
        )
    headings = _headings(thesis, sections)
    blocks = (
        _verdict_block(thesis),
        _finance_block(headings),
        _sources_block(db, thesis),
        _milestones_block(db, thesis, headings),
        _risks_block(thesis, headings),
        _position_block(db, company, include_position=include_position),
        _bank_sector_block(db, company, created_at=getattr(thesis, "created_at", None)),
    )
    if quality:
        # Import perezoso: el estándar importa CompletenessBlock de aquí.
        from app.services.thesis_professional_standard import (
            evaluate_professional_standard,
        )

        blocks = blocks + evaluate_professional_standard(
            db, company, thesis, sections=sections,
            include_position=include_position,
        )
    sweep = None
    if discovery:
        # Import perezoso: el barrido importa CompletenessBlock de aquí.
        from app.services.thesis_discovery_sweep import (
            discovery_sweep_block,
            run_discovery_sweep,
        )

        sweep = run_discovery_sweep(db, company)
        blocks = blocks + (discovery_sweep_block(sweep),)
    return CompletenessReport(blocks=blocks, discovery=sweep)


def completeness_lines(report: CompletenessReport, *, en: bool = False) -> list[str]:
    """Sección del memo: rótulo de borrador incompleto o cierre de completitud."""
    def tr(es: str, english: str) -> str:
        return english if en else es

    out = [tr("## Completitud del informe", "## Report completeness"), ""]
    if report.complete:
        quality = any(b.key.startswith("quality_") for b in report.blocks)
        sweep_note_es = (
            " El barrido automático de completitud se ejecutó sobre las "
            "fuentes ingeridas (geografía, acuerdos/JV y últimas noticias "
            "con cita, o hueco declarado tras buscar; ver su sección)."
            if any(b.key == "discovery_sweep" for b in report.blocks) else ""
        )
        sweep_note_en = (
            " The automatic completeness sweep ran over the ingested "
            "sources (geography, agreements/JVs and latest news with "
            "citations, or a gap declared after searching; see its section)."
            if any(b.key == "discovery_sweep" for b in report.blocks) else ""
        )
        out.append(tr(
            ("Bloques núcleo y de calidad del estándar profesional presentes "
             "en esta versión (tarjeta de decisión, dos preguntas, puente "
             "EV→equity y dilución, producto/clientes/competencia, "
             "situación actual con noticias fechadas, finanzas con caja, "
             "deuda y guía, cuellos e hitos con estado, citas exactas "
             "inline, kill switches, foso "
             "falsable, pre-mortem, bandas, sensibilidad, revisión/caducidad, "
             "regla de cartera, una cifra por métrica y aritmética sellada). "
             "Completitud no es acierto: sigue siendo investigación, no "
             "asesoramiento financiero." + sweep_note_es)
            if quality else
            "Bloques núcleo presentes en esta versión (veredicto y escenarios, "
            "finanzas, fuentes por afirmación, hitos y cuellos, riesgos e "
            "invalidación"
            + (", posición declarada" if any(
                b.key == "position" and b.applicable for b in report.blocks) else "")
            + "). Completitud no es acierto: sigue siendo investigación, no "
            "asesoramiento financiero." + sweep_note_es,
            ("Core and professional-standard quality blocks present in this "
             "version (decision card, two questions, EV→equity bridge and "
             "dilution, inline citations, kill switches, falsifiable moat, "
             "pre-mortem, bands, sensitivity, review/expiry, portfolio rule, "
             "one figure per metric and sealed arithmetic). Completeness is "
             "not correctness: this remains research, not financial advice."
             + sweep_note_en)
            if quality else
            "Core blocks present in this version (verdict and scenarios, "
            "finances, sources per claim, milestones and bottlenecks, risks "
            "and invalidation"
            + (", declared position" if any(
                b.key == "position" and b.applicable for b in report.blocks) else "")
            + "). Completeness is not correctness: this remains research, not "
            "financial advice." + sweep_note_en,
        ))
        out.append("")
        return out
    quality = any(b.key.startswith("quality_") for b in report.blocks)
    out.append(tr(
        ("> BORRADOR INCOMPLETO: faltan bloques núcleo o de calidad del "
         "estándar profesional, así que este documento "
         if quality else
         "> BORRADOR INCOMPLETO: faltan bloques núcleo, así que este documento ")
        + "no se presenta como informe profesional completo. Lo que hay se "
        "conserva tal cual está persistido; lo que falta se lista abajo con "
        "dónde se buscó, y no se rellena.",
        ("> INCOMPLETE DRAFT: core or professional-standard quality blocks "
         "are missing, so this document is not "
         if quality else
         "> INCOMPLETE DRAFT: core blocks are missing, so this document is not ")
        + "presented as a complete professional report. What exists is kept as "
        "stored; what is missing is listed below with where it was looked "
        "for, and is not filled in.",
    ))
    out.append("")
    out.append(tr("| Bloque núcleo | Estado | Dónde se buscó |",
                  "| Core block | Status | Where it was looked for |"))
    out.append("|---|---|---|")
    for block in report.blocks:
        if not block.applicable:
            status = tr("no aplica", "not applicable")
        elif block.present:
            status = tr("presente", "present")
        else:
            status = tr("FALTA", "MISSING")
        detail = block.detail_en if en else block.detail_es
        searched = block.searched_en if en else block.searched_es
        label = block.label_en if en else block.label_es
        out.append(f"| {label} | {status}: {detail} | {searched} |")
    out.append("")
    return out
