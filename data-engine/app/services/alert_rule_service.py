from __future__ import annotations

import logging
import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, TypeGuard

from sqlalchemy import desc, event, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import generation_language
from app.core.local_date import local_today
from app.core.sql_chunks import sql_in_chunks
from app.models import (
    AlertRule,
    Company,
    EarningsRun,
    FinancialFact,
    MarketPrice,
    NewsEvent,
    Position,
    ResearchAlert,
)
from app.services.alert_anomaly import daily_changes_pct, score_move
from app.services.alert_conditions import (
    describe_condition,
    evaluate_condition,
    evidence_lines,
    normalize_condition,
    required_sessions,
)
from app.services.canonical_close import close_basis
from app.services.market_calendar import (
    exchange_for_ticker,
    session_bounds,
    ticker_market_closed,
)
from app.services.notification_service import NotificationService
from app.services.number_format import format_number_es
from app.services.portfolio_ledger_service import trade_price_fallbacks
from app.services.price_freshness import close_is_stale
from app.services.price_units import close_in_company_currency, listing_price
from app.services.review_alert_service import ReviewAlertService
from app.services.split_adjustment import split_after_price, split_events_by_company
from app.services.trading_sessions import missing_sessions

logger = logging.getLogger(__name__)

# Operators the evaluator understands. `create()` did not validate the operator,
# so a rule created with "!=" (which the screener's comparator table does accept)
# could never fire and always reported `matched: false`.
_OPERATORS = frozenset({">", "<", ">=", "<=", "==", "!="})

_NUMERIC_RULE_TYPES = frozenset({"price_above", "price_below", "price_change"})
# Reglas compuestas tras ALERTAS_COMBINADAS_ENABLED (encendido por defecto):
# la condición completa viaja en condition["spec"] (sin migración).
_COMPOUND_RULE_TYPES = frozenset({"ma_cross", "combined"})
_PRICE_KINDS = frozenset({"market_price", "price_change_percent"})
# Noticias recientes que mira una regla de noticias en cada pasada (desde su
# cursor, de la más nueva a la más vieja) para encontrar una que se pueda citar.
_NEWS_CANDIDATES = 50


def _numeric_threshold(value: Any) -> float | None:
    """Umbral numérico finito o None. Rechaza texto («abc»), separadores de miles
    ambiguos («1,234»), booleanos y NaN/Infinity."""
    if isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    result = float(number)
    if not math.isfinite(result):
        # «1e400» es un Decimal finito pero no cabe en un float: «avisar si baja
        # de 1e400» se cumplía siempre (y «si sube» nunca).
        return None
    return result


def _valid_quote(value: Decimal | None) -> TypeGuard[Decimal]:
    """Un cero centinela no es una cotización. Una variación del 0 % sí es válida."""
    return value is not None and value.is_finite() and value > 0


def _is_non_finite(value: Any) -> bool:
    """True for NaN/Infinity (float or its string form). Non-numeric text is not
    judged here: equality on text keeps its existing meaning in ``_matches``."""
    try:
        return not Decimal(str(value).strip()).is_finite()
    except (InvalidOperation, ValueError):
        return False


_EVENT_KINDS = frozenset({"news_event", "earnings_run"})

# Canales que una regla puede pedir. Correo y push no son del regla sino de la
# preferencia por tipo de aviso del usuario (Ajustes): aqui no se aceptan.
_RULE_CHANNELS = frozenset({"in_app", "telegram"})

# Severidades que el usuario puede elegir para su regla (formulario de
# /alerts). «info» no es elegible: es el suelo del triaje para ruido
# caducado, no una prioridad que se pida. El defecto es «medium» en
# todas las superficies (formulario, API y modelo): una regla nueva no
# nace crítica/alta ni alimenta «por revisar» hasta que el usuario lo
# elige expresamente.
RULE_SEVERITIES = frozenset({"critical", "high", "medium", "low"})
DEFAULT_RULE_SEVERITY = "medium"


def _validate_severity(severity: str) -> str:
    if severity not in RULE_SEVERITIES:
        raise ValueError(f"Unsupported alert severity: {severity!r}")
    return severity


def _validate_condition(rule_type: str, operator: str, value: Any) -> tuple[str, Any]:
    """Operador y umbral que se guardan para ``rule_type`` (o ``ValueError``).

    La usan el alta y la edicion: una regla editada no puede quedar con un
    umbral que el evaluador nunca cumpliria, igual que una recien creada.
    """
    if rule_type in {"news", "earnings"}:
        return ">", 0
    if rule_type in _COMPOUND_RULE_TYPES:
        # La comparación real la hace alert_conditions sobre los cierres;
        # el motor solo ve 1 (se cumple) o 0 (no se cumple).
        return "==", 1
    if operator not in _OPERATORS:
        # A rule created with an unknown operator can never fire and always
        # reports `matched: false`, which reads as "the threshold was not
        # reached" rather than "this rule is broken".
        raise ValueError(
            f"Unsupported alert operator: {operator!r}. "
            f"Expected one of {sorted(_OPERATORS)}."
        )
    if _is_non_finite(value):
        # NaN/Infinity parse as Decimal but ordering comparisons with NaN raise
        # InvalidOperation inside evaluate_all and one such rule would abort the
        # whole evaluation pass; a threshold that is not a finite number is
        # meaningless for every operator.
        raise ValueError(f"Alert threshold must be a finite number: {value!r}")
    if rule_type in _NUMERIC_RULE_TYPES and _numeric_threshold(value) is None:
        # Un umbral de texto en una regla de precio/cambio nunca puede
        # cumplirse (``_matches`` no ordena texto): se rechaza al crearla.
        raise ValueError(f"Alert threshold must be a number: {value!r}")
    return operator, value


def _rule_name(ticker: str, rule_type: str, operator: str, value: Any) -> str:
    """Nombre visible de la regla (y clave del UNIQUE tenant+compania+nombre)."""
    return f"{ticker}: {rule_type} {operator} {value}"[:300]


def _display_rule_name(rule: AlertRule, ticker: str, language: str) -> str:
    """Compact new notifications without changing rule identity or evaluation."""
    condition = rule.condition or {}
    operator = condition.get("operator")
    value = condition.get("value")
    if rule.rule_type not in _NUMERIC_RULE_TYPES or not isinstance(operator, str) or operator not in _OPERATORS:
        return rule.name
    if _numeric_threshold(value) is None:
        return rule.name
    exact = Decimal(str(value).strip())
    size = abs(exact)
    if 0 < size < Decimal("0.0001"):
        # Decimal place rounding would label a nonzero threshold as zero.
        return rule.name
    digits = 2 if size >= 100 else 3 if size >= 10 else 4
    compact = format_number_es(exact, digits)
    if compact is None:
        return rule.name
    ungrouped = compact.replace(".", "").replace(",", ".")
    if Decimal(ungrouped) != exact:
        compact = f"≈{compact}"
    if language == "en":
        compact = compact.translate(str.maketrans(".,", ",."))
    return f"{ticker}: {rule.rule_type} {operator} {compact}"


