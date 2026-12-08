"""Cerebro: por qué salió (o no) una compañía en ProPicks.

PR-H del programa Cerebro. La pregunta «¿por qué salió ASTS en ProPicks?»
caía en la respuesta general de ProPicks (último run con ganadores), que no
dice nada de la compañía nombrada. Aquí se cruza el candidato guardado con
lo demás que hay guardado de esa compañía: catalizadores abiertos, consenso,
notas de analista y la revisión IA del shortlist.

Reglas:
- Determinista sobre lo guardado, sin LLM y sin recalcular el funnel en el
  chat: se leen ``propick_runs`` / ``propick_candidates`` del último run
  COMPLETADO del tenant. Un run en curso se declara, no se mezcla.
- Candidato ausente en ese run = hueco declarado (la compañía no se
  evaluó o el run no la cubrió); el motivo no se inventa.
- Gates fallidos se traducen a lenguaje llano por prefijo conocido; un gate
  desconocido se muestra tal cual (crudo), nunca reinterpretado.
- Métricas solo las persistidas no nulas, con su nombre; los ratios se
  muestran en % (así los compara el funnel), la deuda como múltiplo «x» y
  los scores sin unidad. Nada de unidades inventadas.
- Cruce con catalizadores/consenso/notas/revisión IA: cada bloque ausente
  se declara («sin consenso guardado»), nunca se omite en silencio.
- Routing acotado: la palabra «propicks» con UNA compañía clara. Sin
  compañía pasa a la respuesta general existente; con dos compañías o
  pregunta de concepto se deja pasar (``None``).
"""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company
from app.models.analyst_consensus_snapshot import AnalystConsensusSnapshot
from app.models.analyst_note import AnalystNote
from app.models.entities import Catalyst, ProPickCandidate, ProPickRun
from app.models.propick_review import PropickReview
from app.schemas import ChatResponse
from app.services.brain_candles_tool import _companies_for_technical, _english

_ASKS_PROPICKS_RE = re.compile(r"(?i)\bpro[\s-]?picks?\b")
# Pregunta de concepto: «qué es ProPicks» pide explicación, no el cruce.
_CONCEPT_RE = re.compile(
    r"(?i)\bqu[eé]\s+es\s+(?:el\s+|la\s+|los\s+)?pro[\s-]?picks?\b"
    r"|\bwhat\s+is\s+pro[\s-]?picks?\b"
)

_MAX_CATALYSTS = 3
_MAX_METRICS = 6

# Ratios que el funnel compara como fracción (0.08 = 8 %): se muestran en %.
_RATIO_METRICS = {
    "roic",
    "cfroi_approx",
    "wacc",
    "roe_5y",
    "fcf_margin_5y",
    "revenue_cagr",
    "momentum_12m",
    "momentum_12_1",
}
_MULTIPLE_METRICS = {"net_debt_to_ebitda"}
_PERCENTILE_METRICS = {"factor_quality_pct", "factor_momentum_pct", "factor_value_pct"}
_METRIC_NAMES = {
    "roic": ("ROIC", "ROIC"),
    "cfroi_approx": ("CFROI aprox.", "approx. CFROI"),
    "wacc": ("WACC", "WACC"),
    "roe_5y": ("ROE 5 años", "5y ROE"),
    "fcf_margin_5y": ("margen FCF 5 años", "5y FCF margin"),
    "revenue_cagr": ("CAGR ingresos", "revenue CAGR"),
    "momentum_12m": ("momentum 12m", "12m momentum"),
    "momentum_12_1": (
        "momentum 12-1 (observacional, no puntúa)",
        "12-1 momentum (observational, not scored)",
    ),
    "net_debt_to_ebitda": ("deuda neta/EBITDA", "net debt/EBITDA"),
    "quality_moat_score_v2": ("moat v2", "moat v2"),
    # Percentiles [0, 1] del universo (factors-v0): observacionales, no puntúan.
    "factor_quality_pct": (
        "percentil de calidad (observacional, no puntúa)",
        "quality percentile (observational, not scored)",
    ),
    "factor_momentum_pct": (
        "percentil de momentum (observacional, no puntúa)",
        "momentum percentile (observational, not scored)",
    ),
    "factor_value_pct": (
        "percentil de valor (observacional, no puntúa)",
        "value percentile (observational, not scored)",
    ),
}


