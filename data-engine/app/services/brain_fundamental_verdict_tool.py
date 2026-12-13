"""Herramienta de nota del Cerebro: el marco de calidad de Nico, con huecos declarados.

Responde «¿qué nota le pones a los resultados de ASTS?», «analiza ASTS a
precio actual, nota», «dame la nota final de ASTS», «marco de calidad de
ASTS» aplicando los criterios del marco de calidad de Nico (margen neto
medio > 15 %, ROE medio > 15 %, ROA medio > 7 %, ROIC > WACC,
ND/EBITDA < 3, beneficio en 4 de 5 años, crecimiento de ventas; para la
nota de inversión a precio actual, FCF yield > 5 %) sobre las métricas
calculadas de ``metric_calculation_service`` y los ``FinancialFact``
guardados. La nota de resultados y la nota de inversión se dan por
separado, como pide el marco.

Veracidad:

- Composición determinista (sin LLM ni llamadas a proveedores): cada
  criterio se evalúa contra el umbral documentado (MARCO_V2 en
  ``metric_calculation_service`` y los apuntes de Nico del 2026-09-25) y
  se muestra su valor, su periodo y su umbral.
- Cada hueco se declara: un criterio sin datos no cuenta ni a favor ni
  en contra; se lista en «huecos» con el motivo (métrica no disponible,
  EBITDA negativo o ausente, WACC no calculado, falta market cap…). Si
  no hay ningún criterio evaluable, la respuesta dice que no puede poner
  nota y qué falta, en vez de inventar una cifra.
- La confianza baja con la cobertura: media de la confianza de las
  métricas evaluadas multiplicada por la fracción de criterios
  evaluables, y se dice cómo se calcula.
- Fail-closed: si la pregunta no pide nota/marco de calidad o no nombra
  exactamente una compañía del catálogo (ni hay una en la página),
  devuelve ``None`` y la pregunta sigue su ruta normal.
"""

from __future__ import annotations

import re
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.models import Company, FinancialFact
from app.schemas import ChatResponse
from app.services.brain_data_tools import _number, _source
from app.services.brain_technical_tools import _companies_for_technical
from app.services.metric_calculation_service import MetricCalculationService

# Petición inequívoca de nota: «nota de prensa» o «nota convertible» no
# enrutan aquí (ninguna de estas formas las cubre).
_SCORE_ASK_RE = re.compile(
    r"(?i)\b(?:qu[eé]\s+nota|pon(?:le)?\s+nota|dame\s+(?:la\s+)?nota|nota\s+final|"
    r"nota\s+de\s+(?:inversi[oó]n|resultados)|marco\s+de\s+calidad|"
    r"quality\s+(?:score|grade|framework)|"
    # «analiza ASTS a precio actual, nota»: nota a secas al final o seguida de
    # puntuación, nunca «nota de prensa».
    r"nota\b(?!\s+de\s+prensa)(?=\s*$|\s*[.,;:!?)]))"
)
# «tomo/toma/tomar/apunta nota» es pedir que se recuerde algo, no una nota.
_NON_SCORE_RE = re.compile(r"(?i)\b(?:tomo|toma|tomar|tomad|apunta\w*)\s+nota\b")
_RESULTADOS_RE = re.compile(r"(?i)\bresultados\b")
# Pregunta de concepto: «qué es el marco de calidad» pide una explicación,
# no una nota; sigue la ruta normal.
_CONCEPT_RE = re.compile(r"(?i)\bqu[eé]\s+es\s+(?:el\s+)?marco\s+de\s+calidad\b")
_INVERSION_RE = re.compile(r"(?i)\b(?:inversi[oó]n|precio\s+actual)\b")