def evidence_identity_for_observation(observation: dict, condition: dict | None) -> str | None:
    """Identidad de la evidencia que disparó la regla, o None.

    Auditoría 2026-12-16 (2.201 hechos abiertos, 729 reglas
    automáticas): la huella por ocurrencia (``trigger_count + 1``)
    creaba un hecho abierto nuevo cada vez que vencía el cooldown
    aunque la evidencia fuera la misma —el mismo cierre diario, el
    mismo artículo, el mismo dato financiero—. Con identidad de
    evidencia, el mismo hecho se refresca sin re-entregar ni reabrir;
    solo una evidencia nueva (otro cierre, otro artículo, otro dato)
    o un umbral editado por el usuario genera aviso nuevo.
    """
    kind = observation.get("kind")
    cond = condition or {}
    cond_key = f"{cond.get('operator')}:{cond.get('value')}"
    if kind == "market_price":
        if observation.get("market_price_id") is not None:
            return f"price:{observation['market_price_id']}:{cond_key}"
        if observation.get("position_id") is not None and observation.get("date"):
            return f"position:{observation['position_id']}:{observation['date']}:{cond_key}"
    elif kind == "price_change_percent":
        ids = observation.get("price_ids")
        if isinstance(ids, list) and len(ids) == 2:
            return f"price_change:{ids[0]}:{ids[1]}:{observation.get('basis')}:{cond_key}"
    elif kind == "news_event" and observation.get("news_event_id") is not None:
        return f"news:{observation['news_event_id']}"
    elif kind == "earnings_run" and observation.get("earnings_run_id") is not None:
        return f"earnings:{observation['earnings_run_id']}"
    elif kind == "financial_metric" and observation.get("financial_fact_id") is not None:
        return f"fact:{observation['financial_fact_id']}:{cond_key}"
    return None


def awaiting_session_price(
    ticker: str | None, latest_date: date, now: datetime
) -> date | None:
    """Sesión ya abierta sin precio guardado de esa sesión, o None.

    La frescura de pantalla (24 h desde el cierre) marca «fresh» el cierre
    de ayer durante toda la sesión de hoy. Para una regla de variación eso
    evaluaba en silencio el movimiento de AYER (ayer contra anteayer)
    mientras el de hoy —p. ej. +11 % intradía— no existía aún en
    ``market_prices`` porque el spot de hoy no había llegado: la tarjeta
    decía «evaluada» y no había aviso ni motivo visible.

    Si la sesión más reciente ya abrió (o cerró) y la última fila es de una
    sesión anterior, se devuelve esa sesión: no se compara hasta que llegue
    su precio (spot intradía o cierre oficial). Antes de la apertura, el
    último cierre completado sí es la variación vigente y se evalúa.
    Bolsa desconocida: None (comportamiento anterior, sin adivinar).
    """
    exchange = exchange_for_ticker(ticker)
    if exchange is None:
        return None
    moment = now.astimezone(UTC)
    for offset in range(-1, 8):
        day = moment.date() - timedelta(days=offset)
        try:
            bounds = session_bounds(exchange, day)
        except ValueError:
            return None
        if bounds is None:
            continue
        opened, _closed = bounds
        if opened <= moment:
            return day if latest_date < day else None
    return None