def _fmt_day(value, en: bool) -> str:
    if value is None:
        return "N/D"
    if hasattr(value, "date"):  # datetime -> date
        value = value.date()
    return value.isoformat() if en else value.strftime("%d/%m/%Y")


def _fmt_metric(key: str, value, en: bool) -> str:
    name = _METRIC_NAMES.get(key, (key, key))[0 if not en else 1]

    def num(text: str) -> str:
        return text if en else text.replace(".", ",")

    if key in _RATIO_METRICS:
        return f"{name} {num(f'{float(value) * 100:.1f}')}%"
    if key in _PERCENTILE_METRICS:
        return f"{name} {float(value) * 100:.0f}"
    if key in _MULTIPLE_METRICS:
        return f"{name} {num(f'{float(value):.2f}')}x"
    if isinstance(value, float):
        return f"{name} {num(f'{value:.2f}')}"
    return f"{name} {value}"


def _gate_line(gate: str, en: bool) -> str:
    """Traduce un gate fallido conocido; el desconocido se muestra crudo."""
    if gate.startswith("coverage:"):
        got = gate.split(":", 1)[1]
        return (
            f"insufficient metric coverage ({got} present)"
            if en
            else f"cobertura de métricas insuficiente ({got} presentes)"
        )
    if gate.startswith("consistency_data:"):
        years = gate.split(":", 1)[1].removesuffix("y")
        return (
            f"not enough earnings history ({years} years with data)"
            if en
            else f"historial de beneficios insuficiente ({years} años con dato)"
        )
    if gate.startswith("consistency:"):
        got = gate.split(":", 1)[1]
        pos, _, total = got.partition("/")
        return (
            f"positive earnings in only {pos} of {total} years"
            if en
            else f"beneficios positivos solo en {pos} de {total} años"
        )
    if gate.startswith("leverage:"):
        val = gate.split(":", 1)[1]
        return (
            f"leverage above the funnel maximum ({val}x)"
            if en
            else f"apalancamiento por encima del máximo del funnel ({val}x)"
        )
    if gate == "quality_gate:missing":
        return (
            "quality gate without enough data (ROIC/CFROI/WACC missing)"
            if en
            else "gate de calidad sin datos suficientes (faltan ROIC/CFROI/WACC)"
        )
    if gate.startswith("quality_gate:roe"):
        return (
            "ROE below the cost-of-equity proxy (declared approximation for financials)"
            if en
            else "ROE por debajo del coste de equity (aproximación declarada para financieras)"
        )
    if gate.startswith("roic:"):
        return "ROIC below the WACC" if en else "ROIC por debajo del WACC"
    if gate.startswith("cfroi:"):
        return "CFROI below the WACC" if en else "CFROI por debajo del WACC"
    if gate.startswith("clase_duplicada:"):
        canonical = gate.split(":", 1)[1]
        return (
            f"duplicate share class: the {canonical} class was kept (higher average volume)"
            if en
            else f"clase duplicada: se quedó la clase {canonical} (mayor volumen medio)"
        )
    return gate  # desconocido: crudo, nunca reinterpretado


