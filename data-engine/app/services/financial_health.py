"""Conservative, source-citable annual accounting screens, not investment ratings."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Any

PIOTROSKI_SOURCE = "https://www.ivey.uwo.ca/media/3775523/value_investing_the_use_of_historical_financial_statement_information.pdf"
ALTMAN_SOURCE = "https://w4.stern.nyu.edu/finance/docs/WP/2002/pdf/wpa02052.pdf"


@dataclass(frozen=True)
class HealthFact:
    id: int
    metric: str
    year: int
    value: float
    unit: str
    period_end: date
    source_url: str
    source_type: str
    document_id: int | None = None

    def evidence(self) -> dict[str, Any]:
        return {"fact_id": self.id, "metric": self.metric, "value": self.value,
                "unit": self.unit, "period_end": self.period_end.isoformat(),
                "source_url": self.source_url, "source_type": self.source_type,
                "document_id": self.document_id}


class MissingInput(ValueError):
    pass


def _known(label: str | None) -> bool:
    return bool(label) and str(label).strip().lower() not in {"unknown", "other", "otros", "n/a", "none", "-"}


def calculate_health(facts: list[HealthFact], *, sector: str | None, company_type: str,
                     today: date | None = None, industry: str | None = None,
                     sic_sector: str | None = None,
                     unofficial_sector: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Use three consecutive FY anchors. Unknown is never scored as zero.

    ROA/turnover use beginning assets; leverage uses average assets, following
    Piotroski (2000). Equity issuance must be explicit, not a shares proxy.
    Altman Z'' excludes turnover and uses book equity (no +3.25 EM intercept).
    """
    today = today or date.today()
    out: dict[str, Any] = {"status": "not_evaluable", "piotroski": {
        "score": None, "evaluated": 0, "total": 9, "partial": True, "signals": [],
        "methodology_url": PIOTROSKI_SOURCE}, "altman": {
        "variant": "Z_double_prime", "score": None, "status": "not_evaluable",
        "methodology_url": ALTMAN_SOURCE},
        "notice": "Indicadores contables, no recomendación ni probabilidad de quiebra."}
    # Sin sector del perfil, la industria y la división SIC de la SEC (``sector_of_cik``) dicen qué empresa es:
    # «Unknown» dejaba sin Piotroski ni Altman a AAPL, TSM, CNQ o Airbus aunque su industria se conociera.
    # Cualquier señal financiera de cualquiera de las dos excluye igual (fail-closed).
    labels = [sector] if _known(sector) else [x for x in (industry, sic_sector) if _known(x)]
    # Sin NINGUNA clasificación oficial, el sector de reserva no oficial (Wikidata/Yahoo, unofficial_sector.py)
    # deja entrar al emisor, con su fuente y fecha a la vista. La oficial manda siempre: solo se mira sin etiquetas.
    basis = dict(unofficial_sector) if not labels and unofficial_sector else None
    if basis is not None and _known(basis.get("sector")):
        labels = [str(basis["sector"])]
        out["sector_basis"] = basis
        out["notice"] = f"{out['notice']} {basis.get('label') or 'Sector no oficial: ' + str(basis['sector'])}."
    if not labels:
        why = basis.get("reason") if basis else None
        out["reason"] = f"Sector sin clasificar: {why}" if why else "Sector sin clasificar"
        return out
    kind = " ".join([*(str(x) for x in labels), str(company_type)]).lower()
    if any(word in kind for word in ("financ", "finanzas", "bank", "insurance", "reit", "real estate", "pre_revenue", "pre-revenue", "etf", "fund", "fondo")):
        out["reason"] = "Modelo no aplicable a financieras, REIT o empresas preingresos"
        if "sector_basis" in out:
            out["reason"] += f" ({out['sector_basis'].get('label') or 'sector no oficial'})"
        return out
    usable = [f for f in facts if isfinite(f.value) and f.source_url.startswith("https://")
              and f.period_end <= today and f.unit and f.source_type not in {"seed", "manual", "inferred"}]
    by_key = {(f.metric, f.year): f for f in usable}
    # Latest observed FY is authoritative even if its inputs are incomplete.
    year = max((f.year for f in usable), default=None)
    if year is None:
        out["reason"] = "Sin ejercicios anuales con fuente"
        return out
    ends = {f.period_end for f in usable if f.year == year}
    out["fiscal_year"] = year
    if len(ends) != 1 or (today - max(ends)).days > 550:
        out["reason"] = "Ejercicio desactualizado o fechas incoherentes"
        return out
    current_end = next(iter(ends))
    out["period_end"] = current_end.isoformat()
    # Base única declarada: Piotroski/Altman son de EJERCICIO ANUAL
    # (p. ej. NVDA cerrado en enero), no TTM de los últimos trimestres
    # (p. ej. hasta julio). Sin esta etiqueta ambas fechas parecían la
    # misma métrica con datos de distinta antigüedad.
    out["period_basis"] = "annual_fiscal_year"
    out["definition_version"] = "piotroski.annual_fy.v1"
    # Contexto preingresos (ASTS y similares: aún sin ventas relevantes,
    # pero no clasificada pre_revenue porque ya factura algo). Piotroski y
    # Altman nacieron para empresas maduras: castigan pérdidas, reservas
    # negativas y margen/rotación sin ventas aunque haya caja de sobra.
    # Sin este contexto, un Z muy negativo se lee como quiebra inminente.
    # Umbral declarado: ventas reportadas del año < 5 % de los activos.
    # Sin hecho de ventas no se etiqueta: puede ser un hueco de ingesta,
    # no una empresa preingresos.
    revenue_fact = by_key.get(("revenue", year))
    assets_fact = by_key.get(("total_assets", year))
    if (
        revenue_fact is not None and assets_fact is not None
        and assets_fact.value > 0
        and revenue_fact.value < 0.05 * assets_fact.value
    ):
        out["context"] = "early_revenue"
        out["altman"]["context"] = "early_revenue"
        out["notice"] = (
            f"{out['notice']} Empresa aún sin ingresos relevantes: estas "
            "notas castigan las pérdidas y las reservas negativas propias "
            "de esta etapa aunque tenga caja; míralas junto a su caja, su "
            "deuda y su financiación, no como una probabilidad de quiebra."
        )
    used: list[HealthFact] = []

    def v(metric: str, offset: int = 0) -> float:
        f = by_key.get((metric, year - offset))
        if f is None:
            raise MissingInput(f"{metric}:FY{year-offset}")
        # Reject mixed currencies and shifted reporting calendars, not just years.
        expected_days = (current_end - f.period_end).days
        if not 330 * offset <= expected_days <= 400 * offset:
            raise MissingInput("periodos no comparables")
        used.append(f)
        if len({x.unit.upper() for x in used}) > 1:
            raise MissingInput("divisas no comparables")
        return f.value

    def ratio(numerator: float, denominator: float) -> float:
        if denominator <= 0:
            raise MissingInput("denominador no positivo")
        return numerator / denominator

    def roa(offset: int = 0) -> float:
        return ratio(v("net_income", offset), v("total_assets", offset + 1))

    def leverage(offset: int = 0) -> float:
        return ratio(v("long_term_debt", offset),
                     (v("total_assets", offset) + v("total_assets", offset + 1)) / 2)

    # Redacción en llano (ficha ASTS): cada señal dice qué mira y qué suma
    # el punto, sin notación (t)/(t-1) ni siglas. La fórmula exacta sigue
    # en la evidencia enlazada y en el método Piotroski.
    specs = [
        ("roa", "Gana dinero con lo que tiene", "Suma 1 punto si el beneficio neto del año es positivo para el tamaño de sus activos", lambda: roa() > 0),
        ("cfo", "Su actividad genera caja", "Suma 1 punto si el flujo de caja operativo del año es positivo", lambda: ratio(v("operating_cash_flow"), v("total_assets", 1)) > 0),
        ("delta_roa", "Gana más que el año anterior", "Suma 1 punto si el beneficio sobre activos mejora frente al año anterior", lambda: roa() > roa(1)),
        ("accrual", "La caja respalda el beneficio", "Suma 1 punto si entra más caja operativa que beneficio declarado (beneficio de calidad, no solo contable)", lambda: ratio(v("operating_cash_flow"), v("total_assets", 1)) > roa()),
        ("leverage", "Debe menos a largo plazo", "Suma 1 punto si la deuda a largo plazo pesa menos sobre sus activos que el año anterior", lambda: leverage() < leverage(1)),
        ("liquidity", "Puede pagar lo inmediato con más holgura", "Suma 1 punto si lo que tiene a corto plazo cubre mejor lo que debe a corto plazo que el año anterior", lambda: ratio(v("current_assets"), v("current_liabilities")) > ratio(v("current_assets", 1), v("current_liabilities", 1))),
        ("issuance", "No ha emitido acciones nuevas", "Suma 1 punto si no emitió acciones ordinarias en el año (dato explícito del informe; emitir diluye al accionista)", lambda: v("common_stock_issued") == 0),
        ("margin", "Su margen bruto mejora", "Suma 1 punto si de cada euro vendido le queda más beneficio bruto que el año anterior", lambda: ratio(v("gross_profit"), v("revenue")) > ratio(v("gross_profit", 1), v("revenue", 1))),
        ("turnover", "Vende más con lo que tiene", "Suma 1 punto si las ventas por cada euro de activos mejoran frente al año anterior", lambda: ratio(v("revenue"), v("total_assets", 1)) > ratio(v("revenue", 1), v("total_assets", 2))),
    ]
    signals = out["piotroski"]["signals"]
    for key, label, formula, evaluate in specs:
        used = []
        missing = None
        try:
            passed = bool(evaluate())
        except MissingInput as exc:
            passed, missing = None, str(exc)
        signals.append({"id": key, "label": label, "formula": formula,
                        "point": int(passed) if passed is not None else None,
                        "missing_input": missing,
                        "evidence": [f.evidence() for f in dict.fromkeys(used)]})
    evaluated = sum(s["point"] is not None for s in signals)
    out["piotroski"]["evaluated"] = evaluated
    # Un input que falta NO bloquea el resto (regla de Nico, 2026-11-03, tras
    # PLTR 6/9 y AMZN 7/9 mostrados como «No evaluable»): se publica la
    # puntuacion parcial con sus huecos señalados (``partial=True`` +
    # ``missing_input`` por señal), nunca como un F-score completo. Solo un
    # ejercicio sin ningun punto evaluable queda «No evaluable».
    if evaluated == 9:
        out["piotroski"]["score"] = sum(s["point"] for s in signals)
        out["piotroski"]["partial"] = False
        out["status"] = "ok"
    elif evaluated > 0:
        out["piotroski"]["score"] = sum(s["point"] for s in signals if s["point"] is not None)
        out["status"] = "partial"
        out["reason"] = f"F-score parcial: {evaluated}/9 puntos con datos"
    else:
        out["reason"] = "Ningún punto verificable con los datos disponibles"
    used = []
    try:
        assets = v("total_assets")
        x1 = ratio(v("current_assets") - v("current_liabilities"), assets)
        x2 = ratio(v("retained_earnings"), assets)
        # EBIT is not operating income: include non-operating pre-tax earnings.
        x3 = ratio(v("income_before_tax") + v("interest_expense"), assets)
        x4 = ratio(v("total_equity"), v("total_liabilities"))
        # Razones que desbordan a infinito no son un Z-score computable:
        # queda "not_evaluable" con motivo, nunca inf.
        if not all(isfinite(x) for x in (x1, x2, x3, x4)):
            raise MissingInput("razones fuera de rango computable")
        z = 6.56 * x1 + 3.26 * x2 + 6.72 * x3 + 1.05 * x4
        if not isfinite(z):
            raise MissingInput("razones fuera de rango computable")
        out["altman"].update({"status": "ok", "score": round(z, 4),
            "formula": "6,56 × Fondo de maniobra/Activos + 3,26 × Reservas/Activos + 6,72 × EBIT/Activos + 1,05 × Patrimonio neto contable/Pasivos",
            "evidence": [f.evidence() for f in dict.fromkeys(used)]})
    except MissingInput as exc:
        out["altman"]["reason"] = str(exc)
    return out