# Umbrales del marco de calidad de Nico (apuntes 2026-09-25; medias de
# hasta 5 años fiscales en metric_calculation_service, MARCO_V2).
_UMBRAL_MARGEN_NETO = Decimal("0.15")
_UMBRAL_ROE = Decimal("0.15")
_UMBRAL_ROA = Decimal("0.07")
_UMBRAL_ND_EBITDA = Decimal("3")
_UMBRAL_FCF_YIELD = Decimal("0.05")
_MIN_ANOS_POSITIVOS = 4
_VENTANA_ANOS = 5
# Con menos de 4 criterios medibles la nota se rotula provisional: un
# "10.0/10 (1/1)" con 6 huecos lee como verdict completo y no lo es. La
# cobertura viaja siempre en la propia linea de la nota.
_MIN_CRITERIOS_NOTA = 4


def _is_score_ask(text: str) -> bool:
    return bool(_SCORE_ASK_RE.search(text)) and not _NON_SCORE_RE.search(text)


def _pct(value: Decimal) -> str:
    return f"{_number(value * 100)} %"


def _annual_facts(db: Session, company: Company, metric: str, tenant: int | None) -> list[FinancialFact]:
    """Hechos anuales reportados de una métrica, del más reciente al más antiguo."""
    stmt = select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == metric,
        FinancialFact.is_reported.is_(True),
        FinancialFact.fiscal_year.isnot(None),
    )
    # Predicado explícito además del criteria global de database.py (segunda capa).
    if tenant is not None:
        stmt = stmt.where(FinancialFact.tenant_id == tenant)
    rows = list(db.execute(stmt.order_by(FinancialFact.fiscal_year.desc())).scalars())
    seen: set[int] = set()
    unique: list[FinancialFact] = []
    for row in rows:
        if row.fiscal_year in seen:
            continue
        seen.add(row.fiscal_year)
        unique.append(row)
    return unique


def _contiguos(facts: list[FinancialFact]) -> bool:
    """True si los ejercicios son consecutivos; si faltan años la ventana se
    rotula «ejercicios disponibles» en vez de «últimos 5 años»."""
    return all(
        facts[i].fiscal_year is not None
        and facts[i + 1].fiscal_year is not None
        and facts[i].fiscal_year == facts[i + 1].fiscal_year + 1
        for i in range(len(facts) - 1)
    )


def _metric_value(result) -> Decimal | None:
    return result.value if result.status == "ok" and result.value is not None else None


def _check(
    label_es: str,
    label_en: str,
    umbral: str,
    valor: Decimal | None,
    pasa: bool | None,
    periodo: str,
    motivo: str | None = None,
    fmt=_number,
) -> dict:
    return {
        "label_es": label_es,
        "label_en": label_en,
        "umbral": umbral,
        "valor": valor,
        "pasa": pasa,
        "periodo": periodo,
        "motivo": motivo,
        "fmt": fmt,
    }