def answer_propicks_why_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Por qué la compañía nombrada salió (o no) en ProPicks, o ``None``."""
    text = (question or "").strip()
    if not text:
        return None
    if not _ASKS_PROPICKS_RE.search(text):
        return None
    if _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    en = _english()

    # Solo runs COMPLETADOS (misma regla que la respuesta general): uno en
    # curso aún no tiene ganadores. Si el más reciente está en curso, se dice.
    run = db.scalars(
        select(ProPickRun)
        .where(*tenant_filters(db, ProPickRun), ProPickRun.status == "completed")
        .order_by(ProPickRun.as_of.desc())
        .limit(1)
    ).first()
    latest_any = db.scalars(
        select(ProPickRun).where(*tenant_filters(db, ProPickRun)).order_by(ProPickRun.as_of.desc()).limit(1)
    ).first()
    in_progress_note = None
    if latest_any is not None and (run is None or latest_any.id != run.id):
        in_progress_note = (
            f"The most recent run ({_fmt_day(latest_any.as_of, en)}) is «{latest_any.status}» and has no result yet; I show the last completed one."
            if en
            else f"El run más reciente ({_fmt_day(latest_any.as_of, en)}) está «{latest_any.status}» y aún no tiene resultado; muestro el último completado."
        )

    head = f"**{company.ticker} · {company.name}**"
    lines = [head]
    sources: list[dict] = []
    missing_blocks = 0

    if run is None:
        lines.append(
            "There is no completed ProPicks run saved yet; I won't invent the reason."
            if en
            else "Todavía no hay ningún run de ProPicks completado; no invento el motivo."
        )
        missing_blocks += 1
    else:
        when = _fmt_day(run.as_of, en)
        sources.append({"kind": "propick_run", "id": run.id, "title": f"Run ProPicks {when}"})
        cand = db.scalars(
            select(ProPickCandidate)
            .where(
                *tenant_filters(db, ProPickCandidate),
                ProPickCandidate.run_id == run.id,
                ProPickCandidate.company_id == company.id,
            )
            .limit(1)
        ).first()
        if cand is None:
            lines.append(
                f"{company.ticker} is not among the companies evaluated in the last completed run ({when}); I won't invent the reason."
                if en
                else f"{company.ticker} no aparece evaluada en el último run completado ({when}); no invento el motivo."
            )
            missing_blocks += 1
        else:
            sources.append(
                {
                    "kind": "propick_candidate",
                    "id": cand.id,
                    "title": f"ProPick {company.ticker} {when}",
                }
            )
            if cand.passed:
                score = (
                    (f"{float(cand.score):.1f}" if en else f"{float(cand.score):.1f}".replace(".", ","))
                    if cand.score is not None
                    else "N/D"
                )
                if cand.rank is None:
                    # Pasó los gates pero no entró en el top N del run (o sin
                    # score): decir que «salió» sería falso.
                    lines.append(
                        f"In the {when} run it passed the funnel but did not make the top N (top_n={run.top_n})."
                        if en
                        else f"En el run del {when} pasó el funnel pero no entró en el top N (top_n={run.top_n}) de ese run."
                    )
                else:
                    lines.append(
                        f"In the {when} run it passed every gate: rank #{cand.rank}, score {score}."
                        if en
                        else f"En el run del {when} pasó todos los gates: puesto #{cand.rank}, score {score}."
                    )
                metrics = [
                    _fmt_metric(k, v, en)
                    for k, v in (cand.metrics or {}).items()
                    if k != "rank" and v is not None
                ][:_MAX_METRICS]
                if metrics:
                    lines.append(
                        ("Saved funnel metrics: " if en else "Métricas guardadas del funnel: ")
                        + "; ".join(metrics)
                        + "."
                    )
            else:
                gates = cand.failed_gates or []
                if gates:
                    lines.append(
                        f"In the {when} run it did NOT pass the funnel. Failed gates:"
                        if en
                        else f"En el run del {when} NO pasó el funnel. Gates fallados:"
                    )
                    lines.extend(f"- {_gate_line(g, en)}." for g in gates)
                else:
                    lines.append(
                        f"In the {when} run it did NOT pass the funnel, but no failed gates are recorded; I won't invent the reason."
                        if en
                        else f"En el run del {when} NO pasó el funnel; sin gates registrados (no invento el motivo)."
                    )

    # --- cruce con lo demás guardado -------------------------------------
    catalysts = db.scalars(
        select(Catalyst)
        .where(
            *tenant_filters(db, Catalyst),
            Catalyst.company_id == company.id,
            Catalyst.status == "open",
        )
        .order_by(Catalyst.due_date.is_(None), Catalyst.due_date.asc())
        .limit(_MAX_CATALYSTS + 1)
    ).all()
    if catalysts:
        shown = catalysts[:_MAX_CATALYSTS]
        extra = len(catalysts) > _MAX_CATALYSTS
        lines.append("Open catalysts saved:" if en else "Catalizadores abiertos guardados:")
        for row in shown:
            title = (row.title or "").strip() or "N/D"
            day = _fmt_day(row.due_date, en)
            lines.append(f"- {title}, {day}.")
        if extra:
            lines.append("…" if en else "…")
    else:
        missing_blocks += 1
        lines.append(
            f"No open catalyst saved for {company.ticker}."
            if en
            else f"Sin catalizadores abiertos guardados de {company.ticker}."
        )

    consensus = db.scalars(
        select(AnalystConsensusSnapshot)
        .where(
            *tenant_filters(db, AnalystConsensusSnapshot),
            AnalystConsensusSnapshot.company_id == company.id,
        )
        .order_by(AnalystConsensusSnapshot.period.desc())
        .limit(1)
    ).first()
    if consensus is not None:
        period = consensus.period.strftime("%m/%Y")
        parts = [
            (consensus.strong_buy, "compra fuerte", "strong buy"),
            (consensus.buy, "compra", "buy"),
            (consensus.hold, "mantener", "hold"),
            (consensus.sell, "venta", "sell"),
            (consensus.strong_sell, "venta fuerte", "strong sell"),
        ]
        detail = ", ".join(f"{n} {(es if not en else enw)}" for n, es, enw in parts if n is not None) or (
            "sin recuento" if not en else "no counts"
        )
        lines.append(
            f"Saved consensus ({consensus.source}, {period}): {detail}."
            if en
            else f"Consenso guardado ({consensus.source}, {period}): {detail}."
        )
        sources.append(
            {"kind": "analyst_consensus", "id": consensus.id, "title": f"Consenso {company.ticker} {period}"}
        )
    else:
        missing_blocks += 1
        lines.append(
            f"No analyst consensus saved for {company.ticker}."
            if en
            else f"Sin consenso de analistas guardado de {company.ticker}."
        )

    note = db.scalars(
        select(AnalystNote)
        .where(*tenant_filters(db, AnalystNote), AnalystNote.company_id == company.id)
        .order_by(AnalystNote.note_date.desc())
        .limit(1)
    ).first()
    if note is not None:
        day = _fmt_day(note.note_date, en)
        rating = (note.rating_new or "").strip() or "N/D"
        lines.append(
            f"Latest analyst note saved: {note.firm}, {note.action}, rating {rating} ({day})."
            if en
            else f"Última nota de analista guardada: {note.firm}, {note.action}, rating {rating} ({day})."
        )
        sources.append({"kind": "analyst_note", "id": note.id, "title": f"Nota {note.firm} {company.ticker}"})
    else:
        missing_blocks += 1
        lines.append(
            f"No analyst note saved for {company.ticker}."
            if en
            else f"Sin notas de analista guardadas de {company.ticker}."
        )

    review = db.scalars(
        select(PropickReview)
        .where(*tenant_filters(db, PropickReview), PropickReview.ticker == company.ticker)
        .order_by(PropickReview.reviewed_at.desc())
        .limit(1)
    ).first()
    if review is not None:
        day = _fmt_day(review.reviewed_at, en)
        conf = f"{float(review.confidence) * 100:.0f}%"
        if review.decision == "keep":
            verdict = "la mantiene" if not en else "keeps it"
        elif review.decision == "veto":
            verdict = "la veta" if not en else "vetoes it"
        else:
            verdict = review.decision  # desconocido: crudo
        lines.append(
            f"AI review ({day}): {verdict}, confidence {conf}."
            if en
            else f"Revisión IA ({day}): {verdict}, confianza {conf}."
        )
        sources.append({"kind": "propick_review", "id": review.id, "title": f"Revisión IA {company.ticker}"})
    else:
        missing_blocks += 1
        lines.append(
            "No AI review saved for this name (shown as «sin revision IA» in the shortlist)."
            if en
            else "Sin revisión IA guardada de este valor (en el shortlist sale «sin revision IA»)."
        )

    from datetime import date as _date

    hoy = _date.today()
    hoy_txt = hoy.isoformat() if en else hoy.strftime("%d/%m/%Y")
    lines.append(
        f"The cross above (catalysts, consensus, notes, AI review) is the saved state as of today ({hoy_txt}), not at the run's date."
        if en
        else f"El cruce anterior (catalizadores, consenso, notas y revisión IA) es el estado guardado a fecha de hoy ({hoy_txt}), no el de la fecha del run."
    )
    if in_progress_note:
        lines.append(in_progress_note)
    lines.append(
        "This is the saved output of your deterministic funnel and your saved data, not a buy recommendation."
        if en
        else "Es la salida guardada de tu funnel determinista y de tus datos, no una recomendación de compra."
    )

    return ChatResponse(
        answer="\n".join(lines),
        confidence=0.85 if run is not None else 0.2,
        insufficient_data=run is None,
        llm_trace={"path": "propicks_why", "provider_calls": 0, "generated": False},
        sources=sources,
    )
