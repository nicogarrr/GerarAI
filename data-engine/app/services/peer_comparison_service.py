import math
import re
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select, tuple_
from sqlalchemy.orm import Session

from app.core.sql_chunks import sql_in_chunks
from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact, PeerRelationship
from app.models.entities import InstrumentReference
from app.services.bank_sector import BANK_PEER_METRICS, is_bank_company
from app.services.cross_sectional_scoring import robust_z
from app.services.metric_calculation_service import METRIC_DEFINITIONS, MetricCalculationService, MetricResult
from app.services.research_quality import peer_benchmark_quality
from app.services.shared_public_fundamentals import (
    companies_with_own_rows,
    public_financial_fact_filter,
    select_donor_tenants_for_facts_batch,
    shared_public_facts,
)
from app.valuation.currency import resolve_fx

DEFAULT_PEER_METRICS = [
    "gross_margin",
    "operating_margin",
    "net_margin",
    "fcf_margin",
    "roe",
    "roa",
    "roic",
    "fcf_conversion",
    "net_debt_to_ebitda",
]


def _decimal_string(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


MIN_PEER_SAMPLE = 3

# Selección automática (sin ``PeerRelationship`` curadas). Un candidato solo
# entra en el grupo si comparte INDUSTRIA (la clasificación más fina de la
# ficha) o, si no, el SECTOR y al menos ``PEER_MIN_EXTRA_FACTORS_WITH_SECTOR``
# factores reales más: etiquetas de negocio compartidas (``factor_tags``) o un
# tamaño parecido (capitalización en USD dentro de ``PEER_SIZE_BAND_MAX_RATIO``
# veces). Divisa, bolsa o país no cuentan como similitud: casi todo el
# universo cotiza en EE. UU. en USD, y con eso bastaba para que un comercio
# electrónico chino tuviera de comparables a minoristas y hoteles de EE. UU.
# Una cotización extranjera o un ADR puede tomar pares de cualquier región,
# pero solo de su misma industria. Con menos de ``MIN_PEER_SAMPLE`` válidos
# el contraste por múltiplos no se publica (``NO_SAME_INDUSTRY_PEERS_REASON``).
PEER_ELIGIBILITY_RULE = "PEER_ELIGIBILITY_V1"
PEER_MIN_EXTRA_FACTORS_WITH_SECTOR = 1
PEER_SIZE_BAND_MAX_RATIO = Decimal("3")
# Factores que describen el NEGOCIO. Solo estos bastan junto al sector: un
# tamaño parecido no hace comparable a un operador de satélites con una
# discográfica (los dos son «Communication Services»); el tamaño solo ordena.
PEER_BUSINESS_FACTORS = ("factor_tags",)
# Puntuación de tamaño en escala logarítmica: 1 a igual capitalización y 0 a
# 10^PEER_SIZE_SCORE_LOG10_SPAN veces. Con la escala lineal anterior (0 a
# partir de 10x) un gigante empataba con todas las microcaps de su industria
# y el orden lo decidía el ticker.
PEER_SIZE_SCORE_LOG10_SPAN = 3.0
NO_SAME_INDUSTRY_PEERS_REASON = "sin comparables de la misma industria"

# --- Familias de negocio dentro de etiquetas gruesas (UBER, dic-2026) ---
# FinanceDatabase clasifica a UBER, GRAB y a los ferrocarriles (UNP, CSX...)
# bajo el grupo «Road & Rail»: la igualdad de esa etiqueta NO es misma
# industria, es un grupo GICS que mezcla plataformas de movilidad/delivery
# con operadores ferroviarios de carga. Sin esta puerta salían
# ferrocarriles como comparables de UBER y GRAB (el par real) quedaba
# diluido. Regla: familia conocida incompatible excluye aunque coincidan
# industria/sector/referencia; misma familia ride-hailing/delivery
# habilita aunque las etiquetas difieran (GRAB puede venir como
# internet/consumo según la fuente).
_COARSE_INDUSTRY_LABELS = frozenset({"road & rail", "road and rail", "transportation"})
_RIDE_DELIVERY_TICKERS = frozenset({
    "UBER", "LYFT", "GRAB", "DASH", "CART",
})
_RAIL_TICKERS = frozenset({
    "UNP", "CSX", "NSC", "CP", "CNI", "CNR.TO",
})
_RIDE_DELIVERY_WORDS = (
    "ride-hailing", "ride hailing", "ridehailing", "mobility platform",
    "food delivery", "delivery platform", "gig economy", "rideshare",
    "ride-share", "passenger ground", "movilidad", "reparto a domicilio",
)
_RAIL_WORDS = ("railroad", "railway", "ferrocarril", "rail transport", "freight rail")


def _business_family(company: Any) -> str | None:
    """``ride_delivery`` / ``rail`` si la ficha lo declara; None si no consta.

    Se mira ticker conocido, industria, tipo de empresa y etiquetas de
    negocio. El nombre no basta («Union Pacific» no dice rail y «Grab»
    no dice delivery): sin declaración, familia desconocida.
    """
    ticker = str(getattr(company, "ticker", "") or "").strip().upper()
    if ticker in _RIDE_DELIVERY_TICKERS:
        return "ride_delivery"
    if ticker in _RAIL_TICKERS:
        return "rail"
    haystack = " ".join(
        str(getattr(company, field, "") or "").casefold()
        for field in ("industry", "company_type", "valuation_model")
    ) + " " + " ".join(_business_tags(company)) if hasattr(company, "factor_tags") else ""
    if any(word in haystack for word in _RAIL_WORDS):
        return "rail"
    if any(word in haystack for word in _RIDE_DELIVERY_WORDS):
        return "ride_delivery"
    return None


def _family_conflict(target: Any, candidate: Any) -> bool:
    mine, theirs = _business_family(target), _business_family(candidate)
    return mine is not None and theirs is not None and mine != theirs

MEGACAP_THRESHOLD_USD = Decimal("50000000000")
MEGACAP_MIN_PEER_RATIO = Decimal("50")
_PRE_REVENUE_TYPES = frozenset({"pre_revenue", "mining_pre_revenue", "biotech_pre_revenue"})
_UNKNOWN_LABELS = frozenset({"", "unknown", "n/a", "na", "none", "other"})


def _is_pre_revenue(company: Any) -> bool:
    ctype = str(getattr(company, "company_type", "") or "").strip().lower()
    vmodel = str(getattr(company, "valuation_model", "") or "").strip().lower()
    tags = {str(tag).strip().lower() for tag in (getattr(company, "factor_tags", None) or [])}
    return ctype in _PRE_REVENUE_TYPES or vmodel == "pre_revenue" or "pre_revenue" in tags


def _label(value: str | None) -> str | None:
    text = " ".join((value or "").split()).casefold()
    return None if text in _UNKNOWN_LABELS else text


def _business_tags(company: Company) -> set[str]:
    """Etiquetas de negocio; ``adr``/``adr:N`` describe la cotización, no el negocio."""
    tags: set[str] = set()
    for tag in company.factor_tags or []:
        text = str(tag).strip().casefold()
        if text and text != "adr" and not text.startswith("adr:"):
            tags.add(text)
    return tags


_NAME_SUFFIXES = frozenset({
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited",
    "plc", "sa", "ag", "nv", "se", "spa", "holdings", "holding", "group", "class",
    "a", "b", "c", "the",
})
_LABEL_STOPWORDS = frozenset({"and", "&", "of", "the", "other"})


def _issuer_keys(company: Company) -> set[str]:
    """Emisor: el CIK de la SEC y el nombre sin sufijos societarios ni clase.

    Las clases de acción de un mismo emisor (GOOG/GOOGL, BF.A/BF.B) comparten
    CIK o nombre; a veces solo una de las dos fichas tiene el CIK.
    """
    keys: set[str] = set()
    cik = (company.cik or "").strip().lstrip("0")
    if cik:
        keys.add(f"cik:{cik}")
    words = [
        word
        for word in re.sub(r"[^0-9a-z]+", " ", (company.name or "").casefold()).split()
        if word not in _NAME_SUFFIXES
    ]
    if words:
        keys.add("name:" + " ".join(words))
    return keys


def _same_issuer(target: Company, candidate: Company) -> bool:
    return bool(_issuer_keys(target) & _issuer_keys(candidate))


def _label_words(value: str | None) -> frozenset[str]:
    label = _label(value)
    if label is None:
        return frozenset()
    return frozenset(
        word for word in re.sub(r"[^0-9a-z&]+", " ", label).split() if word not in _LABEL_STOPWORDS
    )


def _industry_match(target: Company, candidate: Company) -> str | None:
    """``industry`` si coinciden; ``industry_keywords`` si las palabras de una
    están todas en la otra («Utilities» ⊂ «Electric Utilities», «Software» ⊂
    «Data analytics software»): dos taxonomías llaman distinto a lo mismo."""
    industry = _label(target.industry)
    other = _label(candidate.industry)
    if industry is None or other is None:
        return None
    if industry == other:
        return "industry"
    mine, theirs = _label_words(target.industry), _label_words(candidate.industry)
    if mine and theirs and (mine <= theirs or theirs <= mine):
        return "industry_keywords"
    return None


def _is_foreign_issuer(company: Company) -> bool:
    """ADR (marca o ratio conocido) o ficha en una bolsa conocida fuera de EE. UU."""
    from app.services.company_identity_verification import is_foreign_listing
    from app.valuation.engines.base import adr_ratio

    tags = {str(tag).strip().casefold() for tag in (company.factor_tags or [])}
    if "adr" in tags or any(tag.startswith("adr:") for tag in tags):
        return True
    if is_foreign_listing(company.exchange):
        return True
    try:
        return adr_ratio(company) is not None
    except Exception:
        return False


def peer_eligibility(
    target: Company,
    candidate: Company,
    target_market_cap: Decimal | None,
    candidate_market_cap: Decimal | None,
    *,
    target_is_foreign: bool | None = None,
) -> str | None:
    """Por qué el candidato puede ser comparable (``industry``,
    ``sector+factor_tags``, ``sector+size_band``...) o None si no puede."""
    if _family_conflict(target, candidate):
        return None
    if _business_family(target) == "ride_delivery" and _business_family(candidate) == "ride_delivery":
        return "business_family:ride_delivery"
    industry_match = _industry_match(target, candidate)
    if industry_match is not None and _label(target.industry) not in _COARSE_INDUSTRY_LABELS:
        return industry_match
    foreign = _is_foreign_issuer(target) if target_is_foreign is None else target_is_foreign
    if foreign:
        return None
    sector = _label(target.sector)
    if sector is None or _label(candidate.sector) != sector:
        return None
    extras: list[str] = []
    if _business_tags(target) & _business_tags(candidate):
        extras.append("factor_tags")
    if (
        target_market_cap is not None
        and candidate_market_cap is not None
        and target_market_cap > 0
        and candidate_market_cap > 0
        and max(target_market_cap, candidate_market_cap)
        / min(target_market_cap, candidate_market_cap)
        <= PEER_SIZE_BAND_MAX_RATIO
    ):
        extras.append("size_band")
    business = [factor for factor in extras if factor in PEER_BUSINESS_FACTORS]
    if len(business) < PEER_MIN_EXTRA_FACTORS_WITH_SECTOR:
        return None
    return "sector+" + "+".join(extras)

def _candidate_possible(
    target: Company,
    candidate: Any,
    *,
    target_is_foreign: bool,
    target_ref: tuple[str | None, str | None] | None,
    candidate_ref: tuple[str | None, str | None] | None,
) -> bool:
    """Prefiltro barato y CONSERVADOR: True si el candidato puede llegar a
    puntuar (por industria, por sector o por el eje de referencia). Solo
    descarta imposibles; la elegibilidad exacta (con market cap y ficha
    completa) y el mismo emisor se deciden después sobre los hidratados."""
    if _business_family(target) == "ride_delivery" and _business_family(candidate) == "ride_delivery":
        return True
    if _industry_match(target, candidate) is not None:
        return True
    if not target_is_foreign:
        sector = _label(target.sector)
        if sector is not None and _label(candidate.sector) == sector:
            return True
    if target_ref and candidate_ref:
        target_ref_industry = _label(target_ref[1])
        if target_ref_industry is not None and target_ref_industry == _label(candidate_ref[1]):
            return True
    return False


# Valores que significan «sin clasificar»: una coincidencia entre vacíos no es
# evidencia de negocio (tenant 5, 4-nov-2026: el 100 % del universo era stub y
# BFIT.AS salía con la A de la lista alfabética — A3M, ACS, ACX, AENA... — por
# «mismo company_type/valuation_model» vacíos compartidos).
_UNKNOWN_TOKENS = frozenset({"", "unknown", "unassigned", "none", "n/a"})


def _known(value: object) -> bool:
    """El valor clasifica de verdad (no es un placeholder de «sin clasificar»)."""
    return str(value or "").strip().lower() not in _UNKNOWN_TOKENS


def _reference_taxonomy(db: Session, tickers: list[str]) -> dict[str, tuple[str | None, str | None]]:
    """(sector, industria) de la referencia de instrumentos (FinanceDatabase), por ticker.

    Segunda taxonomía independiente de la del enriquecimiento: una sola fuente
    equivocada (o grosera) no decide sola. Una query para TODO el universo de
    candidatos; sin tabla (DB anterior a 0047) o sin filas, eje inerte.
    """
    wanted = sorted({str(t or "").strip().upper() for t in tickers if str(t or "").strip()})
    if not wanted:
        return {}
    try:
        rows = db.scalars(
            select(InstrumentReference).where(InstrumentReference.ticker_normalized.in_(wanted))
        ).all()
    except Exception:
        return {}
    return {row.ticker_normalized: (row.sector, row.industry) for row in rows}


class PeerComparisonService:
    def __init__(self) -> None:
        self.metric_service = MetricCalculationService()

    def compare(
        self,
        db: Session,
        company: Company,
        limit: int = 8,
        metrics: list[str] | None = None,
        refresh: bool = False,
    ) -> dict:
        # Comparables bancarios (auditoría 2026-12-14, SAN): pedir a un
        # banco margen bruto/FCF/ROIC/deuda-EBITDA vaciaba la tabla; sin
        # métricas explícitas un banco se compara por ROE/ROA/margen neto.
        default_metrics = BANK_PEER_METRICS if metrics is None and is_bank_company(company) else DEFAULT_PEER_METRICS
        metric_names = [metric for metric in (metrics or default_metrics) if metric in METRIC_DEFINITIONS]
        peers, basis, selection_trace = self._find_peers(db, company, limit)
        participants = [company, *peers]
        # Write/refresh retains its existing per-company transaction lifecycle.
        with nullcontext() if refresh else self.metric_service.prefetched_companies(
            db, participants, allow_shared_public=True
        ):
            rows = [self._company_row(db, participant, metric_names, participant.id == company.id, refresh) for participant in participants]

        # F26: un comparable sin ninguna metrica calculada (status ok) no es
        # muestra. peer_count solo cuenta los que aportan dato; el resto se
        # lista aparte para que la ausencia sea visible, nunca un 0.
        peer_rows = [row for row in rows if not row["is_target"]]
        with_data = [row for row in peer_rows if self._has_data(row)]
        without_data = [row["ticker"] for row in peer_rows if not self._has_data(row)]
        return {
            "ticker": company.ticker,
            "basis": basis,
            "selection_trace": selection_trace,
            "peer_count": len(with_data),
            "peer_count_selected": len(peers),
            "peers_without_data": without_data,
            "min_peer_sample": MIN_PEER_SAMPLE,
            "metrics": metric_names,
            "benchmarks": self._benchmarks(rows, metric_names),
            "companies": rows,
        }

    def _find_peers(
        self, db: Session, company: Company, limit: int
    ) -> tuple[list[Company], str, dict]:
        manual_rows = list(
            db.scalars(
                select(PeerRelationship)
                .where(
                    PeerRelationship.company_id == company.id,
                    PeerRelationship.selected.is_(True),
                )
                .order_by(desc(PeerRelationship.score))
            ).all()
        )
        manual_ids = [row.peer_company_id for row in manual_rows]
        manual_companies = (
            {
                peer.id: peer
                for peer in db.scalars(
                    select(Company).where(Company.id.in_(manual_ids))
                ).all()
            }
            if manual_ids
            else {}
        )
        selected: list[Company] = [
            manual_companies[peer_id]
            for peer_id in manual_ids
            if peer_id in manual_companies
            and not _family_conflict(company, manual_companies[peer_id])
        ][:limit]
        selected_ids = {peer.id for peer in selected} | {company.id}

        target_is_foreign = _is_foreign_issuer(company)
        # Prefiltro ligero: solo las columnas que deciden si un candidato
        # PUEDE entrar (industria, sector o eje de referencia), sin hidratar
        # la fila completa del universo en cada petición. La elegibilidad
        # exacta (con market cap), el mismo emisor y la puntuación se rehacen
        # abajo sobre los hidratados, así el resultado es idéntico.
        light_rows = db.execute(
            select(Company.id, Company.ticker, Company.industry, Company.sector).where(
                Company.id != company.id
            )
        ).all()
        # Eje de referencia (FinanceDatabase): una query para todo el universo.
        ref_taxonomy = _reference_taxonomy(db, [company.ticker, *(row.ticker for row in light_rows)])
        target_ref = ref_taxonomy.get(str(company.ticker or "").strip().upper())
        keep_ids = [
            row.id
            for row in light_rows
            if row.id not in selected_ids
            and _candidate_possible(
                company,
                row,
                target_is_foreign=target_is_foreign,
                target_ref=target_ref,
                candidate_ref=ref_taxonomy.get(str(row.ticker or "").strip().upper()),
            )
        ]
        candidates = [
            hydrated
            for chunk in sql_in_chunks(keep_ids)
            for hydrated in db.scalars(select(Company).where(Company.id.in_(chunk))).all()
        ]
        # Una sola query de market cap para el target y los candidatos que
        # superan el prefiltro (antes: una por compañía del universo; después:
        # el universo entero en el IN — maestro + stubs + importaciones IBKR).
        market_caps = self._latest_market_caps_usd(db, [company.id, *keep_ids])
        target_market_cap = market_caps.get(company.id)
        target_pre_revenue = _is_pre_revenue(company)
        scored: list[tuple[float, Company, list[str], dict]] = []
        eligibility_by_id: dict[int, str] = {}
        for candidate in candidates:
            if candidate.id in selected_ids:
                continue
            if _is_pre_revenue(candidate) != target_pre_revenue:
                continue
            eligibility = peer_eligibility(
                company,
                candidate,
                target_market_cap,
                market_caps.get(candidate.id),
                target_is_foreign=target_is_foreign,
            )
            candidate_ref = ref_taxonomy.get(str(candidate.ticker or "").strip().upper())
            if eligibility is None and target_ref and candidate_ref and not _family_conflict(company, candidate):
                target_ref_industry = _label(target_ref[1])
                if (
                    target_ref_industry is not None
                    and target_ref_industry == _label(candidate_ref[1])
                    and target_ref_industry not in _COARSE_INDUSTRY_LABELS
                ):
                    eligibility = "reference_industry"
            if eligibility is None:
                continue
            if _same_issuer(company, candidate):
                # Otra clase de acción del mismo emisor (GOOG/GOOGL, BF.A/BF.B):
                # es la misma empresa, no un comparable.
                continue
            eligibility_by_id[candidate.id] = eligibility
            score, rationale, dimensions = self._peer_score(
                db,
                company,
                candidate,
                target_market_cap,
                candidate_market_cap=market_caps.get(candidate.id),
                target_ref=target_ref,
                candidate_ref=ref_taxonomy.get(str(candidate.ticker or "").strip().upper()),
            )
            if score <= 0:
                continue
            scored.append((score, candidate, rationale, dimensions))
        # Primero los de la misma industria; los que entran por sector y un
        # factor solo completan el grupo. Dentro de cada nivel manda la
        # puntuación. Varias clases del mismo emisor cuentan una vez.
        scored.sort(
            key=lambda item: (
                not str(eligibility_by_id.get(item[1].id) or "").startswith("industry"),
                -item[0],
                item[1].ticker,
            )
        )
        seen_issuers: set[str] = set()
        unique_scored: list[tuple[float, Company, list[str], dict]] = []
        for item in scored:
            issuer = _issuer_keys(item[1])
            if issuer & seen_issuers:
                continue
            seen_issuers |= issuer
            unique_scored.append(item)
        scored = unique_scored
        if target_market_cap is not None and target_market_cap >= MEGACAP_THRESHOLD_USD:
            min_peer_cap = target_market_cap / MEGACAP_MIN_PEER_RATIO
            large_scored = [
                item
                for item in scored
                if (cap := market_caps.get(item[1].id)) is not None and cap >= min_peer_cap
            ]
            if len(large_scored) >= MIN_PEER_SAMPLE:
                scored = large_scored
        selected.extend(
            candidate
            for _, candidate, _, _ in scored[: max(0, limit - len(selected))]
        )
        selected_ids = {peer.id for peer in selected}
        trace_rows = [
            {
                "ticker": candidate.ticker,
                "score": round(score, 4),
                "selected": candidate.id in selected_ids,
                "rationale": rationale,
                "dimensions": dimensions,
                "eligibility": eligibility_by_id.get(candidate.id),
            }
            for score, candidate, rationale, dimensions in scored
        ]
        for row in manual_rows:
            peer = manual_companies.get(row.peer_company_id)
            if peer:
                trace_rows.insert(
                    0,
                    {
                        "ticker": peer.ticker,
                        "score": float(row.score),
                        "selected": True,
                        "rationale": row.rationale or ["manual peer override"],
                        "dimensions": row.selection_trace or {},
                    },
                )
        basis = (
            "manual_then_multifactor"
            if manual_rows
            else "multifactor_business_model_stage_size"
        )
        eligible_count = len(scored)
        insufficient_reason = (
            NO_SAME_INDUSTRY_PEERS_REASON
            if not manual_rows and eligible_count < MIN_PEER_SAMPLE
            else None
        )
        return selected, basis, {
            "method": "PEER_SELECTION_V2",
            "eligibility_rule": {
                "rule": PEER_ELIGIBILITY_RULE,
                "requires": "industry, or sector + business factor",
                "min_extra_factors_with_sector": PEER_MIN_EXTRA_FACTORS_WITH_SECTOR,
                "extra_factors": ["factor_tags", "size_band"],
                "business_factors": list(PEER_BUSINESS_FACTORS),
                "size_band_max_ratio": str(PEER_SIZE_BAND_MAX_RATIO),
                "foreign_or_adr_target_requires_industry": True,
                "target_is_foreign": target_is_foreign,
            },
            "eligible_count": eligible_count,
            "insufficient_reason": insufficient_reason,
            "target_market_cap": (
                str(target_market_cap) if target_market_cap is not None else None
            ),
            "candidates": trace_rows,
        }

    def _peer_score(
        self,
        db: Session,
        target: Company,
        candidate: Company,
        target_market_cap: Decimal | None,
        *,
        candidate_market_cap: Decimal | None = None,
        target_ref: tuple[str | None, str | None] | None = None,
        candidate_ref: tuple[str | None, str | None] | None = None,
    ) -> tuple[float, list[str], dict]:
        score = 0.0
        rationale: list[str] = []
        dimensions: dict[str, float] = {}
        same_industry = _known(target.industry) and _known(candidate.industry) and candidate.industry == target.industry
        same_sector = _known(target.sector) and _known(candidate.sector) and candidate.sector == target.sector
        industry_conflict = _known(target.industry) and _known(candidate.industry) and candidate.industry != target.industry
        sector_conflict = _known(target.sector) and _known(candidate.sector) and candidate.sector != target.sector
        if _family_conflict(target, candidate):
            dimensions["excluded"] = 1.0
            return 0.0, ["excluded: incompatible business family (ride-hailing/delivery vs rail)"], dimensions
        t_ref = target_ref or (None, None)
        c_ref = candidate_ref or (None, None)
        ref_same_industry = _known(t_ref[1]) and _known(c_ref[1]) and t_ref[1] == c_ref[1]
        ref_same_sector = _known(t_ref[0]) and _known(c_ref[0]) and t_ref[0] == c_ref[0]
        ref_industry_conflict = _known(t_ref[1]) and _known(c_ref[1]) and t_ref[1] != c_ref[1]
        ref_sector_conflict = _known(t_ref[0]) and _known(c_ref[0]) and t_ref[0] != c_ref[0]
        # Puerta de negocio conocido incompatible: una constructora (industria y
        # sector conocidos, distintos) nunca es comparable de un gimnasio, por
        # mucha divisa/plaza/tamaño que comparta. Misma industria o mismo sector
        # conocido sí deja pasar (CHTR-CMCSA: industria distinta, sector común).
        # La referencia (FinanceDatabase) manda sobre la etiqueta del
        # enriquecimiento cuando declara la MISMA industria para ambos (rescata
        # pares reales bajo etiquetas groseras) y veta cuando declara conflicto
        # que la etiqueta principal no ve (universo stub con referencia).
        same_ride_family = (
            _business_family(target) == "ride_delivery"
            and _business_family(candidate) == "ride_delivery"
        )
        if not same_ride_family and (
            (industry_conflict and not same_sector and not ref_same_industry) or (
                sector_conflict and not same_industry and not ref_same_industry
            )
        ):
            dimensions["excluded"] = 1.0
            return 0.0, ["excluded: known industry/sector mismatch"], dimensions
        if not same_ride_family and (
            (ref_industry_conflict and not (same_sector or ref_same_sector or same_industry)) or (
                ref_sector_conflict and not (same_industry or ref_same_industry or same_sector)
            )
        ):
            dimensions["excluded"] = 1.0
            return 0.0, ["excluded: reference industry/sector mismatch"], dimensions
        same_company_type = (
            _known(target.company_type) and _known(candidate.company_type)
            and candidate.company_type == target.company_type
        )
        if same_industry:
            score += 0.30
            dimensions["industry"] = 1.0
            rationale.append("same industry")
        elif same_sector:
            score += 0.14
            dimensions["sector"] = 1.0
            rationale.append("same sector")
        if same_company_type:
            score += 0.16
            dimensions["business_model"] = 1.0
            rationale.append("same company type")
        if ref_same_industry:
            score += 0.15
            dimensions["reference_industry"] = 1.0
            rationale.append("same reference industry (financedatabase)")
        elif ref_same_sector:
            score += 0.07
            dimensions["reference_sector"] = 1.0
            rationale.append("same reference sector (financedatabase)")
        if (
            _known(target.valuation_model) and _known(candidate.valuation_model)
            and candidate.valuation_model == target.valuation_model
        ):
            score += 0.10
            dimensions["capital_profile"] = 1.0
            rationale.append("same valuation/capital profile")
        # Solo etiquetas de negocio: «adr» describe la cotización, no el
        # negocio (misma regla que la elegibilidad, _business_tags).
        target_tags = _business_tags(target)
        candidate_tags = _business_tags(candidate)
        tag_union = target_tags | candidate_tags
        tag_similarity = (
            len(target_tags & candidate_tags) / len(tag_union)
            if tag_union
            else 0
        )
        score += 0.20 * tag_similarity
        dimensions["factor_tags"] = round(tag_similarity, 4)
        if tag_similarity:
            rationale.append(
                f"shared factors: {', '.join(sorted(target_tags & candidate_tags))}"
            )
        # Divisa y bolsa NO puntúan: la regla de elegibilidad ya declara
        # que no cuentan como similitud de negocio; premiarlas aquí
        # reordenaba el grupo hacia la misma plaza sin ser comparables.

        if (
            target_market_cap is not None
            and target_market_cap > 0
            and candidate_market_cap is not None
            and candidate_market_cap > 0
        ):
            ratio = max(target_market_cap, candidate_market_cap) / min(
                target_market_cap, candidate_market_cap
            )
            size_score = max(
                0.0, 1.0 - math.log10(float(ratio)) / PEER_SIZE_SCORE_LOG10_SPAN
            )
            score += 0.17 * size_score
            dimensions["market_cap"] = round(size_score, 4)
            rationale.append(f"market-cap ratio {float(ratio):.2f}x")
        # Sin al menos una evidencia de negocio conocida (industria, sector,
        # tipo conocido o tags compartidos), divisa/plaza/tamaño solos NO
        # forman cohorte: mejor «sin comparables» (muestra insuficiente, N/D)
        # que una cohorte fabricada por orden alfabético.
        if same_ride_family:
            score += 0.30
            dimensions["business_family"] = 1.0
            rationale.append("same business family (ride-hailing/delivery)")
        if not (
            same_industry or same_sector or same_company_type or same_ride_family
            or ref_same_industry or ref_same_sector or dimensions.get("factor_tags")
        ):
            dimensions["excluded"] = 1.0
            return 0.0, ["excluded: no known business evidence in common"], dimensions
        return score, rationale, dimensions

    def _latest_market_caps_usd(
        self, db: Session, company_ids: list[int]
    ) -> dict[int, Decimal]:
        """Ultimo market cap por compania pasado a USD para comparar tamaños.

        Cada hecho guarda su divisa (Finnhub en USD, el derivado en la de la
        empresa: JPY, EUR, GBX...). Comparar los valores tal cual ponia a
        Toyota (45 billones de JPY) 150 veces por encima de una empresa de
        300.000 M USD. Sin tipo de cambio valido, sin market cap (N/D).
        """
        today = date.today()
        rates: dict[str, Decimal | None] = {}
        out: dict[int, Decimal] = {}
        for fact in self._latest_market_cap_facts(db, company_ids):
            company_id, value = fact.company_id, fact.value
            code = _cap_currency(fact.unit)
            if not code:
                out[company_id] = value  # sin divisa: comportamiento previo
                continue
            if code not in rates:
                fx = resolve_fx(db, code, "USD", today)
                rates[code] = None if fx is None else Decimal(str(fx.rate))
            rate = rates[code]
            if rate is not None:
                out[company_id] = value * rate
        return out

    def _latest_market_caps(
        self, db: Session, company_ids: list[int]
    ) -> dict[int, Decimal]:
        """Ultimo market cap por compania (valor tal cual, ver ``_latest_market_cap_facts``)."""
        return {fact.company_id: fact.value for fact in self._latest_market_cap_facts(db, company_ids)}

    def _latest_market_cap_facts(
        self, db: Session, company_ids: list[int]
    ) -> list[FinancialFact]:
        """Capitalización canónica por compañía (A21, datos-coherencia).

        Antes ordenaba por ``fiscal_year/created_at``: un hecho reportado
        viejo reingerido hoy ganaba al derivado fresco y la banda de tamaño
        de pares usaba otra cap que ficha/watchlist/screener/Cerebro para
        la misma empresa. Ahora la selección es la canónica compartida
        (``select_canonical_cap_fact``, como el screener real en lote):
        reportado primero por periodo, reportado >30 días cede ante
        derivado más reciente. Se leen las filas de cap del lote (pocas
        por compañía) y se elige en memoria, sin N+1.
        """
        if not company_ids:
            return []
        from app.services.derived_market_cap_service import select_canonical_cap_fact

        def canonical(rows: list[FinancialFact]) -> list[FinancialFact]:
            by_company: dict[int, list[FinancialFact]] = {}
            for row in rows:
                by_company.setdefault(int(row.company_id), []).append(row)
            chosen = [select_canonical_cap_fact(group) for group in by_company.values()]
            return [fact for fact in chosen if fact is not None]

        facts: list[FinancialFact] = []
        for chunk in sql_in_chunks(set(company_ids)):
            facts.extend(canonical(list(db.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id.in_(chunk),
                    FinancialFact.metric == "market_cap",
                    *tenant_filters(db, FinancialFact),
                )
            ).all())))
        tenant_id = db.info.get("tenant_id")
        if tenant_id is not None:
            found_cids = {int(fact.company_id) for fact in facts}
            missing_cids = [int(cid) for cid in set(company_ids) if int(cid) not in found_cids]
            if missing_cids:
                own_cids = companies_with_own_rows(db, FinancialFact, missing_cids)
                truly_missing = [cid for cid in missing_cids if cid not in own_cids]
                donor_map = select_donor_tenants_for_facts_batch(
                    db, truly_missing, current_tenant_id=tenant_id
                )
                for chunk_pairs in sql_in_chunks(list(donor_map.items())):
                    facts.extend(canonical(list(db.scalars(
                        select(FinancialFact)
                        .where(
                            tuple_(FinancialFact.company_id, FinancialFact.tenant_id).in_(
                                chunk_pairs
                            ),
                            FinancialFact.metric == "market_cap",
                            public_financial_fact_filter(),
                        )
                        .execution_options(include_all_tenants=True)
                    ).all())))
        return facts

    def _latest_market_cap(
        self, db: Session, company_id: int
    ) -> Decimal | None:
        # Misma selección canónica que el lote (A21), no fiscal_year/created_at.
        from app.services.derived_market_cap_service import select_canonical_cap_fact

        rows = list(db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company_id,
                FinancialFact.metric == "market_cap",
            )
        ).all())
        fact = select_canonical_cap_fact(rows)
        if fact is None:
            shared = shared_public_facts(db, company_id, metric="market_cap")
            fact = select_canonical_cap_fact(shared)
        return fact.value if fact else None

    def _company_row(
        self,
        db: Session,
        company: Company,
        metric_names: list[str],
        is_target: bool,
        refresh: bool,
    ) -> dict:
        results = {
            result.metric: result
            for result in self.metric_service.calculate_all(db, company, persist=refresh)
            if result.metric in metric_names
        }
        return {
            "ticker": company.ticker,
            "name": company.name,
            "sector": company.sector,
            "industry": company.industry,
            "is_target": is_target,
            "metrics": {metric: self._metric_payload(results.get(metric)) for metric in metric_names},
        }

    def _metric_payload(self, result: MetricResult | None) -> dict:
        if result is None:
            return {
                "value": None,
                "status": "unavailable",
                "unit": "unknown",
                "period": "unknown",
                "confidence": "0.00",
                "source_fact_ids": [],
                "atypical": None,
            }
        # F153: la etiqueta de atipico y la traza viajan con el valor - un
        # margen real del 200% no puede presentarse como benchmark normal
        # sin advertencia ni numerador/denominador verificables.
        trace = result.calculation_trace or {}
        return {
            "value": _decimal_string(result.value),
            "status": result.status,
            "unit": result.unit,
            "period": result.period,
            "confidence": _decimal_string(result.confidence),
            "source_fact_ids": result.source_fact_ids,
            "atypical": trace.get("atypical"),
            "numerator": _decimal_string(result.numerator),
            "denominator": _decimal_string(result.denominator),
            "calculation_trace": trace,
        }

    @staticmethod
    def _has_data(row: dict) -> bool:
        return any(
            payload["status"] == "ok" and payload["value"] is not None
            for payload in row["metrics"].values()
        )

    def _benchmarks(self, rows: list[dict], metric_names: list[str]) -> dict:
        target = next((row for row in rows if row["is_target"]), None)
        benchmarks = {}
        for metric in metric_names:
            # F153: un valor atipico (etiquetado por el motor de metricas)
            # queda visible con su etiqueta pero NO entra en la
            # mediana/promedio - un margen real del 200% no distorsiona el
            # benchmark ni se presenta como lectura normal.
            peer_ok = [
                (row["ticker"], Decimal(payload["value"]), payload.get("atypical"), payload.get("period"))
                for row in rows
                if not row["is_target"]
                for payload in [row["metrics"][metric]]
                if payload["status"] == "ok" and payload["value"] is not None
            ]
            peer_values = [value for _, value, atypical, _ in peer_ok if not atypical]
            peer_periods = [period for _, _, atypical, period in peer_ok if not atypical]
            excluded_atypical = [
                {"ticker": ticker, "value": _decimal_string(value), "atypical": atypical}
                for ticker, value, atypical, _ in peer_ok
                if atypical
            ]
            target_payload = target["metrics"][metric] if target else None
            target_value = (
                Decimal(target_payload["value"])
                if target_payload and target_payload["status"] == "ok" and target_payload["value"] is not None
                else None
            )
            # F26: con n<3 una mediana es un unico comparable disfrazado de
            # estadistico. Se omite; el valor del target sigue visible.
            insufficient = len(peer_values) < MIN_PEER_SAMPLE
            peer_median = None if insufficient else self._median(peer_values)
            # P9 comparador pro: direccion declarada y z robusto orientado
            # (positivo = mejor que el par mediano en la direccion buena).
            _direction = (
                "lower" if metric in {"net_debt_to_ebitda", "debt_to_equity", "pe_ratio", "ev_to_ebitda"}
                else "higher"
            )
            _z = (
                robust_z(float(target_value), [float(v) for v in peer_values])
                if target_value is not None and not insufficient
                else None
            )
            benchmarks[metric] = {
                "direction": _direction,
                "target_robust_z_directional": (
                    round(_z if _direction == "higher" else -_z, 4) if _z is not None else None
                ),
                "peer_median": _decimal_string(peer_median),
                "peer_average": None
                if insufficient
                else _decimal_string(sum(peer_values) / len(peer_values)),
                "peer_sample_size": len(peer_values),
                "insufficient_sample": insufficient,
                "note": f"muestra insuficiente (n<{MIN_PEER_SAMPLE})" if insufficient else None,
                "excluded_atypical": excluded_atypical,
                "target_value": _decimal_string(target_value),
                "target_atypical": (target_payload or {}).get("atypical"),
                "target_vs_peer_median": _decimal_string(target_value - peer_median)
                if target_value is not None and peer_median is not None
                else None,
                # Calidad del benchmark: dispersión (cuartiles/IQR),
                # percentil del objetivo y alineación de ejercicios.
                # Aditivo: la mediana y su semántica no cambian.
                **peer_benchmark_quality(
                    peer_values,
                    target_value,
                    peer_periods=peer_periods,
                    target_period=(target_payload or {}).get("period"),
                    min_sample=MIN_PEER_SAMPLE,
                ),
            }
        return benchmarks

    def _median(self, values: list[Decimal]) -> Decimal | None:
        if not values:
            return None
        sorted_values = sorted(values)
        midpoint = len(sorted_values) // 2
        if len(sorted_values) % 2:
            return sorted_values[midpoint]
        return (sorted_values[midpoint - 1] + sorted_values[midpoint]) / Decimal("2")


def _cap_currency(unit: str | None) -> str:
    """«USD», «iso4217:JPY», «GBX» -> codigo de divisa (sin perder la subunidad)."""
    text = (unit or "").strip()
    if text.lower().startswith("iso4217:"):
        text = text[len("iso4217:"):]
    return text.split("/", 1)[0].strip()