def _build_checks(
    db: Session, company: Company, tenant: int | None, *, include_investment: bool
) -> tuple[list[dict], list[Decimal]]:
    """Evalúa cada criterio del marco; devuelve (checks, confianzas de lo evaluable)."""
    svc = MetricCalculationService()
    checks: list[dict] = []
    confidences: list[Decimal] = []

    def add_metric(metric: str, label_es: str, label_en: str, umbral: str, ok, fmt) -> None:
        result = svc.calculate(db, company, metric, persist=False)
        valor = _metric_value(result)
        if valor is None:
            checks.append(
                _check(
                    label_es,
                    label_en,
                    umbral,
                    None,
                    None,
                    "",
                    f"métrica {metric} no disponible con los hechos guardados",
                )
            )
            return
        confidences.append(result.confidence)
        checks.append(_check(label_es, label_en, umbral, valor, ok(valor), result.period or "", None, fmt))

    add_metric(
        "net_margin_5y",
        "Margen neto medio (hasta 5 años)",
        "Average net margin (up to 5y)",
        "> 15 %",
        lambda v: v > _UMBRAL_MARGEN_NETO,
        _pct,
    )
    add_metric(
        "roe_5y",
        "ROE medio (hasta 5 años)",
        "Average ROE (up to 5y)",
        "> 15 %",
        lambda v: v > _UMBRAL_ROE,
        _pct,
    )
    add_metric(
        "roa_5y",
        "ROA medio (hasta 5 años)",
        "Average ROA (up to 5y)",
        "> 7 %",
        lambda v: v > _UMBRAL_ROA,
        _pct,
    )

    roic = svc.calculate(db, company, "roic", persist=False)
    wacc = svc.calculate(db, company, "wacc", persist=False)
    roic_v, wacc_v = _metric_value(roic), _metric_value(wacc)
    if roic_v is None or wacc_v is None:
        falta_roic_wacc = "el ROIC" if roic_v is None else "el WACC calculado"
        if roic_v is None and wacc_v is None:
            falta_roic_wacc = "el ROIC y el WACC"
        checks.append(
            _check(
                "ROIC > WACC",
                "ROIC > WACC",
                "ROIC > WACC",
                None,
                None,
                "",
                f"falta {falta_roic_wacc}; no se inventa ninguna de las dos",
            )
        )
    else:
        confidences.append(min(roic.confidence, wacc.confidence))
        checks.append(
            _check(
                "ROIC > WACC",
                "ROIC > WACC",
                f"ROIC {_pct(roic_v)} vs WACC {_pct(wacc_v)}",
                roic_v - wacc_v,
                roic_v > wacc_v,
                roic.period or "",
                None,
                _pct,
            )
        )

    add_metric(
        "net_debt_to_ebitda",
        "Deuda neta / EBITDA",
        "Net debt / EBITDA",
        "< 3x",
        lambda v: v < _UMBRAL_ND_EBITDA,
        lambda v: f"{_number(v)}x",
    )

    ni = _annual_facts(db, company, "net_income", tenant)
    ventana_ni = ni[:_VENTANA_ANOS]
    if len(ventana_ni) < _MIN_ANOS_POSITIVOS:
        checks.append(
            _check(
                "Beneficio en 4 de los últimos 5 años",
                "Profit in 4 of the last 5 years",
                ">= 4 años en beneficio",
                None,
                None,
                "",
                f"solo hay {len(ventana_ni)} ejercicios de beneficio neto guardados",
            )
        )
    else:
        positivos = sum(1 for f in ventana_ni if f.value > 0)
        contiguos = _contiguos(ventana_ni)
        anos = (
            f"FY{ventana_ni[-1].fiscal_year}-FY{ventana_ni[0].fiscal_year}"
            if contiguos
            else f"ejercicios disponibles FY{ventana_ni[-1].fiscal_year}-FY{ventana_ni[0].fiscal_year}"
        )
        confidences.append(Decimal("1"))
        checks.append(
            _check(
                "Beneficio en 4 de los últimos 5 años",
                "Profit in 4 of the last 5 years",
                ">= 4 años en beneficio",
                Decimal(positivos),
                positivos >= _MIN_ANOS_POSITIVOS,
                anos,
                None,
                lambda v: f"{int(v)}",
            )
        )

    rev = _annual_facts(db, company, "revenue", tenant)
    ventana_rev = rev[:_VENTANA_ANOS]
    if len(ventana_rev) < 2:
        checks.append(
            _check(
                "Crecimiento de ventas",
                "Sales growth",
                "ventas en aumento",
                None,
                None,
                "",
                "hacen falta al menos 2 ejercicios de ingresos guardados",
            )
        )
    else:
        ultimo, primero = ventana_rev[0], ventana_rev[-1]
        anos = (
            f"FY{primero.fiscal_year}-FY{ultimo.fiscal_year}"
            if _contiguos(ventana_rev)
            else f"ejercicios disponibles FY{primero.fiscal_year}-FY{ultimo.fiscal_year}"
        )
        confidences.append(Decimal("1"))
        checks.append(
            _check(
                "Crecimiento de ventas",
                "Sales growth",
                "ventas en aumento",
                ultimo.value - primero.value,
                ultimo.value > primero.value,
                anos,
                None,
                _number,
            )
        )

    if include_investment:
        fcf = _annual_facts(db, company, "free_cash_flow", tenant)
        cap_stmt = select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap",
            FinancialFact.value > 0,
        )
        if tenant is not None:
            cap_stmt = cap_stmt.where(FinancialFact.tenant_id == tenant)
        # Cap canónica en solo lectura (A20): misma selección que
        # ficha/watchlist/screener; antes fiscal_year/updated_at elegía otra
        # fila y el FCF yield se calculaba sobre otra capitalización.
        from app.services.derived_market_cap_service import select_canonical_cap_fact

        cap = select_canonical_cap_fact(list(db.execute(cap_stmt).scalars()))
        fcf_fact = fcf[0] if fcf else None
        # «Precio actual» solo es actual si el market cap es del ejercicio del
        # FCF o posterior, en la MISMA divisa y con provenance verificable
        # (reportado o derived documentado). Un cap FY2019 en EUR frente a un
        # FCF en USD no es un yield: es un numero inventado por cruce.
        falta: list[str] = []
        if fcf_fact is None:
            falta.append("free cash flow anual reportado")
        if cap is None:
            falta.append("market cap guardado (precio actual)")
        elif fcf_fact is not None:
            if not cap.is_reported and cap.source_type != "derived":
                falta.append(f"market cap con provenance no verificable ({cap.source_type})")
            # La cap derivada canónica lleva fiscal_year=None y su periodo es
            # la fecha del precio: el año sale de ahí, no se declara ausente.
            cap_year = cap.fiscal_year
            if cap_year is None and str(cap.period or "")[:4].isdigit():
                cap_year = int(str(cap.period)[:4])
            if cap_year is None:
                falta.append("market cap sin ejercicio conocido")
            elif cap_year < fcf_fact.fiscal_year:
                falta.append(
                    f"market cap FY{cap_year} más antiguo que el FCF FY{fcf_fact.fiscal_year}"
                )
            if cap.unit and fcf_fact.unit and cap.unit != fcf_fact.unit:
                falta.append(f"divisa distinta (market cap {cap.unit}, FCF {fcf_fact.unit})")
        if falta:
            checks.append(
                _check(
                    "FCF yield a precio actual",
                    "FCF yield at current price",
                    "> 5 %",
                    None,
                    None,
                    "",
                    "falta " + " y ".join(falta),
                )
            )
        else:
            yield_v = fcf_fact.value / cap.value
            confidences.append(Decimal("1"))
            checks.append(
                _check(
                    "FCF yield a precio actual",
                    "FCF yield at current price",
                    "> 5 %",
                    yield_v,
                    yield_v > _UMBRAL_FCF_YIELD,
                    f"cap {cap.period} {cap.unit} · FCF FY{fcf_fact.fiscal_year} {fcf_fact.unit}",
                    None,
                    _pct,
                )
            )

    return checks, confidences


