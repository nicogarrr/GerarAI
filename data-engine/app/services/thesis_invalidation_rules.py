"""Criterios de invalidacion ESTRUCTURADOS de una tesis (medibles).

Los criterios de ``ThesisVersion.invalidation_criteria`` son texto libre: nadie
los puede evaluar. Esta capa anade criterios opcionales ``{metric, operator,
threshold}`` en ``ThesisVersion.invalidation_rules`` y los sincroniza como
``AlertRule(rule_type="thesis_invalidation")``. Asi el evaluador de alertas
existente (``AlertRuleService.evaluate_all``: cooldown, entrega por los canales
de la regla, huella por ocurrencia) los comprueba en cada pasada y avisa cuando
uno salta. No hay un segundo evaluador.

Metricas soportadas:

- ``precio``: ultimo cierre de ``MarketPrice`` (caducado => no dispara).
- ``margen_seguridad_pct``: ``((valor_esperado_tesis - precio) / valor_esperado_tesis) * 100``.
  Misma convencion (V - P) / V que ``ThesisVersion.margin_of_safety``, el motor
  (``discount_to_value_v1``) y el resto de pantallas, con el mismo benchmark
  (valor ESPERADO de la tesis) pero el precio de hoy. Una regla «< 20» pide lo
  mismo que el margen que muestran la ficha, la cartera y el screener.
- ``variacion_desde_tesis_pct``: ``(precio / precio_en_la_tesis - 1) * 100``.
- ``metrica:<nombre>``: ultimo ``CalculatedMetric`` con ese nombre (ejercicio
  mas reciente) y, si no hay, ultimo ``FinancialFact``. El umbral va en la
  unidad de la metrica (p. ej. ROIC 0,08 = 8 %).

Sin dato no dispara nunca: la observacion queda como ``missing``.
"""

from __future__ import annotations

import math
import threading
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.orm import Session, load_only

from app.core.config import get_settings
from app.core.sql_chunks import sql_in_chunks
from app.models import (
    AlertRule,
    CalculatedMetric,
    Company,
    FinancialFact,
    MarketPrice,
    Position,
    ThesisVersion,
    WatchItem,
)
from app.services.claim_scope import latest_thesis_version
from app.services.company_resolver import resolve_company
from app.services.decision_valuation_units import value_currency
from app.services.fair_value_service import listed_value
from app.services.price_freshness import close_is_stale
from app.services.price_units import listing_price
from app.services.split_adjustment import (
    cumulative_split_factor_after,
    period_end_date,
    split_after_price,
    split_events_by_company,
    split_factor_for_fact,
)
from app.services.ttm_fundamentals import FLOW_METRICS

RULE_TYPE = "thesis_invalidation"
TARGET_KIND = "thesis_metric"
MAX_RULES = 20
# La descripcion hace visible la derivacion; la procedencia se guarda
# aparte en valuation_basis, nunca se deduce de texto editable.
DERIVED_DESCRIPTION_PREFIX = "Derivada del criterio en texto"
RULES_ORIGIN_KEY = "invalidation_rules_origin"

# Una alerta derivada solo nace de una version de tesis final o publicada:
# hereda el valor base/bear, asi que hereda tambien sus blockers. Un
# borrador (draft) o una version que no paso la auditoria
# (draft_failed_audit) nunca crea ni mantiene reglas derivadas; observado en
# prod (dic-2026): reglas activas con umbrales de versiones no publicables
# (p.ej. bear 12x por debajo del precio). Las reglas con procedencia de
# usuario se conservan en cualquier estado.
RULES_ALERT_STATUSES = frozenset({"final", "published"})

# Un criterio de invalidacion se mueve despacio: como mucho un aviso al dia
# mientras siga cumpliendose (el cooldown del evaluador existente).
COOLDOWN_SECONDS = 86_400

PRICE = "precio"
QUARTER_LABELS = ("Q1", "Q2", "Q3", "Q4")
MARGIN_OF_SAFETY_PCT = "margen_seguridad_pct"
CHANGE_SINCE_THESIS_PCT = "variacion_desde_tesis_pct"
METRIC_PREFIX = "metrica:"
# Datos por accion y recuentos de acciones: cambian de base con un split. Un
# BPA anual de antes de un 10:1 es 10 veces el de hoy; se reexpresa a la base
# actual (regla unica fact_split_factor) antes de compararlo con el umbral.
PER_SHARE_METRICS = frozenset(
    {
        "eps_diluted",
        "eps_basic",
        "fcf_per_share",
        "revenue_per_share",
        "ttm_dividend_per_share",
        "loss_per_share",
    }
)
SHARE_COUNT_METRICS = frozenset({"shares_diluted", "shares_outstanding"})

METRIC_LABELS: dict[str, str] = {
    PRICE: "precio",
    MARGIN_OF_SAFETY_PCT: "margen de seguridad",
    CHANGE_SINCE_THESIS_PCT: "variación desde la tesis",
}
PERCENT_METRICS = frozenset({MARGIN_OF_SAFETY_PCT, CHANGE_SINCE_THESIS_PCT})
OPERATORS = frozenset({">", "<", ">=", "<=", "==", "!="})
_OPERATOR_TEXT = {">": ">", "<": "<", ">=": "≥", "<=": "≤", "==": "=", "!=": "≠"}


