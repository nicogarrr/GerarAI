"""Metricas de contexto del screener: valoracion, tesis y nivel DCA.

El motor de screener solo veia CalculatedMetric/FinancialFact. Estos nombres
conectan el screener con el resto de la app y se pueden usar en cualquier
criterio o formula de ranking:

- ``margen_seguridad``: margen de seguridad del motor de valoracion persistido
  (``ValuationModel`` mas reciente de la empresa; decimal, 0.25 = 25 %). Si la
  ultima valoracion es ``insufficient_data`` o no trae margen, falta el dato:
  no se reutiliza una valoracion anterior.
- ``tiene_tesis``: 1 si la empresa tiene alguna version de tesis con datos
  (cualquier estado salvo ``insufficient_data`` y ``rejected``), 0 si no.
- ``tesis_publicada``: 1 si tiene una tesis ``published``, 0 si no.
- ``nivel_dca``: nivel del motor DCA (4..1 compra, -1/-2 recorte) leido de
  ``dca_signal_states``. Degrada limpio: si la tabla no existe (el motor DCA
  aun no esta mergeado) o el ticker no tiene nivel, el dato FALTA (la empresa no
  casa y el screener lo lista en ``metrics_without_data``), nunca es un 0.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

import sqlalchemy as sa
from sqlalchemy import desc, inspect, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, MarketPrice, ThesisVersion, ValuationModel, ValuationOutput
from app.services.fair_value_service import resolve_fair_values
from app.services.price_units import price_in_currency
from app.valuation.currency import listing_currency
from app.valuation.margin_convention import MARGIN_OF_SAFETY_CONVENTION, margin_convention_known

logger = logging.getLogger(__name__)

MARGIN_OF_SAFETY = "margen_seguridad"
HAS_THESIS = "tiene_tesis"
PUBLISHED_THESIS = "tesis_publicada"
DCA_LEVEL = "nivel_dca"
CONTEXT_METRICS: tuple[str, ...] = (MARGIN_OF_SAFETY, HAS_THESIS, PUBLISHED_THESIS, DCA_LEVEL)

_NOT_A_THESIS = ("insufficient_data", "rejected")
_DCA_TABLE = "dca_signal_states"


def _observation_cls():
    # Import diferido: screener_service importa este modulo.
    from app.services.screener_service import Observation

    return Observation


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


# Cache por tenant de la lectura de margenes: resolverlos hidrata las tesis y
# valoraciones persistidas de TODO el universo (~95 s medidos en prod 5-dic,
# context_read de ScreenerService.run) y sus entradas solo cambian con la
# ingesta/revaloracion diaria. 15 min alineado con
# FAIR_VALUE_LIVE_CACHE_TTL_SECONDS. Asi una peticion de usuario (preset
# margen_seguridad) no dispara el refetch del universo en cada corrida.
_MARGIN_CACHE_TTL_SECONDS = 15 * 60
_margin_cache: dict[int | None, dict[str, Any]] = {}
_margin_cache_lock = threading.Lock()


def _margin_of_safety_cached(db: Session) -> dict[int, Any]:
    """Margenes por tenant con TTL + single-flight.

    La cache puede servir un margen de hace <=15 min (los inputs son
    persistidos y solo cambian con la ingesta/revaloracion diaria). En frio,
    UN solo hilo rehace el barrido del universo; los demas esperan su lock y
    reutilizan el resultado (sin esto, N peticiones simultaneas lanzaban N
    recalculos de ~95 s).
    """
    tenant_id = db.info.get("tenant_id")
    now = time.monotonic()
    with _margin_cache_lock:
        hit = _margin_cache.get(tenant_id)
        if hit is not None and hit["value"] is not None and now - hit["at"] < _MARGIN_CACHE_TTL_SECONDS:
            return {cid: obs for cid, obs in hit["value"].items()}
        if hit is None:
            hit = {"at": 0.0, "value": None, "lock": threading.Lock()}
            _margin_cache[tenant_id] = hit
        if len(_margin_cache) > 32:
            oldest = min((k for k, v in _margin_cache.items() if v["value"] is not None), key=lambda k: _margin_cache[k]["at"], default=None)
            if oldest is not None:
                _margin_cache.pop(oldest, None)
    with hit["lock"]:
        with _margin_cache_lock:
            entry = _margin_cache.get(tenant_id)
            if entry is not None and entry["value"] is not None and time.monotonic() - entry["at"] < _MARGIN_CACHE_TTL_SECONDS:
                return {cid: obs for cid, obs in entry["value"].items()}
        value = _margin_of_safety(db)
        with _margin_cache_lock:
            _margin_cache[tenant_id] = {"at": time.monotonic(), "value": value, "lock": hit["lock"]}
        return value


def _margin_of_safety(db: Session) -> dict[int, Any]:
    """Margen de seguridad canónico ``(V - P) / V`` por empresa (O(1) consultas).

    Usa el valor justo canónico de :func:`resolve_fair_values` (tesis publicada >
    motor final > tesis antigua > motor orientativo, con fallback compartido
    entre tenants y base ADR ``listed_share_values``) frente al último cierre
    positivo en ``MarketPrice``, respetando divisa y subunidades (GBp/GBP).
    Solo si no hay cierre en BD ni tesis ganadora, mantiene la lectura
    verificada del último ``ValuationModel`` propio del tenant.
    """
    Observation = _observation_cls()
    companies = list(db.scalars(select(Company)).all())
    if not companies:
        return {}

    readings = resolve_fair_values(db, companies)
    company_ids = [int(company.id) for company in companies]
    # Ultimo cierre positivo por empresa SIN ventana sobre toda la tabla:
    # subconsulta correlacionada LIMIT 1 por empresa, resuelta en prod con
    # sondas al indice unico uq_market_price_company_date (company_id, date).
    # La ventana row_number leia las ~8,6 M filas del universo en cada
    # corrida (EXPLAIN ANALYZE en prod 7-dic: 14,9 s, Incremental Sort +
    # WindowAgg, ~1,4 GB de spill a disco). Misma fila exacta: el UNIQUE
    # (company_id, date) hace el desempate id DESC inalcanzable.
    latest_price_id = (
        select(MarketPrice.id)
        .where(
            MarketPrice.company_id == Company.id,
            MarketPrice.close.is_not(None),
            MarketPrice.close > 0,
        )
        .order_by(desc(MarketPrice.date), desc(MarketPrice.id))
        .limit(1)
        .correlate(Company)
        .scalar_subquery()
    )
    latest_prices = {
        int(row.company_id): row
        for row in db.execute(
            select(
                Company.id.label("company_id"),
                MarketPrice.close,
                MarketPrice.quote_currency,
                MarketPrice.date,
            )
            .join(MarketPrice, MarketPrice.id == latest_price_id)
            .where(Company.id.in_(company_ids))
        ).all()
    }

    result: dict[int, Any] = {}
    fallback_company_ids: set[int] = set()
    for company in companies:
        company_id = int(company.id)
        reading = readings.get(company_id) or {}
        fair_val = _decimal(reading.get("value"))
        mp = latest_prices.get(company_id)
        if fair_val is not None and fair_val > 0 and mp is not None:
            target_ccy = reading.get("currency") or listing_currency(
                company.ticker, company.currency
            )
            price_major = price_in_currency(
                Decimal(str(mp.close)),
                quote_currency=mp.quote_currency,
                target_currency=target_ccy,
                company=company,
            )
            if price_major is None or price_major <= 0:
                continue
            # Misma banda 0,2x-5x que niveles (#8180) y recomendacion: un
            # valor justo a 26x el precio (PRM en prod, margen 96 %) no
            # corona el ranking del screener; el dato falta, no se recorta.
            # En Decimal: 2,4/12 en binario es 0,19999... y el borde
            # exacto 0,2x quedaria fuera con float.
            if not Decimal("0.2") <= fair_val / price_major <= Decimal("5"):
                continue
            mos = (fair_val - price_major) / fair_val
            confidence = Decimal("0.70") if reading.get("publishable") else Decimal("0.50")
            period = str(reading.get("as_of") or mp.date.isoformat())
            label = str(reading.get("label") or "valor justo")
            result[company_id] = Observation(
                mos,
                confidence,
                None,
                period,
                f"{label} vs cierre {mp.date.isoformat()}",
                [],
            )
        elif mp is None and reading.get("source") != "tesis":
            fallback_company_ids.add(company_id)

    if not fallback_company_ids:
        return result

    latest: dict[int, ValuationModel] = {}
    for model in db.scalars(
        select(ValuationModel)
        .where(
            *tenant_filters(db, ValuationModel),
            ValuationModel.company_id.in_(fallback_company_ids),
        )
        .order_by(ValuationModel.company_id, desc(ValuationModel.version))
    ).all():
        latest.setdefault(model.company_id, model)
    # Una sola consulta de outputs para todos los modelos: antes era una por
    # empresa (5 sentencias con 3 empresas, 22 con 20; ver
    # tests/test_screener_context_metrics.py::test_margin_of_safety_query_count_is_constant).
    # ORDER BY (modelo, id) da un orden de lectura estable por modelo; la
    # eleccion del margen se hace en memoria ("base" mas reciente primero,
    # ver el bucle de abajo).
    # quema_de_caja tiene margen None: no es candidata a margen de seguridad.
    candidates = {
        company_id: model
        for company_id, model in latest.items()
        if model.status not in ("insufficient_data", "quema_de_caja")
    }
    if not candidates:
        return result
    outputs_by_model: dict[int, list[ValuationOutput]] = {}
    for output in db.scalars(
        select(ValuationOutput)
        .where(
            *tenant_filters(db, ValuationOutput),
            ValuationOutput.valuation_model_id.in_([m.id for m in candidates.values()]),
        )
        .order_by(ValuationOutput.valuation_model_id, ValuationOutput.id)
    ).all():
        outputs_by_model.setdefault(output.valuation_model_id, []).append(output)
    for company_id, model in candidates.items():
        outputs = outputs_by_model.get(model.id, [])
        # Desempate determinista (decision de Nico, 8-nov-2026): dos outputs
        # "base" en un mismo modelo son un duplicado de datos, no algo que
        # decida en silencio el orden de la query. Entre "base" gana la
        # valoracion mas reciente (created_at DESC, id DESC) y se registra un
        # aviso por el duplicado; el resto de escenarios queda como fallback
        # en orden de insercion cuando ningun "base" trae margen usable.
        base_outputs = [row for row in outputs if row.scenario == "base"]
        if len(base_outputs) > 1:
            logger.warning(
                "margen_seguridad: modelo %s (empresa %s) tiene %d outputs 'base'; "
                "duplicado de datos, gana la valoracion mas reciente",
                model.id, company_id, len(base_outputs),
            )
        base_outputs.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        others = [row for row in outputs if row.scenario != "base"]
        value = None
        for output in [*base_outputs, *others]:
            payload = output.output_payload or {}
            if payload.get("adr_ratio") and not isinstance(payload.get("listed_share_values"), dict):
                continue
            trace = payload.get("trace") if isinstance(payload.get("trace"), dict) else {}
            if not _margin_candidate_accepted(
                payload.get("margin_of_safety"), trace.get("margin_of_safety_convention")
            ):
                continue
            value = _decimal(payload.get("margin_of_safety"))
            if value is not None:
                break
        if value is None:
            continue
        result[company_id] = Observation(
            value,
            Decimal("0.70"),
            model.updated_at or model.created_at,
            f"v{model.version}",
            f"motor de valoración v{model.version} ({model.status})",
            [model.id],
        )
    return result


def _thesis_flags(db: Session, company_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    Observation = _observation_cls()
    rows = db.execute(
        select(ThesisVersion.company_id, ThesisVersion.status, ThesisVersion.id).where(
            *tenant_filters(db, ThesisVersion)
        )
    ).all()
    has: dict[int, int] = {}
    published: dict[int, int] = {}
    for company_id, status, thesis_id in rows:
        if status not in _NOT_A_THESIS:
            has.setdefault(company_id, thesis_id)
        if status == "published":
            published.setdefault(company_id, thesis_id)
    result: dict[int, dict[str, Any]] = {}
    for company_id in company_ids:
        result[company_id] = {
            HAS_THESIS: Observation(
                Decimal(1 if company_id in has else 0), Decimal("1"), None, "actual",
                "tesis", [has[company_id]] if company_id in has else [],
            ),
            PUBLISHED_THESIS: Observation(
                Decimal(1 if company_id in published else 0), Decimal("1"), None, "actual",
                "tesis", [published[company_id]] if company_id in published else [],
            ),
        }
    return result


def dca_table_available(db: Session) -> bool:
    try:
        return inspect(db.get_bind()).has_table(_DCA_TABLE)
    except Exception:  # noqa: BLE001 - sin tabla legible = sin nivel DCA, nunca rompe el screener
        return False


def _dca_levels(db: Session, companies: list[Company]) -> dict[int, Any]:
    """Nivel DCA por empresa; {} si el motor DCA no esta desplegado."""
    if not dca_table_available(db):
        return {}
    Observation = _observation_cls()
    table = sa.table(
        _DCA_TABLE,
        sa.column("id"),
        sa.column("tenant_id"),
        sa.column("symbol"),
        sa.column("company_id"),
        sa.column("level"),
        sa.column("status"),
        sa.column("period"),
        sa.column("signal_date"),
    )
    statement = select(
        table.c.id, table.c.symbol, table.c.company_id, table.c.level,
        table.c.status, table.c.period, table.c.signal_date,
    )
    tenant_id = db.info.get("tenant_id")
    if tenant_id is not None:
        statement = statement.where(table.c.tenant_id == tenant_id)
    try:
        rows = db.execute(statement).all()
    except Exception:  # noqa: BLE001 - esquema distinto al esperado: se degrada a "sin nivel"
        return {}
    by_company = {row.company_id: row for row in rows if row.company_id is not None}
    by_symbol = {str(row.symbol).upper(): row for row in rows}
    result: dict[int, Any] = {}
    for company in companies:
        row = by_company.get(company.id) or by_symbol.get(company.ticker.upper())
        if row is None or row.level is None:
            continue
        # as_of=None: la fecha va en la fuente. Mezclar date/str con los
        # datetime de las metricas romperia el max() de latest_data_at.
        result[company.id] = Observation(
            Decimal(int(row.level)),
            Decimal("1"),
            None,
            str(row.period),
            f"motor DCA ({row.status}, cierre {row.signal_date})",
            [int(row.id)],
        )
    return result


def _any_dca_level(db: Session) -> bool:
    """Equivalente booleano de `_dca_levels` sin hidratar filas ni empresas.

    Mismo criterio de aceptacion: fila con tenant de sesion, `level` no nulo
    y match por company_id O por symbol (upper) con alguna empresa. Degrada a
    False si la tabla no existe o el esquema es distinto, igual que
    `_dca_levels` (que devuelve {}).

    Companies NO lleva tenant_id (es global, entities.py:279; el hook de
    tenancy solo filtra TenantOwnedMixin), asi que las EXISTS no llevan
    predicado de tenant: el aislamiento es el tenant_id de la FILA DCA,
    identico al de la ruta vieja. Diferencias deliberadas:
    1. Una empresa con ticker literal "NONE" ya no casa con symbol NULL
       (artefacto de str(None).upper() en la ruta vieja); ninguna empresa
       real lo tiene.
    2. El filtro `level IS NOT NULL` es paridad defensiva con el
       `row.level is None` de la ruta vieja: la columna es NOT NULL en el
       esquema real, asi que no discrimina hoy; si una fila por company_id
       tuviera level NULL y otra casara por symbol con nivel, la ruta vieja
       descartaria (by_company gana) y la sonda aceptaria por symbol.
    3. Con varias filas DCA para la misma empresa, la ruta vieja se quedaba
       con una arbitraria (dict sin ORDER BY); la sonda acepta si alguna
       tiene nivel: mismo criterio "alguna vale", sin arbitraje de fila.
    """
    if not dca_table_available(db):
        return False
    table = sa.table(
        _DCA_TABLE,
        sa.column("id"),
        sa.column("tenant_id"),
        sa.column("symbol"),
        sa.column("company_id"),
        sa.column("level"),
        sa.column("status"),
        sa.column("period"),
        sa.column("signal_date"),
    )
    companies = Company.__table__
    by_id = sa.exists(sa.select(1).select_from(companies).where(companies.c.id == table.c.company_id))
    by_symbol = sa.exists(
        sa.select(1)
        .select_from(companies)
        .where(sa.func.upper(companies.c.ticker) == sa.func.upper(table.c.symbol))
    )
    statement = (
        sa.select(sa.literal(1))
        .select_from(table)
        .where(table.c.level.is_not(None), sa.or_(by_id, by_symbol))
        .limit(1)
    )
    tenant_id = db.info.get("tenant_id")
    if tenant_id is not None:
        statement = statement.where(table.c.tenant_id == tenant_id)
    try:
        return db.execute(statement).first() is not None
    except Exception:  # noqa: BLE001 - esquema distinto al esperado: se degrada a "sin nivel"
        return False


def context_observations(
    db: Session,
    names: Iterable[str],
    companies: list[Company] | None = None,
) -> dict[int, dict[str, Any]]:
    """Observaciones de contexto por company_id, solo para los nombres pedidos."""
    wanted = set(names) & set(CONTEXT_METRICS)
    if not wanted:
        return {}
    if companies is None:
        companies = list(db.scalars(select(Company)).all())
    result: dict[int, dict[str, Any]] = {}
    if MARGIN_OF_SAFETY in wanted:
        for company_id, observation in _margin_of_safety_cached(db).items():
            result.setdefault(company_id, {})[MARGIN_OF_SAFETY] = observation
    if wanted & {HAS_THESIS, PUBLISHED_THESIS}:
        for company_id, flags in _thesis_flags(db, [c.id for c in companies]).items():
            for name, observation in flags.items():
                if name in wanted:
                    result.setdefault(company_id, {})[name] = observation
    if DCA_LEVEL in wanted:
        for company_id, observation in _dca_levels(db, companies).items():
            result.setdefault(company_id, {})[DCA_LEVEL] = observation
    return result


def _any_real_thesis(db: Session) -> bool:
    """Existe alguna tesis con datos (cualquier estado salvo insufficient/rejected)."""
    return (
        db.scalar(
            select(ThesisVersion.id)
            .where(*tenant_filters(db, ThesisVersion), ThesisVersion.status.not_in(_NOT_A_THESIS))
            .limit(1)
        )
        is not None
    )


def _margin_candidate_accepted(margin: Any, convention: Any) -> bool:
    """Criterio unico de aceptacion de un margen candidato.

    Lo usan la rama ORM (sqlite) y la sonda PG para que ambas acepten y
    rechacen exactamente los mismos valores.
    """
    value = _decimal(margin)
    # Banda de plausibilidad 0,2x-5x en terminos de margen: mos = 1 - P/V,
    # asi que V/P = 5 equivale a mos = 0,8 y V/P = 0,2 a mos = -4. Fuera
    # de ahi el margen no es candidato (misma regla que niveles #8180).
    return (
        margin_convention_known({"margin_of_safety_convention": convention})
        and value is not None
        and Decimal("-4") <= value <= Decimal("0.8")
    )


# Sonda de candidatos a margen para PostgreSQL (indice parcial 0124
# ix_val_outputs_margin_candidate). El literal del convenio va EN LINEA (no
# bind): un parametro jamas matchea el predicado de un indice parcial. Sale
# de MARGIN_OF_SAFETY_CONVENTION y un test fija que coinciden.
# nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text -- SQL fijo en codigo: el unico literal interpolado es la constante MARGIN_OF_SAFETY_CONVENTION (no entrada de usuario); el tenant va como bind :tenant.
_MARGEN_SONDA_PG = sa.text(
    "SELECT o.output_payload -> 'margin_of_safety' AS margin, "
    "o.output_payload -> 'trace' -> 'margin_of_safety_convention' AS convention "
    "FROM valuation_outputs o "
    "WHERE o.tenant_id = :tenant "
    "AND (o.output_payload -> 'trace' ->> 'margin_of_safety_convention') = "
    f"'{MARGIN_OF_SAFETY_CONVENTION}' "
    "AND json_typeof(o.output_payload -> 'margin_of_safety') NOT IN ('boolean', 'null') "
    "AND EXISTS (SELECT 1 FROM valuation_models m "
    "WHERE m.id = o.valuation_model_id AND m.tenant_id = :tenant "
    "AND m.status <> 'insufficient_data' "
    "AND NOT EXISTS (SELECT 1 FROM valuation_models n "
    "WHERE n.tenant_id = :tenant AND n.company_id = m.company_id "
    "AND n.version > m.version))"
)


def _any_margin_of_safety(db: Session) -> bool:
    """Alguna empresa tiene margen conocido en su ultima valoracion.

    Misma semantica que _margin_of_safety, pero de existencia: en vez de una
    consulta de outputs POR empresa (N+1), proyecta IDs/estado de modelos y
    solo margen/convenio de los outputs en consultas IN acotadas. No hidrata
    los traces ni las proyecciones completas para una prueba de existencia.
    Conserva la seleccion de ultima version y validacion decimal original.

    En PostgreSQL va por la sonda de candidatos `_MARGEN_SONDA_PG` (indice
    parcial 0124): en vez de proyectar margen/convenio de TODOS los outputs
    de los ultimos modelos, el indice deja solo los candidatos (convenio
    conocido + valor ni booleano ni nulo) y el post-chequeo en Python es el
    mismo criterio de aceptacion de la rama ORM. El anti-join de versiones
    superiores va por tenant, como la lectura ORM (empate de
    (company_id, version): la sonda considera todos los empatados; la rama
    ORM se quedaba con uno arbitrario segun el orden de filas).
    """
    if db.get_bind().dialect.name == "postgresql":
        rows = db.execute(_MARGEN_SONDA_PG, {"tenant": db.info["tenant_id"]}).all()
        return any(_margin_candidate_accepted(margin, convention) for margin, convention in rows)
    latest = {}
    for model in db.execute(select(
        ValuationModel.id, ValuationModel.company_id,
        ValuationModel.version, ValuationModel.status,
    ).where(*tenant_filters(db, ValuationModel))
      .order_by(ValuationModel.company_id, desc(ValuationModel.version))).all():
        latest.setdefault(model.company_id, model)
    ids = [
        model.id
        for model in latest.values()
        if model.status not in ("insufficient_data", "quema_de_caja")
    ]
    # Existence only: no calculation_trace, scenario projections or full output
    # payloads need to cross the database connection. The convention still
    # comes from the stored trace, never from the numeric column or its date.
    margin_type = (
        sa.func.json_type(ValuationOutput.output_payload, "$.margin_of_safety")
        if db.get_bind().dialect.name == "sqlite"
        else sa.func.json_typeof(ValuationOutput.output_payload["margin_of_safety"])
    )
    for start in range(0, len(ids), 5000):
        rows = db.execute(select(
            ValuationOutput.output_payload["margin_of_safety"],
            ValuationOutput.output_payload["trace"]["margin_of_safety_convention"],
            margin_type,
        ).where(*tenant_filters(db, ValuationOutput),
                ValuationOutput.valuation_model_id.in_(ids[start:start + 5000]))).all()
        for margin, convention, value_type in rows:
            if value_type in {"boolean", "true", "false"}:
                continue
            if _margin_candidate_accepted(margin, convention):
                return True
    return False


def context_metrics_with_data(db: Session) -> list[str]:
    """Nombres de contexto que al menos una empresa tiene (para las sugerencias de la UI)."""
    if db.scalar(select(Company.id).limit(1)) is None:
        return []
    names: set[str] = set()
    # tiene_tesis/tesis_publicada solo se ofrecen si alguna empresa tiene
    # tesis real, para no sugerir un filtro que no filtra (misma regla que
    # antes: publicada se mantiene aunque nadie la tenga publicada).
    if _any_real_thesis(db):
        names |= {HAS_THESIS, PUBLISHED_THESIS}
    if _any_margin_of_safety(db):
        names.add(MARGIN_OF_SAFETY)
    # Nivel DCA: False si la tabla no existe o nadie tiene nivel (degrada
    # limpio). Sonda de existencia: ya no hidrata todas las filas DCA ni
    # todas las empresas para un booleano (medido en lab: ~25 ms menos).
    if _any_dca_level(db):
        names.add(DCA_LEVEL)
    return sorted(names)