def _score_block(checks: list[dict], confidences: list[Decimal], english: bool) -> tuple[list[str], Decimal]:
    evaluables = [c for c in checks if c["pasa"] is not None]
    huecos = [c for c in checks if c["pasa"] is None]
    passed = sum(1 for c in evaluables if c["pasa"])
    lines: list[str] = []
    if not evaluables:
        motivos = "; ".join(
            (c["label_en"] if english else c["label_es"]) + f": {c['motivo']}" for c in huecos
        )
        lines.append(
            f"I can't grade it: no criterion is measurable with the stored facts. Gaps: {motivos}."
            if english
            else f"No puedo poner nota: ningún criterio es medible con los hechos guardados. Huecos: {motivos}."
        )
        return lines, Decimal("0")
    nota = round(10 * passed / len(evaluables), 1)
    cobertura = Decimal(len(evaluables)) / Decimal(len(checks))
    confianza = (sum(confidences) / Decimal(len(confidences))) * cobertura if confidences else Decimal("0")
    provisional = len(evaluables) < _MIN_CRITERIOS_NOTA
    titulo_es = "Nota provisional" if provisional else "Nota"
    titulo_en = "Provisional score" if provisional else "Score"
    lines.append(
        f"{titulo_es}: {nota}/10 ({passed}/{len(evaluables)} criterios medibles superados; "
        f"cobertura {len(evaluables)}/{len(checks)})."
        if not english
        else f"{titulo_en}: {nota}/10 ({passed}/{len(evaluables)} measurable criteria met; "
        f"coverage {len(evaluables)}/{len(checks)})."
    )
    for c in evaluables:
        marca = "✔" if c["pasa"] else "✘"
        valor = c["fmt"](c["valor"])
        label = c["label_en"] if english else c["label_es"]
        periodo = f" ({c['periodo']})" if c["periodo"] else ""
        lines.append(f"{marca} {label}: {valor} — umbral {c['umbral']}{periodo}")
    for c in huecos:
        label = c["label_en"] if english else c["label_es"]
        lines.append(
            f"· {label}: no data — {c['motivo']}" if english else f"· {label}: sin datos — {c['motivo']}"
        )
    lines.append(
        f"Confidence: {_number(confianza)} (mean confidence of the measured metrics x coverage "
        f"{len(evaluables)}/{len(checks)})."
        if english
        else f"Confianza: {_number(confianza)} (confianza media de las métricas medidas x cobertura "
        f"{len(evaluables)}/{len(checks)})."
    )
    return lines, confianza