def _parse_threshold(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    # Se guarda como float: «1e400» es un Decimal finito pero un float infinito,
    # y «1e-400» no es cero pero el float lo redondea a 0.
    as_float = float(parsed)
    if not math.isfinite(as_float) or (as_float == 0 and not parsed.is_zero()):
        return None
    return parsed


def _valid_metric(metric: str) -> bool:
    if metric in METRIC_LABELS:
        return True
    if metric.startswith(METRIC_PREFIX):
        name = metric[len(METRIC_PREFIX):].strip()
        return 0 < len(name) <= 120
    return False


def normalize_rules(raw: Any) -> list[dict[str, Any]]:
    """Valida y normaliza criterios estructurados. ValueError con texto en espanol."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("Los criterios de invalidación deben ser una lista.")
    if len(raw) > MAX_RULES:
        raise ValueError(f"Máximo {MAX_RULES} criterios de invalidación por tesis.")
    rules: list[dict[str, Any]] = []
    # Clave = el criterio tal como se ve (y como se nombra su regla de aviso):
    # «0,075» y «0,0750000001», o «1e-9» y «2e-9» («0,00»), se ven igual y
    # daban dos reglas con el mismo nombre (500 por uq_alert_rule_name).
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Criterio {index}: formato no válido (métrica, operador y umbral).")
        metric = str(item.get("metric") or "").strip()
        if not _valid_metric(metric):
            raise ValueError(f"Criterio {index}: métrica no soportada «{metric}».")
        operator = str(item.get("operator") or "").strip()
        if operator not in OPERATORS:
            raise ValueError(f"Criterio {index}: operador no válido «{operator}».")
        threshold = _parse_threshold(item.get("threshold"))
        if threshold is None:
            raise ValueError(f"Criterio {index}: el umbral debe ser un número finito.")
        key = describe_rule({"metric": metric, "operator": operator, "threshold": float(threshold)})
        if key in seen:
            continue
        seen.add(key)
        description = str(item.get("description") or "").strip()[:300] or None
        rules.append({
            "metric": metric,
            "operator": operator,
            "threshold": float(threshold),
            "description": description,
        })
    return rules


def _lenient_rules(raw: Any) -> list[dict[str, Any]]:
    """Criterios guardados: descarta los corruptos de uno en uno, sin romper la pasada."""
    if not isinstance(raw, list):
        return []
    rules: list[dict[str, Any]] = []
    for item in raw:
        try:
            rules.extend(normalize_rules([item]))
        except ValueError:
            continue
    return rules


def metric_label(metric: str) -> str:
    if metric.startswith(METRIC_PREFIX):
        return metric[len(METRIC_PREFIX):].strip()
    return METRIC_LABELS.get(metric, metric)


def _threshold_decimals(value: Any, metric: str = "") -> int:
    """Decimales para mostrar un umbral tal cual: 2 como minimo y los que haga
    falta hasta 8. Con 2 fijos, «ROIC < 0,075» salia «< 0,08» y dos criterios
    (0,075 y 0,08) daban el mismo nombre de regla: solo se vigilaba uno.
    Excepcion: un umbral de PRECIO se muestra siempre con 2 decimales, la
    precision del activo («precio > 3,19591436» se veia en /alerts sin
    redondear; verificado en vivo 2026-12-11). El evaluador sigue usando el
    numero guardado sin redondear; solo cambia la etiqueta."""
    if metric == PRICE:
        return 2
    try:
        number = Decimal(str(value)).quantize(Decimal("1e-8")).normalize()
    except (InvalidOperation, ValueError):
        return 2
    exponent = number.as_tuple().exponent
    return max(2, -exponent) if isinstance(exponent, int) else 2


def format_es(value: Any, *, percent: bool = False, decimals: int = 2) -> str:
    """Numero en formato es-ES (coma decimal, punto de miles)."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    text = f"{number:,.{decimals}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{text} %" if percent else text


def describe_rule(rule: dict[str, Any]) -> str:
    metric = str(rule.get("metric") or "")
    percent = metric in PERCENT_METRICS
    return (
        f"{metric_label(metric)} {_OPERATOR_TEXT.get(str(rule.get('operator')), rule.get('operator'))} "
        f"{format_es(rule.get('threshold'), percent=percent, decimals=_threshold_decimals(rule.get('threshold'), metric))}"
    )


def _rule_name(company: Company, rule: dict[str, Any]) -> str:
    return f"{company.ticker}: invalidación de tesis · {describe_rule(rule)}"[:300]


def derive_rules_from_valuation(valuation: dict) -> list[dict[str, Any]]:
    """Deriva reglas precio/base y precio/bear medibles por el evaluador actual.

    Reverse DCF y moat quedan en texto: no hay metrica persistida de
    crecimiento de ingresos ni una observacion numerica de deterioro.
    """
    price_dec = _parse_threshold((valuation or {}).get("current_price"))
    if price_dec is None or price_dec <= 0:
        return []
    rules: list[dict[str, Any]] = []
    base_dec = _parse_threshold((valuation or {}).get("base_value"))
    if base_dec is not None and base_dec > 0 and price_dec < base_dec:
        rules.append(
            {
                "metric": PRICE,
                "operator": ">",
                "threshold": float(base_dec),
                "description": (
                    f"{DERIVED_DESCRIPTION_PREFIX}: el precio supera el valor "
                    "base en el ultimo cierre disponible. No comprueba persistencia."
                ),
            }
        )
    bear_dec = _parse_threshold((valuation or {}).get("bear_value"))
    if bear_dec is not None and bear_dec > 0 and price_dec > bear_dec:
        rules.append(
            {
                "metric": PRICE,
                "operator": "<",
                "threshold": float(bear_dec),
                "description": (
                    f"{DERIVED_DESCRIPTION_PREFIX}: el precio cae por debajo del valor "
                    "bajista (bear) en el ultimo cierre disponible. No comprueba persistencia."
                ),
            }
        )
    return rules


def rules_for_valuation(
    valuation: dict, previous: ThesisVersion | None, *, derive: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Conserva ediciones manuales, incluida la desactivacion explicita.

    Reglas anteriores sin procedencia son del usuario por compatibilidad.
    Una descripcion que parezca derivada no altera esta decision.

    ``derive=False`` (version no publicable: borrador o auditoria no
    superada) apaga la derivacion sin tocar las reglas del usuario.
    """
    if previous is not None:
        origin = (previous.valuation_basis or {}).get(RULES_ORIGIN_KEY)
        if origin == "user" or (origin != "derived" and previous.invalidation_rules):
            return list(previous.invalidation_rules or []), "user"
    if not derive:
        return [], "derived"
    return derive_rules_from_valuation(valuation), "derived"


def latest_thesis(db: Session, company_id: int) -> ThesisVersion | None:
    return latest_thesis_version(db, company_id)


def _pick_thesis_for_rules(latest, own_published, shared, *, has_tenant: bool):
    """Eleccion de la version que manda las alertas (logica pura, testeable).

    Misma semantica que la resolucion por empresa de siempre; separada para
    que sync_all_thesis_rules precargue las tres candidatas de TODAS las
    empresas en 3 consultas y elija en memoria, en vez de 1-3 SELECT (con
    el texto completo de la tesis) por empresa en cada pasada de 5 min.
    """
    thesis = latest
    if thesis is not None:
        if thesis.status == "published":
            return thesis
        origin = (thesis.valuation_basis or {}).get(RULES_ORIGIN_KEY)
        if origin == "user":
            return thesis
        if thesis.status not in RULES_ALERT_STATUSES:
            # Un borrador no apaga las alertas: mandan las de la published
            # propia mas reciente hasta que llegue otra version publicable;
            # sus reglas guardadas de borrador nunca se reactivan.
            if own_published is not None:
                return own_published
        elif thesis.invalidation_rules or own_published is not None:
            # Version final propia: mandan sus reglas (o su ausencia).
            return thesis
    if not has_tenant:
        return thesis
    # Lectura compartida solo de versiones ``published`` entre tenants; nunca
    # borradores ni finales ajenos. Las reglas AlertRule resultantes se crean
    # siempre en el tenant de la sesion actual.
    return shared if shared is not None else thesis


def _resolve_thesis_for_rules(db: Session, company_id: int) -> ThesisVersion | None:
    """La version que manda las alertas: la ultima publicable propia.

    Un borrador no interrumpe el servicio: manda la published propia mas
    reciente; si no hay ninguna, la ultima publicada compartida (solo
    lectura). Las reglas con procedencia de usuario mandan en cualquier
    estado.
    """
    thesis = latest_thesis(db, company_id)
    own_published = None
    if thesis is not None and thesis.status != "published" and (
        (thesis.valuation_basis or {}).get(RULES_ORIGIN_KEY) != "user"
    ):
        own_published = db.scalar(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id == company_id,
                ThesisVersion.status == "published",
            )
            .order_by(desc(ThesisVersion.version), desc(ThesisVersion.created_at))
            .limit(1)
        )
    shared = None
    if db.info.get("tenant_id") is not None:
        shared = db.scalar(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id == company_id,
                ThesisVersion.status == "published",
            )
            .order_by(desc(ThesisVersion.version), desc(ThesisVersion.created_at))
            .limit(1)
            .execution_options(include_all_tenants=True)
        )
    return _pick_thesis_for_rules(
        thesis, own_published, shared,
        has_tenant=db.info.get("tenant_id") is not None,
    )


# Columnas que la sincronizacion (y observe() despues, via identity map)
# necesita de ThesisVersion. Sin load_only cada SELECT traia thesis_markdown
# y executive_summary enteros por empresa y pasada.
_THESIS_SYNC_COLUMNS = (
    ThesisVersion.id,
    ThesisVersion.tenant_id,
    ThesisVersion.company_id,
    ThesisVersion.version,
    ThesisVersion.status,
    ThesisVersion.invalidation_rules,
    ThesisVersion.valuation_basis,
    ThesisVersion.expected_value,
    ThesisVersion.current_price,
    ThesisVersion.created_at,
)


def _latest_thesis_by_company(db: Session, company_ids, *, published_only: bool,
                              all_tenants: bool = False) -> dict[int, ThesisVersion]:
    """Ultima tesis por empresa en UNA consulta por lote (funcion ventana).

    Mismo orden que latest_thesis_version/_resolve (version desc; la
    published desempata por created_at desc). El filtro de tenant de la
    sesion se aplica igual que en los SELECT por empresa; all_tenants solo
    para la compartida publicada, como en _resolve.
    """
    found: dict[int, ThesisVersion] = {}
    for batch in sql_in_chunks(sorted(company_ids)):
        rn = func.row_number().over(
            partition_by=ThesisVersion.company_id,
            order_by=(desc(ThesisVersion.version), desc(ThesisVersion.created_at)),
        ).label("rn")
        sub = select(ThesisVersion.id.label("tid"), rn).where(
            ThesisVersion.company_id.in_(batch)
        )
        if published_only:
            sub = sub.where(ThesisVersion.status == "published")
        # Filtro de tenant explicito en la subconsulta ventana (segunda capa,
        # como pide tenancy.py): el rn debe calcularse dentro del tenant de
        # la sesion, no sobre las tesis de todos los tenants.
        tenant_id = db.info.get("tenant_id")
        if tenant_id is not None and not all_tenants:
            sub = sub.where(ThesisVersion.tenant_id == tenant_id)
        sub = sub.subquery()
        statement = (
            select(ThesisVersion)
            .options(load_only(*_THESIS_SYNC_COLUMNS))
            .where(ThesisVersion.id.in_(select(sub.c.tid).where(sub.c.rn == 1)))
        )
        if all_tenants:
            statement = statement.execution_options(include_all_tenants=True)
        for thesis in db.scalars(statement).all():
            found[thesis.company_id] = thesis
    return found


def syncable_thesis_rules(thesis: ThesisVersion | None) -> list[dict[str, Any]]:
    """Reglas de una version que sync puede crear o mantener activas.

    Solo las versiones finales/publicadas alimentan alertas derivadas; un
    borrador o una version que no paso la auditoria devuelve lista vacia, y
    el sync desactiva (no borra) las reglas derivadas que vinieran de ella.
    Las reglas con procedencia de usuario se conservan en cualquier estado.
    """
    if thesis is None:
        return []
    origin = (thesis.valuation_basis or {}).get(RULES_ORIGIN_KEY)
    if origin != "user" and thesis.status not in RULES_ALERT_STATUSES:
        return []
    return _lenient_rules(thesis.invalidation_rules)


_UNSET = object()


def _assign_if_changed(obj, attr: str, value) -> None:
    """Asigna solo si cambia: reasignar el mismo dict JSON cada 5 min marca
    la fila dirty y el flush emite un UPDATE por regla y pasada aunque no
    haya cambiado nada (escritura y WAL en estado estacionario)."""
    if getattr(obj, attr) != value:
        setattr(obj, attr, value)


def sync_thesis_rules(db: Session, company: Company, *, _thesis=_UNSET,
                      _existing=None, _flush: bool = True) -> list[AlertRule]:
    """Refleja los criterios de la ultima tesis en AlertRule. No hace commit.

    Solo toca reglas ``thesis_invalidation``: las reglas de precio/noticias que
    crea el usuario quedan intactas. Un criterio que desaparece de la tesis se
    desactiva (no se borra: conserva su historial de disparos).
    ``_thesis``/``_existing`` son la precarga por lotes de sync_all (None es
    un valor valido: sin tesis / sin reglas previas).
    """
    thesis = _resolve_thesis_for_rules(db, company.id) if _thesis is _UNSET else _thesis
    desired = syncable_thesis_rules(thesis)
    existing = _existing if _existing is not None else {
        rule.name: rule
        for rule in db.scalars(
            select(AlertRule).where(
                AlertRule.company_id == company.id,
                AlertRule.rule_type == RULE_TYPE,
            )
        ).all()
    }
    settings = get_settings()
    channels = ["in_app"]
    if settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id:
        channels.append("telegram")
    active: list[AlertRule] = []
    wanted_names: set[str] = set()
    for item in desired:
        name = _rule_name(company, item)
        wanted_names.add(name)
        rule = existing.get(name)
        if rule is None:
            rule = AlertRule(company_id=company.id, name=name, trigger_count=0)
            rule.channels = list(channels)
            rule.cooldown_seconds = COOLDOWN_SECONDS
            db.add(rule)
        assert thesis is not None
        _assign_if_changed(rule, "rule_type", RULE_TYPE)
        _assign_if_changed(
            rule, "condition", {"operator": item["operator"], "value": item["threshold"]}
        )
        _assign_if_changed(rule, "target", {
            "kind": TARGET_KIND,
            "metric": item["metric"],
            "thesis_version_id": thesis.id,
            "thesis_version": thesis.version,
            "description": item["description"],
        })
        _assign_if_changed(rule, "severity", "high")
        _assign_if_changed(rule, "active", True)
        _assign_if_changed(rule, "metadata_", {"ticker": company.ticker, "source": "thesis"})
        active.append(rule)
    for name, rule in existing.items():
        if name not in wanted_names and rule.active:
            rule.active = False
    if _flush:
        db.flush()
    return active


# CPU worker-alerts (15-dic-2026, medido en prod): evaluate_alert_rules
# corre por tenant cada 5 min (18 tenants) y cada pasada re-escaneaba la
# sincronizacion completa (empresas con tesis/posicion/watchlist, 3
# consultas ventana de tesis, reglas existentes e hidratacion ORM), aunque
# ninguna entrada hubiera cambiado: 283-4.668 ms por pasada y tenant. La
# sincronizacion solo depende de tesis, watchlist, posiciones y reglas de
# tesis existentes, asi que una huella de agregados (count/max id/max
# updated_at, sin hidratar filas) decide si hay algo que re-sincronizar.
# Respaldo: re-sincronizacion completa al menos cada hora, por si una
# escritura fuera del ORM (SQL directo) no moviera updated_at.
_SYNC_CACHE: dict[tuple[str, int], tuple[Any, float, Any]] = {}
_SYNC_CACHE_LOCK = threading.Lock()
_SYNC_CACHE_TTL_SECONDS = 3600.0


def _sync_fingerprint(db: Session) -> tuple:
    def _agg(model, *where, all_tenants: bool = False) -> tuple:
        statement = select(
            func.count(), func.max(model.id), func.max(model.updated_at)
        ).where(*where)
        if all_tenants:
            statement = statement.execution_options(include_all_tenants=True)
        row = db.execute(statement).one()
        return (row[0], row[1], str(row[2]))

    # Reglas de tesis: count + activas (sin updated_at: la propia evaluacion
    # escribe last_evaluated_at cada pasada y moveria la huella siempre).
    rules = db.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(case((AlertRule.active.is_(True), 1), else_=0)), 0
            ),
        ).where(AlertRule.rule_type == RULE_TYPE)
    ).one()
    shared = (
        _agg(ThesisVersion, ThesisVersion.status == "published", all_tenants=True)
        if db.info.get("tenant_id") is not None
        else None
    )
    return (
        _agg(ThesisVersion),
        shared,
        _agg(WatchItem),
        _agg(Position),
        (rules[0], int(rules[1])),
    )


def sync_all_thesis_rules(db: Session, *, incremental: bool = False) -> bool:
    """Sincroniza empresas con tesis, reglas vivas, posiciones activas o watchlist.

    Con ``incremental`` (la pasada periodica de alertas) se salta el
    re-escaneo si la huella de entradas no cambio desde la ultima
    sincronizacion de este tenant en este proceso. Devuelve si sincronizo.
    """
    cache_key = None
    if incremental:
        bind = db.get_bind()
        cache_key = (repr(db.info.get("tenant_id")), id(bind))
        fingerprint = _sync_fingerprint(db)
        with _SYNC_CACHE_LOCK:
            hit = _SYNC_CACHE.get(cache_key)
        if (
            hit is not None
            and hit[0] == fingerprint
            and time.monotonic() - hit[1] < _SYNC_CACHE_TTL_SECONDS
        ):
            return False
    _sync_all_thesis_rules(db)
    if cache_key is not None:
        # Huella tras sincronizar: la sincronizacion crea/desactiva reglas y
        # sin esto la siguiente pasada re-sincronizaria una vez de mas. La
        # referencia al bind evita que su id se reutilice tras liberarse.
        with _SYNC_CACHE_LOCK:
            _SYNC_CACHE[cache_key] = (
                _sync_fingerprint(db),
                time.monotonic(),
                db.get_bind(),
            )
    return True


def _sync_all_thesis_rules(db: Session) -> None:
    company_ids = set(db.scalars(select(ThesisVersion.company_id).distinct()).all())
    company_ids |= set(
        db.scalars(
            select(AlertRule.company_id).where(
                AlertRule.rule_type == RULE_TYPE, AlertRule.active.is_(True)
            )
        ).all()
    )
    company_ids |= set(
        db.scalars(
            select(Position.company_id).where(Position.quantity != 0).distinct()
        ).all()
    )
    watch_symbols = {
        sym.strip().upper()
        for sym in db.scalars(select(WatchItem.symbol).distinct()).all()
        if isinstance(sym, str) and sym.strip()
    }
    if watch_symbols:
        matched_tickers: set[str] = set()
        for batch in sql_in_chunks(sorted(watch_symbols)):
            for cid, ticker in db.execute(
                select(Company.id, Company.ticker).where(func.upper(Company.ticker).in_(batch))
            ).all():
                company_ids.add(int(cid))
                if isinstance(ticker, str):
                    matched_tickers.add(ticker.strip().upper())
        for sym in sorted(watch_symbols - matched_tickers):
            company = resolve_company(db, sym)
            if company is not None:
                company_ids.add(int(company.id))
    # Un db.get por empresa era un N+1 en cada pasada global; INs acotados
    # (un IN unico sin cota aborta en SQLite con suficientes empresas).
    companies: dict[int, Company] = {}
    for batch in sql_in_chunks(sorted(company_ids)):
        for company in db.scalars(select(Company).where(Company.id.in_(batch))):
            companies[company.id] = company
    # CPU raiz (15-dic, worker-alerts): esta sincronizacion corre en CADA
    # pasada de evaluate_alert_rules (5 min) y por empresa hacia 1-3 SELECT
    # de ThesisVersion (con todo el texto de la tesis) + 1 de AlertRule +
    # un flush: cientos de empresas = miles de consultas por pasada, en
    # competencia con el backend por la misma BD. Ahora: candidatas de
    # tesis en 3 consultas por lote (load_only, sin markdown), reglas
    # existentes en 1 por lote, eleccion en memoria y UN flush al final.
    has_tenant = db.info.get("tenant_id") is not None
    latest = _latest_thesis_by_company(db, company_ids, published_only=False)
    own_published = _latest_thesis_by_company(db, company_ids, published_only=True)
    shared = (
        _latest_thesis_by_company(
            db, company_ids, published_only=True, all_tenants=True
        )
        if has_tenant else {}
    )
    existing_by_company: dict[int, dict[str, AlertRule]] = {}
    for batch in sql_in_chunks(sorted(company_ids)):
        rules_statement = select(AlertRule).where(
            AlertRule.company_id.in_(batch),
            AlertRule.rule_type == RULE_TYPE,
        )
        if has_tenant:
            rules_statement = rules_statement.where(
                AlertRule.tenant_id == db.info.get("tenant_id")
            )
        for rule in db.scalars(rules_statement).all():
            existing_by_company.setdefault(rule.company_id, {})[rule.name] = rule
    for company_id in sorted(company_ids):
        company = companies.get(company_id)
        if company is not None:
            sync_thesis_rules(
                db,
                company,
                _thesis=_pick_thesis_for_rules(
                    latest.get(company_id),
                    own_published.get(company_id),
                    shared.get(company_id),
                    has_tenant=has_tenant,
                ),
                _existing=existing_by_company.get(company_id, {}),
                _flush=False,
            )
    db.flush()


def _latest_price(db: Session, company_id: int) -> tuple[Decimal | None, dict[str, Any]]:
    today = date.today()
    price = db.scalar(
        select(MarketPrice)
        .where(MarketPrice.company_id == company_id, MarketPrice.date <= today)
        .order_by(desc(MarketPrice.date))
        .limit(1)
    )
    # Evaluar la validez tras elegir la sesión. Un cierre cero o no finito
    # no rompe la tesis, ni autoriza a presentar como vigente el anterior.
    if price is None or price.close is None:
        return None, {"status": "missing", "missing": "precio"}
    close = Decimal(price.close)
    if not close.is_finite() or close <= 0:
        return None, {"status": "missing", "missing": "precio"}
    # El cierre se guarda como lo da el proveedor (Londres en peniques); la tesis
    # (valor esperado, precio de la tesis) está en la divisa PRINCIPAL del
    # listado. Sin unidad verificable no se compara (no dispara).
    company = db.get(Company, company_id)
    listed = (
        listing_price(close, quote_currency=price.quote_currency, company=company)
        if company is not None
        else None
    )
    if listed is None:
        return None, {"status": "missing", "missing": "unidad_precio"}
    value, currency = listed
    age_days = (today - price.date).days
    return value, {
        "market_price_id": price.id,
        "price": str(value),
        "currency": currency,
        "date": price.date.isoformat(),
        "age_days": age_days,
        "status": (
            "stale"
            if close_is_stale(
                price.date,
                company.exchange if company else None,
                get_settings().market_price_max_age_days,
                ticker=company.ticker if company else None,
            )
            else "fresh"
        ),
    }


def _split_factor_since_thesis(
    db: Session, company_id: int, thesis: ThesisVersion, price_day: Any
) -> Decimal | None:
    """Factor de splits entre la fecha de la tesis y el cierre; None si un split
    ya efectivo es posterior al ultimo cierre (base del cierre desconocida)."""
    events = split_events_by_company(db, [company_id]).get(company_id, [])
    if not events:
        return Decimal(1)
    try:
        close_day = date.fromisoformat(str(price_day)[:10])
    except ValueError:
        return None
    if split_after_price(events, close_day, max(date.today(), close_day)):
        return None
    created = getattr(thesis, "created_at", None)
    thesis_day = created.date() if created is not None else None
    return cumulative_split_factor_after([e for e in events if e[0] <= close_day], thesis_day)


def _flow_period_filters(model: type[FinancialFact] | type[CalculatedMetric], metric: str):
    """Filtrar flujos trimestrales antes del LIMIT en ambas fuentes.

    El balance sí se puede observar al cierre de un trimestre. Para flujos,
    una etiqueta Q1-Q4 en cualquiera de las dos columnas supone un trimestre,
    no los ingresos o beneficios de todo un año.
    """
    if metric not in FLOW_METRICS:
        return ()
    quarter = func.upper(func.trim(model.fiscal_quarter))
    period = func.upper(func.trim(model.period))
    return (
        or_(quarter.is_(None), quarter.not_in(QUARTER_LABELS)),
        period.not_in(QUARTER_LABELS),
        ~or_(*(period.like(f"%:{q}") for q in QUARTER_LABELS)),
    )


def observe(db: Session, rule: AlertRule) -> tuple[Decimal | None, dict[str, Any]]:
    """Valor actual de la metrica de un criterio de tesis, con su procedencia."""
    target = rule.target or {}
    metric = str(target.get("metric") or "")
    base: dict[str, Any] = {
        "kind": TARGET_KIND,
        "metric": metric,
        "thesis_version_id": target.get("thesis_version_id"),
    }
    if metric == PRICE:
        value, info = _latest_price(db, rule.company_id)
        return value, {**base, **info}
    if metric in PERCENT_METRICS:
        thesis_id = target.get("thesis_version_id")
        thesis = db.get(ThesisVersion, thesis_id) if thesis_id else None
        if thesis is None and thesis_id and db.info.get("tenant_id") is not None:
            # Solo lectura de tesis publicadas compartidas entre tenants.
            shared = db.get(
                ThesisVersion,
                thesis_id,
                execution_options={"include_all_tenants": True},
            )
            if shared is not None and shared.status == "published":
                thesis = shared
        if thesis is None:
            return None, {**base, "status": "missing", "missing": "tesis"}
        basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
        if metric == MARGIN_OF_SAFETY_PCT:
            # Valor por acción COTIZADA: un ADR se compara con su valor por ADR.
            listed_reference = listed_value(basis, fallback={"expected_value": thesis.expected_value})
            reference = Decimal(str(listed_reference)) if listed_reference is not None else None
        else:
            reference = thesis.current_price
        if reference is None or not Decimal(reference).is_finite() or Decimal(reference) <= 0:
            missing = "valor_esperado" if metric == MARGIN_OF_SAFETY_PCT else "precio_tesis"
            return None, {**base, "status": "missing", "missing": missing}
        price, info = _latest_price(db, rule.company_id)
        if price is None or price <= 0:
            return None, {**base, **info}
        # La valoración y la cotización de la tesis pueden tener divisas
        # distintas. Una tesis moderna declara las dos en unidades mayores;
        # una moneda inválida no equivale a la de la cotización actual.
        # Las versiones anteriores sin ambos campos mantienen su contrato.
        if "value_currency" in basis or "price_currency" in basis:
            is_margin = metric == MARGIN_OF_SAFETY_PCT
            currency = value_currency(basis.get("value_currency" if is_margin else "price_currency"))
            if not currency or currency != info.get("currency"):
                missing = "divisa_valor_esperado" if is_margin else "divisa_precio_tesis"
                return None, {**base, **info, "status": "missing", "missing": missing}
        # La tesis esta en la base de acciones de su fecha; el cierre, en la del
        # dia. Un split posterior a la tesis cambia la base (10:1 -> precio de
        # tesis 1000 = 100 hoy). Sin esto «variacion desde tesis» leia -90 % y
        # disparaba el criterio. Con el ultimo cierre anterior a un split ya
        # efectivo la base del cierre es desconocida: N/D, como en valoracion.
        factor = _split_factor_since_thesis(db, rule.company_id, thesis, info.get("date"))
        if factor is None:
            return None, {**base, **info, "status": "missing", "missing": "precio_anterior_a_split"}
        reference = Decimal(reference) / factor
        if metric == MARGIN_OF_SAFETY_PCT:
            # Convencion unica del producto (V - P) / V: el % que ve el usuario
            # en la tesis, la ficha, la cartera y el screener. V/P - 1 es el
            # potencial de revalorizacion, no el margen (ver engines/base.py).
            value = (Decimal(reference) - price) / Decimal(reference) * 100
        else:
            value = (price / Decimal(reference) - 1) * 100
        return value, {**base, **info, "reference": str(reference)}
    if metric.startswith(METRIC_PREFIX):
        name = metric[len(METRIC_PREFIX):].strip()
        calculated = db.scalar(
            select(CalculatedMetric)
            .where(
                CalculatedMetric.company_id == rule.company_id,
                CalculatedMetric.metric == name,
                CalculatedMetric.value.is_not(None),
                *_flow_period_filters(CalculatedMetric, name),
            )
            .order_by(
                desc(CalculatedMetric.fiscal_year), desc(CalculatedMetric.created_at)
            )
            .limit(1)
        )
        if calculated is not None and calculated.value is not None:
            if name in PER_SHARE_METRICS or name in SHARE_COUNT_METRICS:
                # Sin fecha de publicacion no se sabe si el calculo ya recoge
                # un split posterior al cierre del periodo: N/D, nunca x10.
                events = split_events_by_company(db, [rule.company_id]).get(
                    rule.company_id, []
                )
                end = period_end_date(calculated.period)
                if events and (
                    end is None or any(end < day <= date.today() for day, _r in events)
                ):
                    return None, {
                        **base,
                        "status": "missing",
                        "missing": "split_posterior_al_periodo",
                        "period": calculated.period,
                    }
            return Decimal(calculated.value), {
                **base,
                "status": "fresh",
                "source": "calculated_metric",
                "calculated_metric_id": calculated.id,
                "period": calculated.period,
                "unit": calculated.unit,
                # Una metrica calculada no tiene una frase exacta que enlazar:
                # su prueba es la formula y los hechos de entrada, y viajan
                # con el aviso en vez de inventar una fuente.
                "formula": calculated.formula,
                "definition_version": calculated.definition_version,
                "source_fact_ids": list(calculated.source_fact_ids or []),
            }
        query = select(FinancialFact).where(
            FinancialFact.company_id == rule.company_id,
            FinancialFact.metric == name,
            # Conservar filas antiguas sin fecha, pero jamás adelantar
            # la publicación de un filing con fecha conocida.
            or_(FinancialFact.filed.is_(None), FinancialFact.filed <= date.today()),
            *_flow_period_filters(FinancialFact, name),
        )
        fact = db.scalar(
            query.order_by(desc(FinancialFact.fiscal_year), desc(FinancialFact.created_at)).limit(1)
        )
        if fact is not None and fact.value is not None:
            value = Decimal(fact.value)
            if name in PER_SHARE_METRICS or name in SHARE_COUNT_METRICS:
                factor = split_factor_for_fact(
                    db,
                    rule.company_id,
                    period=getattr(fact, "period", None),
                    filed=getattr(fact, "filed", None),
                    cutoff=date.today(),
                )
                value = value / factor if name in PER_SHARE_METRICS else value * factor
            # La prueba exacta viaja con la observacion: sin documento,
            # accession ni fecha de filing el aviso decia «salta un criterio»
            # y el usuario no podia llegar a la frase del informe que lo
            # disparo (tesis viva: el aviso abre la afirmacion con su prueba).
            try:
                source_url = fact.source_url
            except Exception:  # noqa: BLE001 - fuente ilegible = sin enlace, nunca inventado
                source_url = None
            filed = getattr(fact, "filed", None)
            return value, {
                **base,
                "status": "fresh",
                "source": "financial_fact",
                "financial_fact_id": fact.id,
                "period": getattr(fact, "period", None),
                "unit": getattr(fact, "unit", None),
                "is_reported": bool(getattr(fact, "is_reported", False)),
                "source_document_id": getattr(fact, "source_id", None),
                "source_url": source_url,
                "accession_number": getattr(fact, "accession_number", None),
                "filed": filed.isoformat() if filed is not None else None,
            }
        return None, {**base, "status": "missing", "missing": name}
    return None, {**base, "status": "unsupported_target"}


def evidence_identity(observation: dict[str, Any]) -> str | None:
    """Identidad de la prueba que disparo el criterio, para no re-avisar.

    El mismo hecho anual (o el mismo cierre de un fin de semana) seguia
    cumpliendo el criterio tras el cooldown de un dia y generaba un aviso
    nuevo cada dia con la misma prueba: duplicado. La huella del aviso se
    ancla a la evidencia (hecho, metrica calculada o cierre); una prueba
    nueva (otro periodo, otro cierre) si es un aviso nuevo. Sin identidad
    reconocible devuelve None y el evaluador usa su huella por ocurrencia.
    """
    for key in ("financial_fact_id", "calculated_metric_id", "market_price_id"):
        value = observation.get(key)
        if value is not None:
            return f"{key}:{value}"
    day = observation.get("date")
    if day:
        return f"close:{day}"
    period = observation.get("period")
    if period:
        return f"period:{observation.get('metric') or ''}:{period}"
    return None


def alert_title(company: Company, rule: AlertRule, language: str = "es") -> str:
    """Titulo del aviso. En castellano, el nombre guardado de la regla (igual que
    siempre); en ingles se compone al vuelo sin tocar el nombre guardado, que es
    la clave de la regla en ``sync_thesis_rules``."""
    if language != "en":
        return rule.name
    target = rule.target or {}
    condition = rule.condition or {}
    item = {
        "metric": target.get("metric"),
        "operator": condition.get("operator"),
        "threshold": condition.get("value"),
    }
    return f"{company.ticker}: thesis invalidation · {_describe_rule_en(item)}"[:300]


def alert_message(
    company: Company,
    rule: AlertRule,
    observed: Any,
    language: str = "es",
    observation: dict[str, Any] | None = None,
) -> str:
    target = rule.target or {}
    condition = rule.condition or {}
    item = {
        "metric": target.get("metric"),
        "operator": condition.get("operator"),
        "threshold": condition.get("value"),
    }
    percent = str(target.get("metric")) in PERCENT_METRICS
    version = target.get("thesis_version")
    description = target.get("description")
    # Periodo y fecha de publicacion de la prueba, cuando la observacion los
    # trae: el aviso dice de que resultado sale la cifra, no solo la cifra.
    obs = observation or {}
    period = obs.get("period")
    filed = obs.get("filed")
    if language == "en":
        head = f"{company.ticker}: a thesis invalidation criterion was triggered"
        if version is not None:
            head += f" (v{version})"
        rule_text = _describe_rule_en(item)
        body = f"«{description}» ({rule_text})" if description else rule_text
        text = f"{head}: {body}. Current value: {_format_en(observed, percent=percent)}"
        if period:
            text += f" (period {period}"
            text += f", filed {filed})" if filed else ")"
        return text + "."
    head = f"{company.ticker}: salta un criterio de invalidación de la tesis"
    if version is not None:
        head += f" (v{version})"
    body = f"«{description}» ({describe_rule(item)})" if description else describe_rule(item)
    text = f"{head}: {body}. Valor actual: {format_es(observed, percent=percent)}"
    if period:
        text += f" (periodo {period}"
        text += f", publicado el {filed})" if filed else ")"
    return text + "."


_METRIC_LABELS_EN: dict[str, str] = {
    PRICE: "price",
    MARGIN_OF_SAFETY_PCT: "margin of safety",
    CHANGE_SINCE_THESIS_PCT: "change since the thesis",
}


def _format_en(value: Any, *, percent: bool = False, decimals: int = 2) -> str:
    """Numero en formato ingles (punto decimal, coma de miles)."""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return str(value)
    text = f"{number:,.{decimals}f}"
    return f"{text}%" if percent else text


def _describe_rule_en(rule: dict[str, Any]) -> str:
    metric = str(rule.get("metric") or "")
    label = _METRIC_LABELS_EN.get(metric) or metric_label(metric)
    return (
        f"{label} {_OPERATOR_TEXT.get(str(rule.get('operator')), rule.get('operator'))} "
        f"{_format_en(rule.get('threshold'), percent=metric in PERCENT_METRICS, decimals=_threshold_decimals(rule.get('threshold'), metric))}"
    )
