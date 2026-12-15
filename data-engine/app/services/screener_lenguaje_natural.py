"""Screening en lenguaje natural, determinista y sin LLM.

Convierte frases como «bancos en euros con ROIC mayor del 12 % y PER menor
de 15» en filtros estructurados y los ejecuta sobre el maestro de empresas
y, si hay cuenta autorizada, sobre las metricas calculadas de ese tenant.

Honestidad de datos: una empresa sin la metrica pedida no entra en el
resultado ni se le inventa el valor; se cuenta aparte como excluida sin
dato. Los porcentajes se comparan contra la fraccion (0,12) cuando el valor
guardado es una fraccion y contra el porcentaje (12) cuando ya viene en
tanto por ciento, porque ambas convenciones conviven en las metricas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import CalculatedMetric, Company, FinancialFact, MarketPrice

# Sinonimos de sector/industria (es/en) -> terminos a buscar en sector e
# industria del maestro, que viene en ingles de los proveedores.
_SECTOR_SYNONYMS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("banco", "bancos", "banca", "bank", "banks", "financiero", "financieras", "financial"),
     ("financ", "bank", "banca")),
    (("tecnologia", "tecnologicas", "technology", "tech", "software", "semiconductores", "semiconductors"),
     ("technology", "software", "semiconductor")),
    (("salud", "health", "farma", "farmaceuticas", "pharma", "biotech", "biotecnologia"),
     ("health", "pharma", "biotech")),
    (("energia", "energy", "petroleo", "oil", "gas natural"),
     ("energy", "oil", "gas")),
    (("consumo", "consumer", "retail", "minoristas"),
     ("consumer", "retail")),
    (("industria", "industriales", "industrial", "manufactura"),
     ("industrial", "manufacturing")),
    (("telecom", "telecomunicaciones", "comunicacion", "communication", "medios", "media"),
     ("communication", "telecom", "media")),
    (("inmobiliario", "inmobiliarias", "real estate", "reit", "reits"),
     ("real estate", "reit")),
    (("materiales", "materials", "mineria", "mining", "mineras"),
     ("materials", "mining", "metals")),
    (("utilities", "servicios publicos", "electricas", "electricidad"),
     ("utilities", "electric")),
    (("seguros", "aseguradoras", "insurance"),
     ("insurance", "seguros")),
    (("alimentacion", "food", "bebidas", "beverages"),
     ("food", "beverage")),
    (("transporte", "transport", "aerolineas", "airlines", "logistica"),
     ("transport", "airline", "logistics")),
    (("defensa", "defense", "aeroespacial", "aerospace"),
     ("defense", "aerospace")),
)

_EXCHANGE_SYNONYMS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("nasdaq",), ("nasdaq",)),
    (("nyse", "nueva york", "new york"), ("nyse", "new york")),
    (("bme", "bolsa espanola", "madrid", "ibex", "espana", "espanolas", "spanish"),
     ("bme", "madrid", "bolsa")),
    (("xetra", "frankfurt", "alemania", "alemanas", "german"), ("xetra", "frankfurt", "german")),
    (("londres", "london", "lse", "reino unido"), ("london", "lse")),
    (("paris", "euronext", "francia", "francesas"), ("euronext", "paris")),
    (("milan", "italia", "italianas"), ("milan", "borsa italiana")),
    (("amsterdam", "holanda", "holandesas"), ("amsterdam", "euronext")),
    (("suiza", "suizas", "six swiss"), ("six", "swiss")),
    (("toronto", "canada", "canadienses", "tsx"), ("toronto", "tsx")),
    (("hong kong", "hkex"), ("hong kong", "hkex")),
    (("tokio", "tokyo", "japon", "japonesas"), ("tokyo", "japan")),
)

_CURRENCY_SYNONYMS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("euros", "euro", "eur", "€"), "EUR"),
    (("dolares", "dolar", "usd", "$"), "USD"),
    (("libras", "libra", "gbp", "£"), "GBP"),
    (("francos", "chf"), "CHF"),
    (("yenes", "jpy"), "JPY"),
)

# Alias en lenguaje natural -> clave de metrica calculada/fact.
_METRIC_ALIASES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("roic", "retorno sobre el capital invertido", "rentabilidad del capital invertido"), "roic"),
    (("roe", "rentabilidad financiera", "retorno sobre fondos propios"), "roe"),
    (("roa", "rentabilidad sobre activos"), "roa"),
    (("per", "p/e", "precio beneficio", "precio sobre beneficio", "price earnings"), "pe_ratio"),
    (("ev/ebitda", "ev ebitda"), "ev_ebitda"),
    (("margen neto", "net margin"), "net_margin"),
    (("margen bruto", "gross margin"), "gross_margin"),
    (("margen operativo", "operating margin"), "operating_margin"),
    (("margen ebitda", "ebitda margin"), "ebitda_margin"),
    (("deuda sobre fondos propios", "deuda/equity", "debt to equity", "apalancamiento"),
     "debt_to_equity"),
    (("fcf yield", "rentabilidad del flujo libre", "flujo de caja libre sobre precio"), "fcf_yield"),
    (("rentabilidad por dividendo", "dividend yield", "yield del dividendo"), "dividend_yield"),
    (("crecimiento de ingresos", "crecimiento de ventas", "revenue growth"), "revenue_growth"),
    (("crecimiento del eps", "crecimiento del bpa", "eps growth"), "eps_growth"),
    (("precio sobre ventas", "price to sales", "p/s"), "price_to_sales"),
    (("precio sobre valor contable", "price to book", "p/b"), "price_to_book"),
    (("ratio corriente", "current ratio", "liquidez corriente"), "current_ratio"),
    (("cobertura de intereses", "interest coverage"), "interest_coverage"),
)

_GREATER = (
    r"(?:mayor(?:es)?\s+(?:que|de|del)|mas\s+(?:que|de|del)|superior(?:es)?\s+a|"
    r"al\s+menos|como\s+minimo|minimo\s+de|por\s+encima\s+de|>=|>)"
)
_LESS = (
    r"(?:menor(?:es)?\s+(?:que|de|del)|menos\s+(?:que|de|del)|inferior(?:es)?\s+a|"
    r"como\s+maximo|maximo\s+de|por\s+debajo\s+de|<=|<)"
)
_NUMBER = r"(-?\d+(?:[.,]\d+)?)"


@dataclass
class MetricFilter:
    metric: str
    operator: str  # ">" | "<" | ">=" | "<="
    value: float
    percent: bool = False

    def as_dict(self) -> dict:
        return {
            "metric": self.metric,
            "operator": self.operator,
            "value": self.value,
            "percent": self.percent,
        }


@dataclass
class NaturalScreen:
    sector_terms: list[str] = field(default_factory=list)
    exchange_terms: list[str] = field(default_factory=list)
    currency: str | None = None
    price_min: float | None = None
    price_max: float | None = None
    metric_filters: list[MetricFilter] = field(default_factory=list)
    limit: int = 20
    understood: list[str] = field(default_factory=list)

    @property
    def has_filters(self) -> bool:
        return bool(
            self.sector_terms or self.exchange_terms or self.currency
            or self.price_min is not None or self.price_max is not None
            or self.metric_filters
        )

    def as_dict(self) -> dict:
        return {
            "sector_terms": self.sector_terms,
            "exchange_terms": self.exchange_terms,
            "currency": self.currency,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "metric_filters": [f.as_dict() for f in self.metric_filters],
            "limit": self.limit,
            "understood": self.understood,
        }


def _normalize(text: str) -> str:
    lowered = (text or "").lower()
    return "".join(
        char for char in unicodedata.normalize("NFD", lowered)
        if unicodedata.category(char) != "Mn"
    )


def _number(raw: str) -> float:
    return float(raw.replace(",", "."))


def parse_natural_screen(text: str) -> NaturalScreen:
    """Frase -> filtros. Lo no entendido no se inventa: queda fuera."""
    normalized = _normalize(text)
    screen = NaturalScreen()

    for words, terms in _SECTOR_SYNONYMS:
        if any(re.search(rf"\b{re.escape(word)}\b", normalized) for word in words):
            for term in terms:
                if term not in screen.sector_terms:
                    screen.sector_terms.append(term)
            screen.understood.append(f"sector/industria: {', '.join(terms)}")
    for words, terms in _EXCHANGE_SYNONYMS:
        if any(re.search(rf"\b{re.escape(word)}\b", normalized) for word in words):
            for term in terms:
                if term not in screen.exchange_terms:
                    screen.exchange_terms.append(term)
            screen.understood.append(f"bolsa: {', '.join(terms)}")
    for words, currency in _CURRENCY_SYNONYMS:
        # La divisa solo cuenta si habla de cotizar/en euros, no de un importe
        # suelto («con 1000 euros para invertir» no filtra por divisa).
        if any(
            re.search(
                rf"(?:en|de|cotiz\w*\s+en|divisa)\s+{re.escape(word)}\b"
                rf"|\b{re.escape(word)}\b\s*(?:de\s+precio|por\s+accion)",
                normalized,
            )
            for word in words if word.isalpha()
        ):
            screen.currency = currency
            screen.understood.append(f"divisa: {currency}")
            break

    # Precio: «precio menor de 10», «cotiza por debajo de 10 euros»,
    # «entre 5 y 20 euros de precio».
    between = re.search(
        rf"(?:precio|cotiz\w*|vale|cuesta)[^0-9]{{0,30}}entre\s+{_NUMBER}\s+y\s+{_NUMBER}",
        normalized,
    )
    if between:
        low, high = sorted((_number(between.group(1)), _number(between.group(2))))
        screen.price_min, screen.price_max = low, high
        screen.understood.append(f"precio entre {low} y {high}")
    else:
        for pattern, is_min in (
            (rf"(?:precio|cotiz\w*|vale|cuesta)[^0-9]{{0,30}}{_GREATER}\s*{_NUMBER}", True),
            (rf"(?:precio|cotiz\w*|vale|cuesta)[^0-9]{{0,30}}{_LESS}\s*{_NUMBER}", False),
        ):
            match = re.search(pattern, normalized)
            if match:
                value = _number(match.group(1))
                if is_min:
                    screen.price_min = value
                else:
                    screen.price_max = value
                screen.understood.append(
                    f"precio {'mayor' if is_min else 'menor'} que {value}"
                )

    for aliases, metric in _METRIC_ALIASES:
        for alias in aliases:
            pattern = (
                rf"\b{re.escape(alias)}\b[^0-9<>]{{0,25}}"
                rf"(?P<op>{_GREATER}|{_LESS})\s*(?P<value>{_NUMBER})\s*(?P<pct>%|por\s+ciento)?"
            )
            match = re.search(pattern, normalized)
            if not match:
                continue
            op_text = match.group("op")
            operator = ">" if re.fullmatch(_GREATER, op_text) else "<"
            if ">=" in op_text or "al menos" in op_text or "minimo" in op_text:
                operator = ">="
            if "<=" in op_text or "maximo" in op_text:
                operator = "<="
            value = _number(match.group("value"))
            percent = bool(match.group("pct"))
            screen.metric_filters.append(
                MetricFilter(metric=metric, operator=operator, value=value, percent=percent)
            )
            screen.understood.append(
                f"{metric} {operator} {value}{'%' if percent else ''}"
            )
            break

    limit_match = re.search(
        r"\b(?:top|primeras?|primeros?|muestra(?:me)?|dame|lista(?:me)?)\s+(\d{1,3})\b",
        normalized,
    )
    if limit_match:
        screen.limit = max(1, min(50, int(limit_match.group(1))))
    return screen


_SCREENING_INTENT_RE = re.compile(
    r"\b(?:screener|screening|filtra(?:r|me)?|busca(?:r|me)?|"
    r"muestra(?:me)?|dame|quiero|empresas\s+(?:con|de|que|en)|"
    r"que\s+empresas|listado\s+de\s+empresas|"
    r"acciones\s+(?:con|de|que)|valores\s+(?:con|de|que))\b"
)


_OTHER_DOMAIN_RE = re.compile(
    r"\b(?:noticias|tesis|cartera|alertas?|dividendos?|resultados|insiders?|"
    r"moat|foso|valoracion|catalizadores|watchlist|dca)\b"
)
_EXPLICIT_SCREEN_RE = re.compile(r"\b(?:screener|screening|filtra(?:r|me)?)\b")


def looks_like_screening(text: str) -> bool:
    """Intencion de screening + al menos un filtro entendido.

    Sin ambas cosas el Cerebro no secuestra la pregunta: «¿como va el sector
    bancario?» sigue su ruta normal. Y si la pregunta es de otro dominio
    («dame noticias de bancos») tampoco, salvo screening explicito.
    """
    normalized = _normalize(text)
    if _OTHER_DOMAIN_RE.search(normalized) and not _EXPLICIT_SCREEN_RE.search(normalized):
        return False
    return bool(_SCREENING_INTENT_RE.search(normalized)) and parse_natural_screen(text).has_filters


def _latest_closes(db: Session, company_ids: list[int]) -> dict[int, MarketPrice]:
    if not company_ids:
        return {}
    latest = (
        select(
            MarketPrice.company_id.label("company_id"),
            func.max(MarketPrice.date).label("max_date"),
        )
        .where(MarketPrice.company_id.in_(company_ids), MarketPrice.close > 0)
        .group_by(MarketPrice.company_id)
        .subquery()
    )
    rows = db.scalars(
        select(MarketPrice).join(
            latest,
            (MarketPrice.company_id == latest.c.company_id)
            & (MarketPrice.date == latest.c.max_date),
        )
    ).all()
    return {row.company_id: row for row in rows}


def _latest_metrics(
    db: Session, *, tenant_id: int, company_ids: list[int], metrics: list[str]
) -> dict[tuple[int, str], dict]:
    """Ultimo valor por (empresa, metrica): calculada primero, fact despues."""
    found: dict[tuple[int, str], dict] = {}
    if not company_ids or not metrics:
        return found
    calculated = db.scalars(
        select(CalculatedMetric)
        .where(
            CalculatedMetric.tenant_id == tenant_id,
            CalculatedMetric.company_id.in_(company_ids),
            CalculatedMetric.metric.in_(metrics),
            CalculatedMetric.value.is_not(None),
            CalculatedMetric.status == "ok",
        )
        .order_by(
            CalculatedMetric.fiscal_year.desc().nullslast(),
            CalculatedMetric.id.desc(),
        )
        .limit(5000)
    ).all()
    for row in calculated:
        key = (row.company_id, row.metric)
        if key not in found:
            found[key] = {
                "value": float(row.value),
                "unit": row.unit,
                "period": row.period,
                "source": "metrica calculada",
            }
    facts = db.scalars(
        select(FinancialFact)
        .where(
            FinancialFact.tenant_id == tenant_id,
            FinancialFact.company_id.in_(company_ids),
            FinancialFact.metric.in_(metrics),
        )
        .order_by(FinancialFact.fiscal_year.desc().nullslast(), FinancialFact.id.desc())
        .limit(5000)
    ).all()
    for row in facts:
        key = (row.company_id, row.metric)
        if key not in found:
            found[key] = {
                "value": float(row.value),
                "unit": row.unit,
                "period": row.period,
                "source": "dato financiero registrado",
            }
    return found


def _passes(value: float, metric_filter: MetricFilter) -> bool:
    threshold = metric_filter.value
    if metric_filter.percent and abs(value) <= 1.5:
        threshold = threshold / 100.0
    if metric_filter.operator == ">":
        return value > threshold
    if metric_filter.operator == ">=":
        return value >= threshold
    if metric_filter.operator == "<":
        return value < threshold
    return value <= threshold


def run_natural_screen(
    db: Session,
    screen: NaturalScreen,
    *,
    tenant_id: int | None,
    candidate_cap: int = 2000,
) -> dict:
    """Ejecuta el screening. Las metricas exigen cuenta (tenant) declarada."""
    if screen.metric_filters and tenant_id is None:
        raise ValueError(
            "Los filtros por metrica necesitan el permiso de cuenta activado "
            "en el servidor; sin el solo se puede filtrar por sector, bolsa, "
            "divisa y precio."
        )
    query = select(Company)
    if screen.sector_terms:
        query = query.where(or_(*[
            clause
            for term in screen.sector_terms
            for clause in (
                Company.sector.ilike(f"%{term}%"),
                Company.industry.ilike(f"%{term}%"),
            )
        ]))
    if screen.exchange_terms:
        query = query.where(or_(*[
            Company.exchange.ilike(f"%{term}%") for term in screen.exchange_terms
        ]))
    if screen.currency:
        query = query.where(Company.currency == screen.currency)
    companies = db.scalars(query.order_by(Company.ticker).limit(candidate_cap)).all()
    closes = _latest_closes(db, [company.id for company in companies])
    metrics = _latest_metrics(
        db,
        tenant_id=tenant_id,
        company_ids=[company.id for company in companies],
        metrics=[f.metric for f in screen.metric_filters],
    ) if screen.metric_filters and tenant_id is not None else {}

    results: list[dict] = []
    excluded_no_metric = 0
    for company in companies:
        close = closes.get(company.id)
        price = float(close.close) if close is not None else None
        if screen.price_min is not None and (price is None or price < screen.price_min):
            continue
        if screen.price_max is not None and (price is None or price > screen.price_max):
            continue
        metric_values: dict[str, dict] = {}
        passes = True
        for metric_filter in screen.metric_filters:
            entry = metrics.get((company.id, metric_filter.metric))
            if entry is None:
                excluded_no_metric += 1
                passes = False
                break
            metric_values[metric_filter.metric] = entry
            if not _passes(entry["value"], metric_filter):
                passes = False
                break
        if not passes:
            continue
        results.append({
            "ticker": company.ticker,
            "name": company.name,
            "exchange": company.exchange,
            "currency": company.currency,
            "sector": company.sector,
            "industry": company.industry,
            "price": price,
            "price_date": close.date.isoformat() if close is not None and close.date else None,
            "metrics": metric_values,
        })
        if len(results) >= screen.limit:
            break
    return {
        "filters": screen.as_dict(),
        "candidates": len(companies),
        "excluded_without_metric_data": excluded_no_metric,
        "count": len(results),
        "results": results,
        "note": (
            "Investigacion, no asesoramiento financiero. Precio = ultimo "
            "cierre registrado, con su fecha; sin metrica registrada la "
            "empresa queda fuera y se cuenta en excluded_without_metric_data."
        ),
    }