def answer_fundamental_verdict_question(
    db: Session, question: str, page_company: Company | None = None
) -> ChatResponse | None:
    """Nota de resultados y/o de inversión del marco de calidad, o ``None``.

    ``None`` = esta herramienta no se hace cargo: la pregunta no pide nota,
    es de concepto, o no resuelve exactamente una compañía (ni hay una en
    la página). La ruta normal responde después; nunca se adivina la empresa.
    """
    text = (question or "").strip()
    if not text or not _is_score_ask(text) or _CONCEPT_RE.search(text):
        return None
    companies = _companies_for_technical(db, text, page_company)
    if len(companies) != 1:
        return None
    company = companies[0]
    tenant = db.info.get("tenant_id")
    english = _english()
    wants_results = bool(_RESULTADOS_RE.search(question))
    wants_investment = bool(_INVERSION_RE.search(question))
    if not wants_results and not wants_investment:
        wants_results = wants_investment = True

    sections: list[str] = []
    confianzas: list[Decimal] = []
    if wants_results:
        checks, confs = _build_checks(db, company, tenant, include_investment=False)
        block, confianza = _score_block(checks, confs, english)
        titulo = (
            f"Nota de resultados de {company.ticker} (marco de calidad, medias de hasta 5 años)"
            if not english
            else f"{company.ticker} results grade (quality framework, up to 5y averages)"
        )
        sections.append("\n".join([titulo, *block]))
        confianzas.append(confianza)
    if wants_investment:
        checks, confs = _build_checks(db, company, tenant, include_investment=True)
        block, confianza = _score_block(checks, confs, english)
        titulo = (
            f"Nota de inversión de {company.ticker} a precio actual (marco de calidad + FCF yield)"
            if not english
            else f"{company.ticker} investment grade at current price (quality framework + FCF yield)"
        )
        sections.append("\n".join([titulo, *block]))
        confianzas.append(confianza)

    confianza_final = float(min(confianzas)) if confianzas else 0.0
    ticker = company.ticker
    sources = [
        _source(
            "financial_facts",
            company.id,
            f"Reported financial facts {ticker}" if english else f"Hechos financieros reportados de {ticker}",
            f"/research/{ticker}?view=financials",
        )
    ]
    return ChatResponse(
        answer="\n\n".join(sections),
        sources=sources,
        model="deterministic",
        prompt_version="brain-fundamental-verdict-v1",
        confidence=confianza_final,
        llm_trace={"path": "fundamental_verdict", "provider_calls": 0, "generated": False},
    )