class AlertRuleService:
    def create(
        self,
        db: Session,
        company: Company,
        *,
        rule_type: str,
        operator: str,
        value: float | str,
        cooldown_seconds: int = 3600,
        spec: dict[str, Any] | None = None,
        severity: str = DEFAULT_RULE_SEVERITY,
    ) -> AlertRule:
        severity = _validate_severity(severity)
        operator, value = _validate_condition(rule_type, operator, value)
        condition, name, target = self._condition_payload(
            company.ticker, rule_type, operator, value, spec
        )
        rule = db.scalar(
            select(AlertRule).where(
                AlertRule.company_id == company.id,
                AlertRule.name == name,
            )
        )
        if rule is None:
            rule = AlertRule(company_id=company.id, name=name)
            db.add(rule)
        rule.rule_type = rule_type
        rule.condition = condition
        rule.target = target
        rule.severity = severity
        rule.channels = ["in_app"]
        settings = get_settings()
        if settings.telegram_enabled and settings.telegram_bot_token and settings.telegram_chat_id:
            rule.channels.append("telegram")
        rule.active = True
        rule.cooldown_seconds = max(0, cooldown_seconds)
        rule.metadata_ = {"ticker": company.ticker, "source": "user"}
        db.commit()
        db.refresh(rule)
        return rule

    def update(
        self,
        db: Session,
        rule: AlertRule,
        *,
        company: Company,
        rule_type: str,
        operator: str,
        value: float | str,
        channels: list[str],
        active: bool,
        spec: dict[str, Any] | None = None,
        severity: str | None = None,
    ) -> AlertRule:
        """Edita una regla existente sin pasar por el alta.

        La fusion de campos la hace la ruta (PATCH parcial); aqui llegan los
        valores finales y se validan con las MISMAS reglas que ``create``.
        ``company`` sale siempre de ``resolve_company`` en la ruta: la regla no
        cambia de tenant (se cargo con el filtro de la sesion) ni acepta un
        ``company_id`` del cliente.
        """
        if severity is not None:
            severity = _validate_severity(severity)
        operator, value = _validate_condition(rule_type, operator, value)
        unknown = sorted(set(channels) - _RULE_CHANNELS)
        if unknown:
            raise ValueError(f"Unsupported alert channel: {unknown[0]!r}")
        condition, name, target = self._condition_payload(
            company.ticker, rule_type, operator, value, spec
        )
        rule.company_id = company.id
        rule.name = name
        rule.rule_type = rule_type
        rule.condition = condition
        rule.target = target
        # La app siempre es un canal de la regla: sin el, la regla no tendria
        # donde verse aunque el motor la evaluase.
        rule.channels = ["in_app", *[c for c in dict.fromkeys(channels) if c != "in_app"]]
        # Ausente = conservar la guardada (silenciar/reactivar pasa por
        # aquí y no debe resetear la severidad elegida a un defecto).
        if severity is not None:
            rule.severity = severity
        rule.active = active
        rule.metadata_ = {**(rule.metadata_ or {}), "ticker": company.ticker}
        db.commit()
        db.refresh(rule)
        return rule

    @staticmethod
    def _condition_payload(
        ticker: str,
        rule_type: str,
        operator: str,
        value: Any,
        spec: dict[str, Any] | None,
    ) -> tuple[dict[str, Any], str, dict[str, Any]]:
        """(condition, nombre visible, target) del alta y la edición.

        En reglas compuestas el nombre es la descripción normalizada de la
        condición: crear dos veces la misma alerta cae en la misma fila
        (UNIQUE tenant+compañía+nombre), sin duplicados.
        """
        if rule_type in _COMPOUND_RULE_TYPES:
            normalized = normalize_condition(spec)
            if normalized["kind"] != rule_type:
                raise ValueError(
                    "La condición no coincide con el tipo de alerta elegido"
                )
            description = describe_condition(normalized)
            name = f"{ticker}: {description[0].upper()}{description[1:]}"[:300]
            condition = {"operator": "==", "value": 1, "spec": normalized}
            return condition, name, {"kind": "compound_condition"}
        return (
            {"operator": operator, "value": value},
            _rule_name(ticker, rule_type, operator, value),
            AlertRuleService._target(rule_type),
        )

    def evaluate_all(
        self,
        db: Session,
        *,
        skip_closed_markets: bool = False,
        market_day: date | None = None,
    ) -> list[dict[str, Any]]:
        # Los criterios medibles de las tesis entran como reglas
        # `thesis_invalidation` antes de la pasada: mismo evaluador, mismo
        # cooldown y misma entrega por canales que el resto de reglas (en
        # _evaluate_all).

        # El mapa de identidad de la sesion es debil: cada Company y cada
        # ThesisVersion que se suelta tras usarse se borra de el, y el
        # siguiente ``db.get`` de la misma fila vuelve a hacer SELECT (una por
        # regla: con 200 tesis x 3 criterios eran 800 lecturas de companies y
        # 600 de thesis_versions, cada una con todo el texto de la tesis).
        # Retener lo cargado durante la pasada deja que ``db.get`` lo
        # encuentre en el mapa: mismas filas, misma sesion, menos consultas.
        loaded: list[Any] = []

        def _keep_loaded(_session: Session, instance: Any) -> None:
            loaded.append(instance)

        event.listen(db, "loaded_as_persistent", _keep_loaded)
        try:
            return self._evaluate_all(
                db, skip_closed_markets=skip_closed_markets, market_day=market_day
            )
        finally:
            event.remove(db, "loaded_as_persistent", _keep_loaded)
            loaded.clear()

    def _evaluate_all(
        self,
        db: Session,
        *,
        skip_closed_markets: bool,
        market_day: date | None,
    ) -> list[dict[str, Any]]:
        from app.services.thesis_invalidation_rules import sync_all_thesis_rules

        # A15 flujos: ni la sincronización de criterios de tesis ni una regla
        # que revienta pueden tumbar la pasada entera. Sin aislamiento, una
        # regla envenenada abortaba el bucle antes del commit final, las
        # reglas siguientes nunca se evaluaban y la pasada de los 5 minutos
        # repetía el mismo fallo para siempre (ninguna alerta disparaba).
        try:
            sync_all_thesis_rules(db, incremental=True)
        except Exception:
            logger.exception("thesis rule sync failed; evaluating existing rules")
            db.rollback()
        rules = list(
            db.scalars(
                select(AlertRule)
                .where(AlertRule.active.is_(True))
                .order_by(AlertRule.id)
            ).all()
        )
        # Con ``skip_closed_markets`` (la pasada periódica del scheduler) las
        # reglas de precio no se evalúan un día sin sesión en la bolsa del
        # ticker (festivo de Madrid, Londres o la NYSE, fin de semana); la regla
        # queda como estaba. «Hoy» es el día de Madrid del usuario.
        market_day = market_day or local_today()
        # Ultimos 2 cierres de TODA compania con regla de precio en UNA
        # consulta (funcion ventana: mismo orden date desc y tope 2 por
        # compania que el SELECT por regla). Cada regla de precio repetia
        # esa lectura cada 5 min; con 600 reglas eran 600 SELECTs.
        price_company_ids = {
            rule.company_id
            for rule in rules
            if str((rule.target or {}).get("kind") or "") in _PRICE_KINDS
            and rule.company_id is not None
        }
        prices_by_company: dict[int, list[MarketPrice]] = {}
        companies: dict[int, Company | None] = {}
        for batch in sql_in_chunks(sorted(price_company_ids)):
            # Retener las fichas para que evaluate / _listing las encuentren
            # en la sesión: un SELECT por lote, no por empresa con regla.
            for company in db.scalars(select(Company).where(Company.id.in_(batch))):
                companies[company.id] = company
            rn = func.row_number().over(
                partition_by=MarketPrice.company_id, order_by=desc(MarketPrice.date)
            ).label("rn")
            # Filtrar antes del ranking: una fila de mañana no debe ocupar
            # uno de los dos huecos necesarios para calcular la variación.
            sub = select(MarketPrice.id.label("pid"), rn).where(
                MarketPrice.company_id.in_(batch),
                MarketPrice.date <= date.today(),
            ).subquery()
            for price in db.scalars(
                select(MarketPrice)
                .where(MarketPrice.id.in_(select(sub.c.pid).where(sub.c.rn <= 2)))
                .order_by(MarketPrice.company_id, desc(MarketPrice.date))
            ).all():
                prices_by_company.setdefault(price.company_id, []).append(price)
            for company_id in batch:
                prices_by_company.setdefault(company_id, [])
        # Splits de todas las companias con regla de precio en UNA consulta:
        # la guarda de base tras split no puede ser un SELECT por regla.
        splits_by_company = (
            split_events_by_company(db, sorted(price_company_ids))
            if price_company_ids else {}
        )
        for company_id in price_company_ids:
            splits_by_company.setdefault(company_id, [])
        results: list[dict[str, Any]] = []
        for rule in rules:
            kind = str((rule.target or {}).get("kind") or "")
            if skip_closed_markets and kind in (_PRICE_KINDS | {"compound_condition"}) and rule.company_id is not None:
                if rule.company_id not in companies:
                    companies[rule.company_id] = db.get(Company, rule.company_id)
                company = companies[rule.company_id]
                if company is not None and ticker_market_closed(company.ticker, market_day):
                    results.append({
                        "rule_id": rule.id,
                        "status": "skipped_market_closed",
                        "matched": False,
                        "market_day": market_day.isoformat(),
                    })
                    continue
            rule_id = rule.id
            try:
                results.append(
                    self.evaluate(db, rule, commit=False, _prices=prices_by_company, _splits=splits_by_company)
                )
            except Exception as exc:
                # Aislamiento por regla: se deshace solo el trabajo sin
                # confirmar (lo ya disparado y despachado lo confirmó el
                # commit interno de NotificationService.dispatch) y la
                # pasada sigue con el resto. El estado de error queda en la
                # regla para que /alerts lo enseñe, no solo en el log.
                logger.exception("alert rule %s evaluation failed", rule_id)
                db.rollback()
                results.append({
                    "rule_id": rule_id,
                    "status": "error",
                    "matched": False,
                    "error": type(exc).__name__,
                })
                try:
                    failed_rule = db.get(AlertRule, rule_id)
                    if failed_rule is not None:
                        failed_rule.last_result = results[-1]
                        failed_rule.last_evaluated_at = datetime.now(UTC)
                        db.commit()
                except Exception:
                    logger.exception(
                        "could not record alert rule %s error state", rule_id
                    )
                    db.rollback()
        db.commit()
        return results

    def evaluate(
        self,
        db: Session,
        rule: AlertRule,
        *,
        commit: bool = True,
        _prices: dict[int, list[MarketPrice]] | None = None,
        _splits: dict[int, list[tuple[date, Decimal]]] | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        snoozed_until = self.snoozed_until(rule)
        if snoozed_until is not None and snoozed_until > now:
            # Silenciada por el usuario: no se compara ni se escribe estado. El
            # silencio vive en metadata.snoozed_until (sin migracion); al
            # caducar, la siguiente pasada evalua con normalidad.
            return {
                "rule_id": rule.id,
                "status": "snoozed",
                "snoozed_until": snoozed_until.isoformat(),
            }
        if rule.rule_type in _COMPOUND_RULE_TYPES and not getattr(
            get_settings(), "alertas_combinadas_enabled", False
        ):
            # Flag apagado: la regla guardada no se evalúa ni avisa.
            return {
                "rule_id": rule.id,
                "status": "skipped_flag_off",
                "matched": False,
            }
        company = db.get(Company, rule.company_id)
        if company is None:
            rule.active = False
            result = {"rule_id": rule.id, "status": "disabled_missing_company"}
            rule.last_result = result
            if commit:
                db.commit()
            return result

        observed, observation = self._observe(db, rule, _prices=_prices, _splits=_splits)
        event_kind = observation.get("kind") in _EVENT_KINDS
        stale_observation = observation.get("status") == "stale"
        session_gap = observation.get("status") == "session_gap"
        insufficient_observation = observation.get("status") == "insufficient_history"
        split_basis_unknown = observation.get("status") == "split_basis_unknown"
        awaiting_observation = observation.get("status") == "awaiting_session_price"
        matched = False if stale_observation or session_gap or insufficient_observation or split_basis_unknown or awaiting_observation else self._matches(
            observed,
            str((rule.condition or {}).get("operator") or "=="),
            (rule.condition or {}).get("value"),
        )
        cooldown_until = (
            self._aware(rule.last_triggered_at)
            + timedelta(seconds=rule.cooldown_seconds)
            if rule.last_triggered_at
            else None
        )
        cooldown_active = bool(cooldown_until and cooldown_until > now)
        triggered = bool(matched and not cooldown_active)
        # Triage Jev de la alerta: 1 sola llamada por alerta DISPARADA (nunca por
        # evaluación). Coste ~$0.042/MTok in. Fallback: sin TYPESAFE_API_KEY o
        # ante cualquier error, la alerta se emite igual sin `jev_urgency`.
        jev_urgency: dict | None = None
        if triggered:
            # Idioma guardado del usuario (Ajustes); sin preferencia, espanol como siempre.
            language = generation_language(db)
            currency_suffix = (
                f" {company.currency}"
                if observation.get("kind") == "market_price" and getattr(company, "currency", None)
                else ""
            )
            alert_title = _display_rule_name(rule, company.ticker, language)
            alert_message = (
                f"{company.ticker}: rule «{alert_title}» was met (observed value: {observed}{currency_suffix})."
                if language == "en"
                else f"{company.ticker}: se cumplió la regla «{alert_title}» "
                f"(valor observado: {observed}{currency_suffix})."
            )
            if observation.get("kind") == "compound_condition":
                spec = (rule.condition or {}).get("spec") or {}
                description = describe_condition(spec, language)
                alert_title = (
                    f"{company.ticker}: {description[0].upper()}{description[1:]}"
                )
                lines = evidence_lines(observation.get("result") or {}, language)
                source = observation.get("source") or ""
                date_text = observation.get("date") or ""
                if language == "en":
                    lines.append(
                        f"Daily closes to {date_text} · Source: {source}."
                        if source else f"Daily closes to {date_text}."
                    )
                else:
                    lines.append(
                        f"Cierres diarios hasta el {date_text} · Fuente: {source}."
                        if source else f"Cierres diarios hasta el {date_text}."
                    )
                alert_message = f"{alert_title}. " + " ".join(lines)
            if observation.get("kind") == "thesis_metric":
                from app.services.thesis_invalidation_rules import (
                    alert_message as thesis_alert_message,
                )
                from app.services.thesis_invalidation_rules import (
                    alert_title as thesis_alert_title,
                )

                alert_message = thesis_alert_message(
                    company, rule, observed, language, observation
                )
                alert_title = thesis_alert_title(company, rule, language)
            news_event = None
            if observation.get("kind") == "news_event" and observation.get("news_event_id"):
                news_event = db.get(NewsEvent, observation["news_event_id"])
            if news_event is not None:
                # La alerta cita la noticia concreta (titular de la fuente), no "valor observado: 1".
                alert_message = (
                    f"{company.ticker}: new news for rule «{rule.name}»: {news_event.title.strip()}"
                    if language == "en"
                    else f"{company.ticker}: noticia nueva para la regla «{rule.name}»: "
                    f"{news_event.title.strip()}"
                )
            try:
                from app.services.jev_triage_service import (
                    classify_urgency_sync,
                    jev_metadata,
                )

                jev_urgency = jev_metadata(classify_urgency_sync(alert_message))
            except Exception:  # noqa: BLE001 — Jev best-effort, nunca rompe alertas
                jev_urgency = None
            # P9 alertas inteligentes: cuan raro es el movimiento de hoy
            # frente al historico propio (prioriza, no suprime ni crea).
            anomaly = None
            if observation.get("kind") in ("market_price", "price_change_percent"):
                try:
                    closes = [
                        float(row.close)
                        for row in db.scalars(
                            select(MarketPrice)
                            .where(
                                MarketPrice.company_id == rule.company_id,
                                MarketPrice.date <= date.today(),
                            )
                            .order_by(desc(MarketPrice.date))
                            .limit(62)
                        ).all()
                        if row.close is not None
                    ][::-1]
                    changes = daily_changes_pct(closes)
                    if changes:
                        anomaly = score_move(changes[-1], changes[:-1])
                except Exception:  # noqa: BLE001 - anomalia best-effort, nunca rompe la alerta
                    anomaly = None
            alert_metadata: dict[str, Any] = {
                "alert_rule_id": rule.id,
                "condition": rule.condition,
                "target": rule.target,
                "observation": observation,
                **({"anomaly": anomaly} if anomaly is not None else {}),
            }
            # Origen de la regla en la propia alerta: si la regla se
            # borra, el triaje sigue sabiendo si era del usuario o
            # automática (sin sello, toda alerta de regla contaba como
            # «regla explícita» y su ruido nunca caducaba).
            rule_source = (rule.metadata_ or {}).get("source")
            if isinstance(rule_source, str) and rule_source.strip():
                alert_metadata["rule_source"] = rule_source.strip()
            if language != "es":
                alert_metadata["language"] = language
            if news_event is not None:
                alert_metadata["news_event_id"] = news_event.id
                if news_event.url:
                    alert_metadata["source_url"] = news_event.url
            # Tesis viva: la fuente exacta del hecho que disparo el criterio
            # viaja en metadata.source_url, que la ruta de alertas ya expone
            # como source_url (F172). Sin fuente conocida no se inventa.
            if observation.get("kind") == "thesis_metric" and observation.get("source_url"):
                alert_metadata["source_url"] = observation["source_url"]
            # Correlación para el digest visual. No suprime la entrega:
            # una similitud de texto no prueba que dos fuentes sean idénticas.
            # nosemgrep: gerarai-broad-except-pass -- marca opcional de Jev (best-effort); no decide la alerta
            try:
                from app.services.jev_gates import DIGEST_CRITERIA, mark_only
                previous = db.scalar(select(ResearchAlert).where(
                    ResearchAlert.company_id == company.id,
                    ResearchAlert.status == "open",
                    ResearchAlert.created_at >= now - timedelta(days=1),
                ).order_by(ResearchAlert.created_at.desc()).limit(1))
                if previous:
                    mark = mark_only("alert_digest", f"CURRENT: {alert_message}\nPREVIOUS: {previous.message}",
                        "Are these the same dated fact or distinct facts? Tag only; never suppress an alert.",
                        DIGEST_CRITERIA)
                    if mark:
                        alert_metadata["jev_digest"] = {**mark, "related_alert_id": previous.id}
            except Exception:  # noqa: BLE001
                pass
            if jev_urgency is not None:
                alert_metadata["jev_urgency"] = jev_urgency
            # Huella: por ocurrencia en reglas de precio/noticias (F374: tras
            # el cooldown un nuevo cruce avisa otra vez), pero por EVIDENCIA
            # en criterios de tesis: el mismo hecho anual o el mismo cierre
            # no es un suceso nuevo cada dia (cero duplicados, tesis viva).
            # Una prueba nueva (otro periodo/cierre) si genera aviso nuevo.
            fingerprint_parts = [
                "alert_rule",
                str(rule.id),
                str((rule.trigger_count or 0) + 1),
            ]
            thesis_identity = evidence_identity_for_observation(
                observation, rule.condition
            )
            if thesis_identity is not None:
                fingerprint_parts = ["alert_rule", str(rule.id), thesis_identity]
                alert_metadata["evidence_identity"] = thesis_identity
            if observation.get("kind") == "compound_condition" and observation.get("date"):
                # Misma evidencia (mismo cierre) no avisa dos veces aunque
                # el cooldown caduque antes del siguiente cierre.
                thesis_identity = f"compound:{observation['date']}"
                fingerprint_parts = ["alert_rule", str(rule.id), thesis_identity]
                alert_metadata["evidence_identity"] = thesis_identity
            if observation.get("kind") == "thesis_metric":
                from app.services.thesis_invalidation_rules import evidence_identity

                thesis_identity = evidence_identity(observation)
                if thesis_identity is not None:
                    fingerprint_parts = ["alert_rule", str(rule.id), thesis_identity]
                    alert_metadata["evidence_identity"] = thesis_identity
            review_alerts = ReviewAlertService()
            existing_alert = db.scalar(
                select(ResearchAlert).where(
                    ResearchAlert.fingerprint
                    == review_alerts.fingerprint_for(db, fingerprint_parts)
                )
            )
            # Misma evidencia ya avisada: se refresca la fila pero no se
            # re-entrega ni se reabre. La decision del usuario sobre esa
            # prueba (reconocida o cerrada en la tarjeta de cambio) es
            # terminal para esa evidencia; solo una prueba nueva avisa otra
            # vez. emit_alert reabriria una alerta resuelta, asi que el
            # refresco se hace aqui sin tocar su estado.
            already_delivered = thesis_identity is not None and existing_alert is not None
            if already_delivered:
                assert existing_alert is not None
                existing_alert.message = alert_message
                existing_alert.severity = rule.severity
                existing_alert.metadata_ = {
                    **(existing_alert.metadata_ or {}),
                    **alert_metadata,
                }
                # Sin rejuvenecer: la evidencia es la misma, así que la
                # antigüedad del hecho sigue contando para el decaimiento
                # de severidad y la poda del backlog (antes cada pasada
                # tras el cooldown reseteaba last_triggered_at y el hecho
                # nunca envejecía ni era archivable).
                alert = existing_alert
            else:
                alert = review_alerts.emit_alert(
                    db,
                    company_id=company.id,
                    alert_type=rule.rule_type,
                    severity=rule.severity,
                    title=alert_title,
                    message=alert_message,
                    fingerprint_parts=fingerprint_parts,
                    channels=rule.channels,
                    metadata=alert_metadata,
                )
            # Deliver on the channels the rule asked for. `emit_alert` only
            # records the alert; the only caller of `NotificationService
            # .dispatch` was the manual `POST /alerts/{id}/dispatch` endpoint,
            # so a user who configured Telegram for their rules never received
            # anything until they found the alert in the UI and pressed
            # "dispatch" by hand. Two implementations of the same "deliver on
            # these channels" contract existed and only one was wired.
            deliveries = (
                {}
                if already_delivered
                else NotificationService().dispatch(db, alert)
            )
            if deliveries:
                alert_metadata["deliveries"] = deliveries
                alert.metadata_ = {**(alert.metadata_ or {}), "deliveries": deliveries}
            rule.last_triggered_at = now
            rule.trigger_count += 1
        result = {
            "rule_id": rule.id,
            "status": (
                "triggered"
                if triggered
                else "skipped_stale_observation"
                if stale_observation
                else "skipped_session_gap"
                if session_gap
                else "skipped_insufficient_history"
                if insufficient_observation
                else "skipped_split_basis_unknown"
                if split_basis_unknown
                else "skipped_awaiting_session_price"
                if awaiting_observation
                else "evaluated"
            ),
            "matched": bool(matched),
            "cooldown_active": cooldown_active,
            "observed": self._json_value(observed),
            "observation": observation,
            "jev_urgency": jev_urgency,
        }
        if event_kind:
            self._advance_event_cursor(
                rule, now, observation, pending=bool(matched and not triggered)
            )
        rule.last_evaluated_at = now
        rule.last_value = None if observed is None else str(observed)[:160]
        rule.last_result = result
        if commit:
            db.commit()
            db.refresh(rule)
        return result

    @staticmethod
    def _listing(db: Session, rule: AlertRule) -> tuple[str | None, str | None]:
        """(bolsa, ticker) de la empresa de la regla, para la hora de cierre."""
        company = db.get(Company, rule.company_id) if rule.company_id is not None else None
        return (company.exchange, company.ticker) if company is not None else (None, None)

    def _observe(
        self,
        db: Session,
        rule: AlertRule,
        *,
        _prices: dict[int, list[MarketPrice]] | None = None,
        _splits: dict[int, list[tuple[date, Decimal]]] | None = None,
    ) -> tuple[Any, dict[str, Any]]:
        kind = str((rule.target or {}).get("kind") or "")

        def _latest_prices() -> list[MarketPrice]:
            # Con precarga de evaluate_all: [] = compania SIN cierres (la
            # consulta original devolvia lo mismo); sin precarga, consulta.
            if _prices is not None and rule.company_id in _prices:
                return _prices[rule.company_id]
            return list(
                db.scalars(
                    select(MarketPrice)
                    .where(
                        MarketPrice.company_id == rule.company_id,
                        MarketPrice.date <= date.today(),
                    )
                    .order_by(desc(MarketPrice.date))
                    .limit(2)
                ).all()
            )

        def _split_basis_unknown(price_date: date) -> bool:
            # Split ya efectivo despues del ultimo cierre guardado: ese cierre
            # puede estar en la base vieja (sin refresco) o ya ajustado por el
            # proveedor (refresco antes de la primera sesion nueva), y la serie
            # de velas de la ficha ya va en base nueva. Compararlo con el
            # umbral disparaba (o callaba) la alerta por el ratio del split, no
            # por el precio. Misma abstencion que la valoracion
            # (split_after_price): sin observacion hasta un cierre posterior.
            if rule.company_id is None:
                return False
            if _splits is not None and rule.company_id in _splits:
                events = _splits[rule.company_id]
            else:
                events = split_events_by_company(db, [rule.company_id]).get(rule.company_id, [])
            return split_after_price(events, price_date, date.today())

        if kind == "market_price":
            prices = _latest_prices()
            if prices:
                if _split_basis_unknown(prices[0].date):
                    return None, {
                        "kind": kind,
                        "status": "split_basis_unknown",
                        "market_price_id": prices[0].id,
                        "date": prices[0].date.isoformat(),
                        "source": prices[0].source or "",
                        "basis": close_basis(prices[0].source),
                    }
                if not _valid_quote(prices[0].close):
                    return None, {"kind": kind, "status": "missing", "market_price_id": prices[0].id}
                age_days = (date.today() - prices[0].date).days
                # El umbral se pide «en <divisa de la empresa>» (ficha): el
                # cierre va a esa misma unidad. TSCO.L cotiza en GBp y reporta
                # en GBP: comparar 250,5 peniques con «3 GBP» disparaba al
                # instante. Otra divisa sin tipo FX: sin observacion.
                observed = self._price_in_threshold_unit(
                    db, rule, Decimal(prices[0].close), unit=prices[0].quote_currency, on=prices[0].date
                )
                if observed is None:
                    return None, {"kind": kind, "status": "mixed_units", "date": prices[0].date.isoformat()}
                return observed, {
                    "kind": kind,
                    "market_price_id": prices[0].id,
                    "date": prices[0].date.isoformat(),
                    # Serie declarada: cierre oficial canonico o foto spot.
                    # Sin esto la tarjeta rotulaba «cierre del {fecha}» un
                    # precio de otra serie que la ficha (ASTS 23,02 vs 59,71).
                    "source": prices[0].source or "",
                    "basis": close_basis(prices[0].source),
                    "quote_currency": prices[0].quote_currency,
                    "age_days": age_days,
                    "status": (
                        "stale"
                        if close_is_stale(
                            prices[0].date,
                            self._listing(db, rule)[0],
                            get_settings().market_price_max_age_days,
                            ticker=self._listing(db, rule)[1],
                        )
                        else "fresh"
                    ),
                }
            position = db.scalar(
                select(Position)
                .where(
                    Position.company_id == rule.company_id,
                    Position.as_of <= date.today(),
                    Position.valuation_hold_reason.is_(None),
                )
                .order_by(desc(Position.as_of))
                .limit(1)
            )
            if position is not None and position.company_id in trade_price_fallbacks(
                db, [position], tenant_id=position.tenant_id
            ):
                # Sin cotización real: el «precio» de la posición es el de tu
                # propia compra/venta (auditoría A3), no un precio de mercado.
                # Con él, «avísame si baja de 13» saltaba nada más comprar a 12,50.
                return None, {"kind": kind, "status": "missing", "position_id": position.id}
            if position is None or position.market_price is None:
                return None, {"kind": kind, "status": "missing"}
            raw_price = Decimal(position.market_price)
            if not _valid_quote(raw_price):
                return None, {"kind": kind, "status": "missing", "position_id": position.id}
            position_price = self._price_in_threshold_unit(
                db, rule, raw_price, unit=position.currency, on=position.as_of
            )
            if position_price is None:
                return None, {"kind": kind, "status": "mixed_units", "position_id": position.id}
            return (
                position_price,
                {
                    "kind": kind,
                    "position_id": position.id,
                    "date": position.as_of.isoformat(),
                    "age_days": (date.today() - position.as_of).days,
                    "status": (
                        "stale"
                        if close_is_stale(
                            position.as_of,
                            self._listing(db, rule)[0],
                            get_settings().market_price_max_age_days,
                            ticker=self._listing(db, rule)[1],
                        )
                        else "fresh"
                    ),
                },
            )
        if kind == "price_change_percent":
            prices = _latest_prices()
            if len(prices) < 2:
                return None, {"kind": kind, "status": "missing_two_prices"}
            latest, previous = prices
            company = db.get(Company, rule.company_id)
            # La regla es una variacion de UNA sesion: si entre los dos ultimos
            # cierres guardados falta alguna sesion de la bolsa (no un festivo),
            # el cociente es un movimiento de varias sesiones presentado como
            # diario. Sin observacion hasta tener dos sesiones consecutivas.
            gap = missing_sessions(db, company, previous.date, latest.date)
            if gap:
                return None, {
                    "kind": kind,
                    "status": "session_gap",
                    "latest_date": latest.date.isoformat(),
                    "previous_date": previous.date.isoformat(),
                    "missing_sessions": [day.isoformat() for day in gap],
                }
            # Cierres ajustados cuando ambas filas los traen: un split o una
            # distribución entre las dos sesiones no es un movimiento de precio
            # (200 -> 110 tras un split 2:1 es +10 %, no -45 %). Mismo criterio
            # que el digest de cartera (portfolio_moves_service). Sin ajuste en
            # alguna fila se usa el cierre cotizado, como hasta ahora.
            if _valid_quote(latest.adj_close) and _valid_quote(previous.adj_close):
                current_value, previous_value = latest.adj_close, previous.adj_close
                basis = "adj_close"
            else:
                current_value, previous_value = latest.close, previous.close
                basis = "close"
            if basis == "close" and _split_basis_unknown(latest.date):
                # Sin adj_close en ambas filas el cociente mezcla bases si un
                # split es efectivo tras el ultimo cierre: abstencion, como
                # en market_price. Con adj_close la serie ya va ajustada.
                return None, {
                    "kind": kind,
                    "status": "split_basis_unknown",
                    "latest_date": latest.date.isoformat(),
                    "previous_date": previous.date.isoformat(),
                    "basis": basis,
                    "sources": [latest.source or "", previous.source or ""],
                }
            if not _valid_quote(previous_value) or not _valid_quote(current_value):
                return None, {"kind": kind, "status": "missing_two_prices"}
            # Cada cierre en la divisa principal de SU cotizacion (70 GBp y
            # 0,71 GBP son 0,70 y 0,71 GBP): mezclar peniques y libras daba
            # -99 % o +9.900 % y disparaba la alerta. Dos monedas distintas
            # no son un movimiento de precio.
            # Misma etiqueta de unidad (o ambas sin etiqueta, filas legacy): el
            # cociente no depende de la unidad y se usa tal cual.
            if company is not None and latest.quote_currency != previous.quote_currency:
                current_listed = listing_price(
                    Decimal(current_value), quote_currency=latest.quote_currency, company=company
                )
                previous_listed = listing_price(
                    Decimal(previous_value), quote_currency=previous.quote_currency, company=company
                )
                if (
                    current_listed is None
                    or previous_listed is None
                    or current_listed[1] != previous_listed[1]
                ):
                    return None, {"kind": kind, "status": "mixed_units", "basis": basis}
                current_value, previous_value = current_listed[0], previous_listed[0]
                if previous_value == 0:
                    return None, {"kind": kind, "status": "missing_two_prices"}
            # Sesión de hoy ya abierta y sin fila suya: el cociente sería el
            # movimiento de la sesión anterior presentado como vigente. Se
            # declara la espera (visible en la tarjeta) en vez de evaluar
            # ayer como «fresh» por la ventana de 24 h. Un cierre realmente
            # antiguo sigue siendo stale, que manda sobre la espera.
            stale = close_is_stale(
                prices[0].date,
                company.exchange if company is not None else None,
                get_settings().market_price_max_age_days,
                ticker=company.ticker if company is not None else None,
            )
            if not stale:
                session_day = awaiting_session_price(
                    company.ticker if company is not None else None,
                    prices[0].date,
                    datetime.now(UTC),
                )
                if session_day is not None:
                    return None, {
                        "kind": kind,
                        "status": "awaiting_session_price",
                        "latest_date": prices[0].date.isoformat(),
                        "previous_date": prices[1].date.isoformat(),
                        "session_date": session_day.isoformat(),
                        "basis": basis,
                        "sources": [prices[0].source or "", prices[1].source or ""],
                        "series_basis": close_basis(prices[0].source),
                    }
            change = (Decimal(current_value) / Decimal(previous_value) - 1) * 100
            age_days = (date.today() - prices[0].date).days
            return change, {
                "kind": kind,
                "price_ids": [prices[0].id, prices[1].id],
                "latest_date": prices[0].date.isoformat(),
                "basis": basis,
                "sources": [prices[0].source or "", prices[1].source or ""],
                "series_basis": close_basis(prices[0].source),
                "age_days": age_days,
                "status": "stale" if stale else "fresh",
            }
        # Los eventos usan un cursor propio: avanzar last_evaluated_at durante el
        # cooldown consumia el evento sin avisar de el.
        since = (
            self._event_cursor(rule)
            or self._aware(rule.last_evaluated_at)
            or self._aware(rule.created_at)
        )
        if kind == "news_event":
            from app.services.news_identity import equivalent_news_alert

            statement = (
                select(NewsEvent)
                .where(NewsEvent.company_id == rule.company_id,
                       NewsEvent.event_type != "ownership_disclosure")
                .order_by(desc(NewsEvent.created_at), desc(NewsEvent.id))
                .limit(_NEWS_CANDIDATES)
            )
            if since:
                statement = statement.where(NewsEvent.created_at > since)
            # La más reciente que se pueda citar. Antes solo se miraba la última:
            # si esa venía sin titular o ya la había avisado otra vía, no saltaba
            # nada, el cursor avanzaba igual y una noticia anterior, nueva y con
            # titular, se perdía para siempre.
            suppressed = False
            for event in db.scalars(statement):
                # Sin titular verificable no hay nada que citar.
                if not (event.title or "").strip():
                    continue
                # Opinión/lista no dispara la regla de noticias: no es un
                # hecho nuevo de la empresa (auditoría 2026-12-16).
                from app.services.news_relevance import opinion_list_rumor_reason

                headline = (event.metadata_ or {}).get("source_headline") or event.title
                genre = opinion_list_rumor_reason(
                    headline if isinstance(headline, str) else event.title
                )
                if genre is not None and genre[0] in ("opinion", "list"):
                    continue
                if equivalent_news_alert(
                    db, company_id=rule.company_id, url=event.url, title=event.title
                ) is not None:
                    # Otra vía ya avisó de esta noticia: no se duplica el aviso.
                    suppressed = True
                    continue
                return 1, {"kind": kind, "news_event_id": event.id}
            if suppressed:
                return 0, {"kind": kind, "news_event_id": None, "suppressed": "duplicate_news"}
            return 0, {"kind": kind, "news_event_id": None}
        if kind == "earnings_run":
            statement = (
                select(EarningsRun)
                .where(EarningsRun.company_id == rule.company_id)
                .order_by(desc(EarningsRun.created_at))
                .limit(1)
            )
            if since:
                statement = statement.where(EarningsRun.created_at > since)
            run = db.scalar(statement)
            return (1 if run else 0), {
                "kind": kind,
                "earnings_run_id": run.id if run else None,
            }
        if kind == "compound_condition":
            return self._observe_compound(db, rule)
        if kind == "thesis_metric":
            from app.services.thesis_invalidation_rules import observe

            return observe(db, rule)
        if kind == "financial_metric":
            metric = str((rule.target or {}).get("metric") or "")
            fact = db.scalar(
                select(FinancialFact)
                .where(
                    FinancialFact.company_id == rule.company_id,
                    FinancialFact.metric == metric,
                )
                .order_by(desc(FinancialFact.fiscal_year), desc(FinancialFact.created_at))
                .limit(1)
            )
            return (
                (Decimal(fact.value), {"kind": kind, "financial_fact_id": fact.id})
                if fact
                else (None, {"kind": kind, "status": "missing"})
            )
        return None, {"kind": kind, "status": "unsupported_target"}

    def _observe_compound(
        self, db: Session, rule: AlertRule
    ) -> tuple[Any, dict[str, Any]]:
        """Evalúa la condición compuesta sobre los cierres guardados.

        Serie homogénea: ``adj_close`` solo si TODAS las filas usadas lo
        traen (un split no es un cruce ni una caída); una sola unidad de
        cotización o no se juzga. Sin sesiones bastantes o con el último
        cierre antiguo no hay observación que dispare.
        """
        try:
            spec = normalize_condition((rule.condition or {}).get("spec"))
        except ValueError:
            return None, {"kind": "compound_condition", "status": "invalid_spec"}
        needed = required_sessions(spec)
        rows = list(
            db.scalars(
                select(MarketPrice)
                .where(
                    MarketPrice.company_id == rule.company_id,
                    MarketPrice.date <= date.today(),
                )
                .order_by(desc(MarketPrice.date))
                .limit(needed + 5)
            ).all()
        )[::-1]
        rows = [row for row in rows if row.close is not None and row.close > 0]
        if not rows:
            return None, {
                "kind": "compound_condition",
                "status": "insufficient_history",
                "sessions": 0,
                "required_sessions": needed,
            }
        latest = rows[-1]
        units = {row.quote_currency for row in rows if row.quote_currency}
        if len(units) > 1:
            return None, {"kind": "compound_condition", "status": "mixed_units",
                          "date": latest.date.isoformat()}
        if all(row.adj_close is not None and row.adj_close > 0 for row in rows):
            closes = [float(row.adj_close) for row in rows]  # type: ignore[arg-type]
            basis = "adj_close"
        else:
            closes = [float(row.close) for row in rows]
            basis = "close"
        result = evaluate_condition(spec, closes)
        exchange, ticker = self._listing(db, rule)
        stale = close_is_stale(
            latest.date, exchange,
            get_settings().market_price_max_age_days, ticker=ticker,
        )
        observation: dict[str, Any] = {
            "kind": "compound_condition",
            "date": latest.date.isoformat(),
            "latest_date": latest.date.isoformat(),
            "source": latest.source or "",
            "basis": basis,
            "sessions": len(closes),
            "required_sessions": needed,
            "result": result,
            "status": (
                "stale" if stale
                else "insufficient_history" if result["matched"] is None
                else "fresh"
            ),
        }
        if result["matched"] is None:
            return None, observation
        return (1 if result["matched"] else 0), observation

    @staticmethod
    def _price_in_threshold_unit(
        db: Session, rule: AlertRule, value: Decimal, *, unit: str | None, on: date
    ) -> Decimal | None:
        """Precio en la divisa de la empresa, la unidad en la que se pide el umbral.

        Sin unidad declarada (filas legacy) o con la misma unidad, tal cual.
        """
        if not unit:
            return value
        company = db.get(Company, rule.company_id)
        if company is None:
            return value
        return close_in_company_currency(db, value, quote_currency=unit, company=company, on=on)

    @staticmethod
    def _matches(observed: Any, operator: str, expected: Any) -> bool:
        if observed is None:
            return False
        if operator not in _OPERATORS:
            return False
        try:
            left = Decimal(str(observed))
            right = Decimal(str(expected))
        except (InvalidOperation, TypeError, ValueError):
            # Not comparable as a number. Equality on the string form is
            # meaningful; ordering is not. The previous fallback compared
            # strings for every operator, so "1,234" < "1000" was decided by
            # ASCII order (',' is 0x2C, '0' is 0x30) and the SIGN of the
            # comparison silently inverted for any non-numeric value.
            if operator == "==":
                return str(observed) == str(expected)
            if operator == "!=":
                return str(observed) != str(expected)
            return False
        if not (left.is_finite() and right.is_finite()):
            # Legacy rows (created before the threshold was validated) or a
            # non-finite observation: ordering with NaN raises InvalidOperation.
            # Not comparable -> no match, never an exception for the whole pass.
            return False
        operations = {
            ">": lambda: left > right,
            "<": lambda: left < right,
            ">=": lambda: left >= right,
            "<=": lambda: left <= right,
            "==": lambda: left == right,
            "!=": lambda: left != right,
        }
        return bool(operations[operator]())

    @staticmethod
    def _target(rule_type: str) -> dict[str, Any]:
        return {
            "price_above": {"kind": "market_price"},
            "price_below": {"kind": "market_price"},
            "price_change": {"kind": "price_change_percent"},
            "news": {"kind": "news_event"},
            "earnings": {"kind": "earnings_run"},
        }[rule_type]

    @staticmethod
    def _event_cursor(rule: AlertRule) -> datetime | None:
        raw = (rule.metadata_ or {}).get("event_cursor")
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(str(raw))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @staticmethod
    def snoozed_until(rule: AlertRule) -> datetime | None:
        """Fin del silencio guardado en ``metadata.snoozed_until`` (o None).

        La columna no existe y anadirla seria una migracion solo para una
        fecha opcional: el metadata JSON ya viaja en ``AlertRuleOut`` y el
        backfill no hace falta. Un valor corrupto se ignora (la regla se
        evalua) en vez de tumbar la pasada entera.
        """
        raw = (rule.metadata_ or {}).get("snoozed_until")
        if not isinstance(raw, str) or not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    def _advance_event_cursor(
        self, rule: AlertRule, now: datetime, observation: dict[str, Any], *, pending: bool
    ) -> None:
        """Mueve el cursor de eventos solo si no queda un evento pendiente.

        Pendiente = coincide pero el cooldown impidio avisar: el cursor se queda
        donde estaba (o en el ultimo instante conocido) para verlo al acabar.
        """
        current = self._event_cursor(rule)
        if pending:
            if current is None:
                current = self._aware(rule.last_evaluated_at) or self._aware(rule.created_at)
            new = current
        else:
            new = now
        if new is None:
            return
        rule.metadata_ = {**(rule.metadata_ or {}), "event_cursor": new.isoformat()}

    @staticmethod
    def _aware(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value if value.tzinfo else value.replace(tzinfo=UTC)

    @staticmethod
    def _json_value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        return value
