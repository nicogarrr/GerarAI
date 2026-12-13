"""Valuation engine registry — resolve company.valuation_model to an engine."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import object_session

from app.models import Company
from app.services.company_types import is_holding_company_type
from app.valuation.engines.base import ValuationContext, ValuationEngine, insufficient_from_context
from app.valuation.engines.commodity import CommodityCycleEngine
from app.valuation.engines.holding_company import HoldingCompanyEngine
from app.valuation.engines.pre_revenue import PreRevenueScenarioEngine
from app.valuation.engines.scenario_engine import ScenarioValuationEngine
from app.valuation.engines.sector_specific import (
    BankValuationEngine,
    InsurerValuationEngine,
    ReitValuationEngine,
)
from app.valuation.engines.sotp_engine import SOTPEngine
from app.valuation.engines.standard_dcf import StandardDCFEngine


class CapitalMarketsNDEngine(ValuationEngine):
    """«Capital Markets» sin clasificar: N/D declarado, nunca un DCF de caja.

    La referencia financedatabase no distingue broker de gestora (JEF y APO
    llevan la misma etiqueta) y un modelo dudoso es peor que sin tesis
    (decision 7-dic-2026). Cualquier ruta que resuelva este motor —barrido,
    generacion manual de watchlist o worker— publica el mismo N/D con motivo.
    Solo los tickers con motor propio (PENDING_GENERAL_RULE: KKR/BN/CGEO.L
    holding, HASI bank) se salvan, y salen antes en classification_engine_key.
    """

    key = "nd_capital_markets"

    def value(self, context: ValuationContext) -> dict:
        return insufficient_from_context(
            context,
            missing=["capital_markets_classification"],
            reason=(
                "Mercados de capital sin clasificar (broker o gestora): la "
                "referencia del instrumento no los distingue y un modelo "
                "dudoso es peor que sin tesis. N/D declarado."
            ),
        )


VALUATION_ENGINES: dict[str, type[ValuationEngine]] = {
    "standard_dcf": StandardDCFEngine,
    "sotp": SOTPEngine,
    "pre_revenue": PreRevenueScenarioEngine,
    "holding_company": HoldingCompanyEngine,
    "commodity": CommodityCycleEngine,
    "bank": BankValuationEngine,
    "insurer": InsurerValuationEngine,
    "reit": ReitValuationEngine,
    "scenario": ScenarioValuationEngine,
    "nd_capital_markets": CapitalMarketsNDEngine,
}

# Motores que NUNCA producen una valoración (N/D declarado): no tienen casos
# en el dataset de evals porque no hay cifra que evaluar. El contrato de
# evals (test_valuation_engine_evals) cubre VALUATION_ENGINES - esto.
NON_VALUING_ENGINES = frozenset({"nd_capital_markets"})


_REIT_RE = re.compile(r"\breits?\b|real estate investment trust", re.IGNORECASE)


def is_equity_reit_industry(industry: str | None) -> bool:
    """«REIT» como palabra (o «real estate investment trust»), sin hipotecarios."""
    value = (industry or "").lower()
    return bool(_REIT_RE.search(value)) and "mortgage" not in value


def reference_industry(company: Company) -> str | None:
    """Industria de la referencia del instrumento (financedatabase), o None.

    Solo con una empresa ligada a una sesión (los dobles de test no la
    tienen) y solo si la divisa coincide: el mismo símbolo en otra bolsa es
    otro instrumento. Se guarda en la instancia para no repetir la consulta
    en cada llamada del mismo cálculo.
    """
    # vars() de un objeto con __slots__/mappingproxy no admite escritura:
    # sin dict mutable no hay cache en la instancia, pero se lee igual.
    try:
        raw_vars = vars(company)
    except TypeError:
        raw_vars = {}
    instance_dict: dict[str, Any] | None = raw_vars if isinstance(raw_vars, dict) else None
    if "_engine_reference_industry" in raw_vars:
        return raw_vars["_engine_reference_industry"]
    industry: str | None = None
    try:
        db = object_session(company)
    except Exception:
        db = None
    ticker = getattr(company, "ticker", None)
    if db is not None and ticker:
        from app.services.instrument_reference import get_by_ticker

        # Sin autoflush: resolver el motor no debe volcar cambios pendientes
        # de quien llama (p. ej. a mitad de una ingesta).
        with db.no_autoflush:
            row = get_by_ticker(db, ticker)
        if row is not None and row.industry:
            ref_currency = (row.currency or "").upper()
            own_currency = (getattr(company, "currency", None) or "").upper()
            if not ref_currency or not own_currency or ref_currency == own_currency:
                industry = row.industry
        if instance_dict is not None:
            instance_dict["_engine_reference_industry"] = industry
    return industry


# Métodos que el modelo declarado (company.valuation_model, p. ej.
# «sotp+asset_management_multiple») puede nombrar como principal (su primer
# componente) y los motores que los implementan. Un método fuera de esta tabla
# sin motor propio corre el que resuelve resolve_engine_key y queda dicho. El
# orden importa: gana el primer marcador contenido en el método, así
# «speculative_scenario_model» sigue en pre_revenue y solo la familia de
# escenarios/capacidad/cartera de pedidos con ingresos va al motor scenario
# (TSLA «scenario_auto_energy_fsd», KRKNF «defense_backlog_scenario_model»,
# NBIS «capacity_capex_utilization_model»).
_DECLARED_METHOD_ENGINES: tuple[tuple[str, frozenset[str]], ...] = (
    ("sotp", frozenset({"sotp", "holding_company"})),
    ("commodity", frozenset({"commodity"})),
    ("probability_weighted_scenarios", frozenset({"pre_revenue"})),
    ("speculative", frozenset({"pre_revenue"})),
    # NAV aproximado: el de una minera es el del motor de materias primas.
    ("nav_rough", frozenset({"pre_revenue", "commodity"})),
    ("bank", frozenset({"bank"})),
    ("insur", frozenset({"insurer"})),
    ("reit", frozenset({"reit"})),
    ("scenario", frozenset({"scenario"})),
    ("capacity", frozenset({"scenario"})),
    ("backlog", frozenset({"scenario"})),
    ("dcf", frozenset({"standard_dcf"})),
)
_UNDECLARED_MODELS = frozenset({"", "unassigned"})


def declared_method(company: Company) -> str:
    """Método principal declarado: el primer componente antes de «+»."""
    declared = (getattr(company, "valuation_model", None) or "").strip().lower()
    return declared.split("+", 1)[0].strip()


def declared_method_engines(method: str) -> frozenset[str] | None:
    """Motores que implementan el método declarado, o None si ninguno."""
    return next(
        (allowed for marker, allowed in _DECLARED_METHOD_ENGINES if marker in method),
        None,
    )


# La ruta de escenarios solo sustituye a estos motores: un banco, una
# aseguradora, un REIT, un holding o una minera siguen con el suyo aunque
# declaren escenarios (queda dicho como overridden_by_classification).
_SCENARIO_REPLACES = frozenset({"standard_dcf", "pre_revenue"})


# Residuo sin regla general todavía (ver classification_engine_key): gestoras
# alternativas y holdings de inversión por ticker. El barrido de tesis lee este
# mapa para NO declarar N/D a quien tiene motor propio.
PENDING_GENERAL_RULE = {
    "KKR": "holding_company",  # gestora alternativa: AUM/NAV, no FCF genérico
    "BN": "holding_company",  # Brookfield: holding + gestora
    # Georgia Capital: entidad de inversión NIIF 10 (NAV = patrimonio).
    # Un DCF sobre su flujo de explotación (-5,8 M GEL) no tiene sentido.
    "CGEO.L": "holding_company",
    # HASI: financiera de infraestructuras (prestamista especializado);
    # su ref «Payments & Specialty Finance» no puede tener regla global
    # (movería a V/MA), así que va por ticker como KKR/BN/CGEO.L.
    "HASI": "bank",
}


def resolve_engine_key(company: Company) -> str:
    """Motor que corre: la familia de escenarios declarada o la clasificación."""
    key = classification_engine_key(company)
    company_type = (getattr(company, "company_type", None) or "").lower()
    if (
        key in _SCENARIO_REPLACES
        and declared_method_engines(declared_method(company)) == frozenset({"scenario"})
        and "pre_revenue" not in company_type
    ):
        return "scenario"
    return key


def classification_engine_key(company: Company) -> str:
    """Motor por clasificación (tipo, etiquetas, industria), sin la ruta de escenarios.

    Es también el respaldo del motor de escenarios cuando le faltan entradas.
    """
    model = (company.valuation_model or "").lower()
    tags = set(company.factor_tags or [])
    company_type = (company.company_type or "").lower()
    is_holding = is_holding_company_type(company_type)

    if (
        "sotp" in model
        or "sotp" in tags
        or is_holding
    ):
        if is_holding:
            return "holding_company"
        return "sotp"
    if "commodity" in model or "commodities" in tags or "mining" in company_type or "uranium" in company_type:
        return "commodity"
    if (
        "pre_fcf" in tags
        or "speculative" in tags
        or "pre_revenue" in company_type
        or "speculative" in model
        or "nav_rough" in model
        or "probability_weighted_scenarios" in model
    ):
        return "pre_revenue"
    if "bank" in company_type or model.startswith("bank"):
        return "bank"
    if "insurer" in company_type or "insurance" in company_type:
        return "insurer"
    # Las altas por watchlist/enriquecimiento dejan company_type en
    # "research_candidate" y la clasificacion real solo vive en el industry del
    # proveedor. Un FCFF DCF sobre una aseguradora no tiene sentido (el flujo
    # operativo incluye float de reservas), asi que el motor correcto es el
    # insurer, que se niega declarando combined_ratio/roe/g si no estan.
    industry = (getattr(company, "industry", None) or "").lower()
    if "insurance" in industry and "broker" not in industry:
        return "insurer"
    # Lo mismo para bancos («Banks - Regional», «Banks», «Banking»): el flujo
    # operativo de un banco mueve depósitos y créditos, no es caja libre, y un
    # FCFF DCF sobre él inventa cifras (SAN, 3-nov-2026: 232 € frente a 10 €
    # de precio, con un margen FCF «normalizado» del 44 %). El marco de la
    # empresa ya lo trata como banco (company_framework); el motor tiene que
    # ser el mismo. Si al motor bank le faltan datos, valuation_service pasa
    # al respaldo orientativo por múltiplos (no publicable) o deja N/D, nunca
    # un DCF de caja libre.
    if "bank" in industry:
        return "bank"
    # REIT hipotecario por industria propia («REIT - Mortgage»): su activo
    # son préstamos, no inmuebles con NOI: se valora como un prestamista
    # (decisión 7-dic-2026), nunca con un DCF de caja libre.
    if "reit" in industry and "mortgage" in industry:
        return "bank"
    # REITs de renta por industria: la de la ficha (FMP/Yahoo «REIT -
    # Residential», GICS «... (REITs)») o, cuando esa es la taxonomía gruesa
    # de Finnhub («Real Estate», la que hay en prod para CPT, O, PLD), la de
    # la referencia del instrumento («Residential REITs»). Un FCFF DCF sobre
    # un REIT ignora que reparte casi todo su beneficio y se valora por NAV
    # (NOI / cap rate); si al motor reit le faltan datos, valuation_service
    # pasa al respaldo orientativo por múltiplos o deja N/D. Los REITs
    # hipotecarios no van aquí: su activo son préstamos, no inmuebles con NOI.
    if is_equity_reit_industry(industry) or is_equity_reit_industry(
        reference_industry(company)
    ):
        return "reit"
    # La referencia del instrumento (financedatabase) distingue lo que la
    # ficha gruesa no puede: los research_candidate llegan con industry
    # «Unknown» y caían en el DCF de caja (47 bloqueados medidos en prod,
    # 7-dic-2026). Prestamistas (bancos, consumer lending, mortgage finance,
    # REITs hipotecarios) van al motor bank; aseguradoras al insurer
    # (brokers excluidos, como en la regla propia). «Capital Markets» va al
    # motor N/D declarado (la ref no distingue gestora de broker y un modelo
    # dudoso es peor que un N/D, decisión 7-dic-2026): solo KKR/BN/CGEO.L
    # mantienen holding por ticker (precedente). Va DESPUÉS de las reglas de industria
    # propia para no mover a V/MA/CME, que ya clasifican arriba;
    # «Payments & Specialty Finance» sin regla global por eso mismo.
    ref = (reference_industry(company) or "").lower()
    if ref in {"banks", "consumer lending", "mortgage finance", "mortgage reits"}:
        return "bank"
    if "insurance" in ref and "broker" not in ref:
        return "insurer"
    # Residuo sin regla general todavía: gestoras alternativas y holdings de
    # inversión. Su industria en los perfiles guardados es la misma que la de
    # bolsas, brokers o pagos («Financial Services» / «Capital Markets»), así
    # que una regla por industria movería también a V, MA o CME. Se quedan
    # aquí hasta que exista una señal de datos (company_type clasificado o
    # NAV/AUM ingeridos). Aseguradoras (CB) y REITs (CPT) ya salen por reglas.
    ticker = (getattr(company, "ticker", "") or "").upper()
    if ticker in PENDING_GENERAL_RULE:
        return PENDING_GENERAL_RULE[ticker]
    # «Capital Markets» sin clasificar: N/D declarado en TODAS las rutas
    # (barrido, enqueue directo, watchlist manual, worker), no solo en el
    # barrido: antes caian en standard_dcf y un broker como JEF salia con un
    # DCF de caja inventado (decision 7-dic-2026).
    if ref == "capital markets":
        return "nd_capital_markets"
    if "reit" in company_type:
        return "reit"
    return "standard_dcf"




def declared_engine_fallback(
    company: Company, resolved_engine: str | None = None
) -> dict[str, str] | None:
    """Por qué el motor que corre no es el del modelo declarado, o None.

    TSLA (4-nov-2026): declarado «scenario_auto_energy_fsd», resuelto
    standard_dcf sin rastro; la traza y el modelo guardado decían el método
    declarado como si hubiera corrido. Motivos:
    - ``declared_method_without_engine``: ningún motor implementa el método
      principal declarado; corre el motor resuelto (respaldo).
    - ``overridden_by_classification``: el método tiene motor, pero el tipo o
      la industria de la empresa mandan a otro (p. ej. un DCF declarado sobre
      un banco va al motor bancario).
    """
    declared = (getattr(company, "valuation_model", None) or "").strip()
    if declared.lower() in _UNDECLARED_MODELS:
        return None
    method = declared_method(company)
    resolved = resolved_engine or resolve_engine_key(company)
    engines = declared_method_engines(method)
    if engines is None:
        reason = "declared_method_without_engine"
    elif resolved in engines:
        return None
    else:
        reason = "overridden_by_classification"
    return {
        "declared_model": declared,
        "declared_method": method,
        "resolved_engine": resolved,
        "reason": reason,
    }


def resolve(company: Company) -> ValuationEngine:
    key = resolve_engine_key(company)
    engine_cls = VALUATION_ENGINES.get(key, StandardDCFEngine)
    return engine_cls()


def list_engines() -> list[str]:
    return sorted(VALUATION_ENGINES.keys())
