"""Safe custom metrics and persistent, evidence-aware company screens."""

from __future__ import annotations

import ast
import logging
import math
import operator
import re
import threading
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, DecimalException
from typing import Any

import sqlalchemy as sa
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

_METRIC_COVERAGE_CACHE: dict[int | None, tuple[float, list[str]]] = {}
_METRIC_COVERAGE_LOCK = threading.Lock()
_METRIC_COVERAGE_TTL_SECONDS = 600.0
from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import (
    CalculatedMetric,
    Company,
    CustomMetricDefinition,
    FinancialFact,
    SavedScreen,
    SavedScreenMatch,
    WatchItem,
)
from app.services.cross_sectional_scoring import composite_scores
from app.services.metric_plausibility import is_extraordinary
from app.services.screener_context_metrics import context_metrics_with_data, context_observations

logger = logging.getLogger(__name__)

# Orden de ventana "ultima fila por (empresa, metrica)": ejercicio mas
# reciente (NULLS LAST) y desempate por id descendente. tuple[Any, ...]
# porque el stub de over() no acepta la tupla de UnaryExpression.
_CALCULATED_WINDOW_ORDER: tuple[Any, ...] = (
    CalculatedMetric.fiscal_year.desc().nullslast(),
    desc(CalculatedMetric.id),
)
_FACT_WINDOW_ORDER: tuple[Any, ...] = (
    FinancialFact.fiscal_year.desc().nullslast(),
    desc(FinancialFact.id),
)

DUPLICATE_SCREEN_NAME = "Ya existe un filtro con ese nombre"
# Universo del screener: todo el motor o solo Seguimiento (watchlist del
# tenant). Se persiste en SavedScreen.metadata_["universe"] para no exigir
# migración; run_saved lo lee, así las alertas (market refresh y corrida
# manual) evalúan el mismo universo que se guardó, nunca todo el motor.
SCREEN_UNIVERSES = ("all", "watchlist")


def normalize_screen_universe(value: object) -> str:
    """Universo válido o ValueError; None/"" = todo el universo (compat)."""
    if value is None or value == "":
        return "all"
    if value in SCREEN_UNIVERSES:
        return str(value)
    raise ValueError("universe must be all or watchlist")


def screen_universe(screen: SavedScreen) -> str:
    """Universo guardado; un valor corrupto cae a "all" antes que romper
    las alertas de un filtro antiguo (los guardados antes de esta opción
    no llevan la clave y son de todo el universo)."""
    raw = (screen.metadata_ or {}).get("universe")
    return raw if raw in SCREEN_UNIVERSES else "all"
SCREEN_NAME_MAX = 240

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,159}$")
COMPARATORS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}


class MissingVariables(ValueError):
    def __init__(self, names: set[str]) -> None:
        self.names = names
        super().__init__(f"Missing variables: {', '.join(sorted(names))}")


CRITERION_UNEVALUABLE_REASON = "No se puede evaluar la fórmula con estos valores"


class SafeFormula:
    FUNCTIONS = {"min": min, "max": max, "abs": abs}
    BINARY = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.Mod: operator.mod,
    }
    UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def __init__(self, expression: str) -> None:
        if len(expression) > 1000:
            raise ValueError("La fórmula supera los 1000 caracteres")
        self.expression = expression
        self.names: set[str] = set()
        self.out_of_range = False
        # Un anidamiento profundo dentro de los 1000 caracteres («------1»,
        # «-(-(-(…)))») agota la pila al parsear o validar: RecursionError no es
        # ValueError y los llamadores solo capturan ValueError, asi que crear la
        # metrica o el screen respondia 500 en vez de un error de formula.
        try:
            # Sin los espacios de los bordes: «␠pe_ratio» (pegado del movil)
            # es IndentationError para ast y daba «Sintaxis no valida».
            self.tree = ast.parse(expression.strip(), mode="eval")
            self._validate(self.tree)
        except SyntaxError as exc:
            raise ValueError("Sintaxis de fórmula no válida") from exc
        except RecursionError as exc:
            raise ValueError("La fórmula está demasiado anidada") from exc

    def _validate(self, node: ast.AST) -> None:
        if isinstance(node, ast.Expression):
            self._validate(node.body)
        elif isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
                raise ValueError("Solo se admiten constantes numéricas")
            # «1e999» es float('inf') para ast y «1e-400» es 0.0. Se anota (no se
            # lanza aquí: una fórmula ya guardada debe seguir cargando) y
            # ``reject_out_of_range`` lo rechaza al guardar o ejecutar una nueva.
            if isinstance(node.value, float) and (
                not math.isfinite(node.value) or (node.value == 0 and self._literal_is_nonzero(node))
            ):
                self.out_of_range = True
        elif isinstance(node, ast.Name):
            if not KEY_RE.fullmatch(node.id):
                raise ValueError(f"Nombre de métrica no válido: {node.id}")
            self.names.add(node.id)
        elif isinstance(node, ast.BinOp):
            if type(node.op) not in self.BINARY:
                raise ValueError("Operador de fórmula no permitido")
            self._validate(node.left)
            self._validate(node.right)
        elif isinstance(node, ast.UnaryOp):
            if type(node.op) not in self.UNARY:
                raise ValueError("Operador unario de fórmula no permitido")
            self._validate(node.operand)
        elif isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in self.FUNCTIONS:
                raise ValueError("Solo se admiten las funciones min, max y abs")
            if node.keywords:
                raise ValueError("La fórmula no admite argumentos con nombre")
            # Aridad validada al construir: antes min()/abs(1,2)/min(1) pasaban la
            # validacion y fallaban al evaluar con TypeError, que los llamadores
            # (solo capturan ValueError) no manejaban.
            if node.func.id == "abs" and len(node.args) != 1:
                raise ValueError("abs requiere exactamente 1 argumento")
            if node.func.id in ("min", "max") and len(node.args) < 2:
                raise ValueError(f"{node.func.id} requiere al menos 2 argumentos")
            for argument in node.args:
                self._validate(argument)
        else:
            raise ValueError(f"Elemento de fórmula {type(node).__name__} no permitido")

    @classmethod
    def reject_out_of_range(cls, *expressions: str | None) -> None:
        """Rechaza fórmulas nuevas con un número que float no representa.

        Un filtro «pe_ratio < 1e999» se guardaba y ninguna empresa podía
        evaluarse después (resultado no finito), sin aviso; «1e-400» comparaba
        contra un 0 que nadie escribió.
        """
        for expression in expressions:
            if expression and cls(expression).out_of_range:
                raise ValueError("La fórmula tiene un número fuera de rango")

    def _literal_is_nonzero(self, node: ast.Constant) -> bool:
        segment = ast.get_source_segment(self.expression.strip(), node) or "0"
        try:
            return Decimal(segment.replace("_", "")) != 0
        except DecimalException:
            return False

    def evaluate(self, values: dict[str, Decimal]) -> Decimal:
        missing = self.names - values.keys()
        if missing:
            raise MissingVariables(missing)
        try:
            result = self._evaluate(self.tree.body, values)
            if not result.is_finite():
                raise ValueError("El resultado de la fórmula no es finito")
            return result
        # Cualquier señal decimal se normaliza a ValueError: no solo la
        # division por cero, tambien un Overflow de exponentes anidados (cada
        # `**` bajo el limite) que supera el Emax del contexto. Los llamadores
        # (criterios, ranking, metricas personalizadas) solo capturan
        # ValueError: antes un decimal.Overflow tumbaba la ejecucion entera.
        except (DecimalException, ZeroDivisionError) as exc:
            raise ValueError("No se puede evaluar la fórmula con estos valores") from exc
        except RecursionError as exc:
            raise ValueError("La fórmula está demasiado anidada") from exc

    def _evaluate(self, node: ast.AST, values: dict[str, Decimal]) -> Decimal:
        if isinstance(node, ast.Constant):
            return Decimal(str(node.value))
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, ast.BinOp):
            left = self._evaluate(node.left, values)
            right = self._evaluate(node.right, values)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("El exponente de la fórmula supera el límite seguro")
            return self.BINARY[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp):
            return self.UNARY[type(node.op)](self._evaluate(node.operand, values))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            arguments = [self._evaluate(argument, values) for argument in node.args]
            return self.FUNCTIONS[node.func.id](*arguments)
        raise ValueError("Elemento de fórmula no válido")


_PERIOD_END_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?::|$)")


def _period_end_date(period: str | None) -> date | None:
    """Cierre del periodo («2025-12-31:FY» → 2025-12-31); None si no lo declara."""
    match = _PERIOD_END_RE.match(period or "")
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _as_of_key(value: date | datetime) -> date:
    """Clave comparable de frescura: el cierre es ``date`` y el respaldo
    ``updated_at`` es ``datetime``; mezclarlos en max/min es TypeError."""
    return value.date() if isinstance(value, datetime) else value


@dataclass
class Observation:
    value: Decimal
    confidence: Decimal
    # Frescura = cierre del periodo del dato (A21), no su fecha de ingesta:
    # un hecho FY2020 reingerido en 2026 enseñaba «desde 2026» en la fila.
    # Solo sin cierre parseable se cae a ``updated_at``.
    as_of: date | datetime | None
    period: str
    source: str
    source_ids: list[int]
    # Unidad del hecho/métrica (A19): las métricas monetarias van en la
    # divisa de reporte de cada empresa (EUR, USD, GBP...) y el screener
    # las comparaba y rotulaba como si todas fueran USD («M $»).
    unit: str | None = None


class CustomMetricService:
    def create(
        self,
        db: Session,
        *,
        metric_key: str,
        name: str,
        formula: str,
        unit: str,
        description: str,
    ) -> CustomMetricDefinition:
        metric_key = metric_key.strip().lower()
        if not KEY_RE.fullmatch(metric_key):
            raise ValueError("metric_key must be lower-case snake_case")
        parsed = SafeFormula(formula)
        SafeFormula.reject_out_of_range(formula)
        if metric_key in parsed.names:
            raise ValueError("Una métrica personalizada no puede referirse a sí misma")
        previous = db.scalar(
            select(CustomMetricDefinition)
            .where(CustomMetricDefinition.metric_key == metric_key)
            .order_by(desc(CustomMetricDefinition.version))
            .limit(1)
        )
        if previous:
            previous.active = False
        definition = CustomMetricDefinition(
            metric_key=metric_key,
            name=name.strip(),
            formula=formula.strip(),
            unit=unit.strip() or "decimal",
            description=description.strip(),
            version=previous.version + 1 if previous else 1,
            active=True,
            metadata_={"dependencies": sorted(parsed.names), "engine": "safe_ast_v1"},
        )
        db.add(definition)
        db.commit()
        db.refresh(definition)
        return definition

    @staticmethod
    def active(db: Session) -> list[CustomMetricDefinition]:
        return list(
            db.scalars(
                select(CustomMetricDefinition)
                .where(CustomMetricDefinition.active.is_(True))
                .order_by(CustomMetricDefinition.metric_key)
            ).all()
        )


def _distinct_facts_metrics(db: Session) -> list[str]:
    """Metricas de facts con datos, sin barrer la porcion del tenant.

    El distinct ORM leia todas las filas de facts del tenant (medido 150 ms
    caliente en el laboratorio con 1M filas/tenant; en prod, parte del coste
    en frio de 15-18 s de metric-coverage). Hay ~decenas de metricas: la CTE
    recursiva salta duplicados con una sonda por metrica sobre
    ix_facts_tenant_metric (0122). Portable (subconsulta escalar, sin
    LATERAL); mismo conjunto exacto que el distinct. Medido: 150 ms -> 4 ms.
    """
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        # Dev/test legado sin contexto: mismo resultado por la via ORM.
        return list(
            db.scalars(
                select(FinancialFact.metric).where(*tenant_filters(db, FinancialFact)).distinct()
            ).all()
        )
    # nosemgrep: gerarai-tenant-raw-sql -- ambas lecturas filtran tenant_id=:tenant; bind desde db.info, aislamiento probado en test_cold_endpoints_skip_scan.
    sql = sa.text("""
        WITH RECURSIVE m(metric) AS (
          SELECT * FROM (SELECT metric FROM financial_facts WHERE tenant_id = :tenant ORDER BY metric LIMIT 1)
          UNION ALL
          SELECT (SELECT t2.metric FROM financial_facts t2
                  WHERE t2.tenant_id = :tenant AND t2.metric > m.metric
                  ORDER BY t2.metric LIMIT 1)
          FROM m WHERE m.metric IS NOT NULL
        )
        SELECT metric FROM m WHERE metric IS NOT NULL
    """)
    return [row[0] for row in db.execute(sql, {"tenant": tenant_id}).all()]


def _distinct_calculated_metrics(db: Session) -> list[str]:
    """Probe once per metric rather than reading every matching metric row."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        return list(db.scalars(select(CalculatedMetric.metric).where(
            CalculatedMetric.value.is_not(None), CalculatedMetric.status == "ok",
            *tenant_filters(db, CalculatedMetric),
        ).distinct()).all())
    # nosemgrep: gerarai-tenant-raw-sql -- seed and recursive probes bind the verified session tenant; cross-tenant regression below.
    statement = sa.text("""
        WITH RECURSIVE m(metric) AS (
          SELECT * FROM (SELECT metric FROM calculated_metrics
            WHERE tenant_id = :tenant AND status = 'ok' AND value IS NOT NULL
            ORDER BY metric LIMIT 1)
          UNION ALL
          SELECT (SELECT t.metric FROM calculated_metrics t
            WHERE t.tenant_id = :tenant AND t.status = 'ok' AND t.value IS NOT NULL
              AND t.metric > m.metric ORDER BY t.metric LIMIT 1)
          FROM m WHERE m.metric IS NOT NULL
        )
        SELECT metric FROM m WHERE metric IS NOT NULL
    """)
    return [row[0] for row in db.execute(statement, {"tenant": tenant_id}).all()]


class ScreenerService:
    def create_screen(
        self,
        db: Session,
        *,
        name: str,
        description: str,
        criteria: list[dict[str, Any]],
        ranking_formula: str | None,
        ranking_direction: str,
        alerts_enabled: bool,
        universe: str = "all",
    ) -> SavedScreen:
        if not criteria:
            raise ValueError("El filtro necesita al menos un criterio")
        normalized = [self._criterion(item) for item in criteria]
        SafeFormula.reject_out_of_range(
            ranking_formula, *(side for item in normalized for side in (item["left"], item["right"]))
        )
        clean_name = self.claim_screen_name(db, name)
        if ranking_formula:
            SafeFormula(ranking_formula)
        if ranking_direction not in {"asc", "desc"}:
            raise ValueError("ranking_direction must be asc or desc")
        universe = normalize_screen_universe(universe)
        screen = SavedScreen(
            name=clean_name,
            description=description.strip(),
            criteria=normalized,
            ranking_formula=ranking_formula.strip() if ranking_formula else None,
            ranking_direction=ranking_direction,
            alerts_enabled=alerts_enabled,
            active=True,
            metadata_={
                "criteria_version": 1,
                "formula_engine": "safe_ast_v1",
                "universe": universe,
            },
        )
        db.add(screen)
        try:
            db.commit()
        except IntegrityError as exc:
            # Carrera con otra petición que guardó el mismo nombre a la vez.
            db.rollback()
            raise ValueError(DUPLICATE_SCREEN_NAME) from exc
        db.refresh(screen)
        return screen

    def claim_screen_name(self, db: Session, name: str, *, exclude_id: int | None = None) -> str:
        """Valida y reserva ``name`` para un filtro activo del tenant.

        ``uq_saved_screen_tenant_name`` cubre también los filtros archivados
        (el borrado es lógico para conservar historial y alertas). Un filtro
        archivado libera su nombre: se renombra con un sufijo «[archivado #id]».
        Un filtro activo con el mismo nombre es un conflicto (ValueError).
        """
        clean = name.strip()
        if not clean:
            raise ValueError("El nombre no puede estar vacío")
        holders = db.scalars(
            select(SavedScreen).where(SavedScreen.name == clean, *tenant_filters(db, SavedScreen))
        ).all()
        for holder in holders:
            if holder.id == exclude_id:
                continue
            if holder.active:
                raise ValueError(DUPLICATE_SCREEN_NAME)
            suffix = f" [archivado #{holder.id}]"
            holder.name = clean[: SCREEN_NAME_MAX - len(suffix)] + suffix
        db.flush()
        return clean

    def metric_coverage(self, db: Session) -> list[str]:
        """Metric names at least one company has data for.

        Drives the screener UI suggestions: a name nobody has data for
        (typo, metric never ingested) can only produce the "every company is
        missing it" outcome, so offering it in the datalist sets the user up
        to fail. Mirrors what run() tracks as names_with_data: calculated
        metrics with a value plus raw financial facts.

        Tres agregaciones (calculated metrics, facts, contexto) sobre tablas
        grandes: en frio tarda >15 s en prod (medido 15,8 s). Se cachea por
        tenant unos minutos: las sugerencias del datalist no necesitan
        frescura en tiempo real.
        """
        tenant = db.info.get("tenant_id")
        with _METRIC_COVERAGE_LOCK:
            cached = _METRIC_COVERAGE_CACHE.get(tenant)
            if cached and time.monotonic() - cached[0] < _METRIC_COVERAGE_TTL_SECONDS:
                return list(cached[1])
        result = self._metric_coverage_uncached(db)
        with _METRIC_COVERAGE_LOCK:
            if len(_METRIC_COVERAGE_CACHE) > 128:
                _METRIC_COVERAGE_CACHE.clear()
            _METRIC_COVERAGE_CACHE[tenant] = (time.monotonic(), result)
        return list(result)

    def _metric_coverage_uncached(self, db: Session) -> list[str]:
        calculated = set(_distinct_calculated_metrics(db))
        facts = set(_distinct_facts_metrics(db))
        return sorted(calculated | facts | set(context_metrics_with_data(db)))

    def run_saved(self, db: Session, screen: SavedScreen) -> dict[str, Any]:
        response = self.run(
            db,
            criteria=screen.criteria,
            ranking_formula=screen.ranking_formula,
            ranking_direction=screen.ranking_direction,
            universe=screen_universe(screen),
        )
        now = datetime.now(UTC)
        matched_ids = {row["company_id"] for row in response["results"] if row["matched"]}
        existing = {
            row.company_id: row
            for row in db.scalars(
                select(SavedScreenMatch).where(SavedScreenMatch.saved_screen_id == screen.id)
            ).all()
        }
        new_company_ids: list[int] = []
        by_company = {row["company_id"]: row for row in response["results"]}
        for company_id in matched_ids:
            match = existing.get(company_id)
            is_new = match is None or not match.active
            if match is None:
                match = SavedScreenMatch(
                    saved_screen_id=screen.id,
                    company_id=company_id,
                    first_matched_at=now,
                    last_matched_at=now,
                )
                db.add(match)
            _first = match.first_matched_at
            if _first is not None and _first.tzinfo is None:
                _first = _first.replace(tzinfo=UTC)  # SQLite devuelve naive
            if is_new and (_first is None or _first < now):
                # Re-entrada tras salir: es una entrada nueva (alerta y badge
                # «nuevas hoy» la cuentan como tal), pero first_matched_at
                # quedaba en la primera entrada historica y el badge de hoy
                # (first_matched_at >= medianoche de Madrid) nunca la veia.
                # Pasa a ser el inicio de la racha actual.
                match.first_matched_at = now
            match.active = True
            match.last_matched_at = now
            match.result = by_company[company_id]
            if is_new:
                # Sin emision aqui: el unico emisor es el aviso agregado
                # screener_alerts.notify_new_matches (screen_new_matches,
                # la categoria que outbound_alerts reconoce fuera de la
                # app). El antiguo new_screen_match por empresa nunca
                # salia por Telegram/push/email y duplicaba el in-app.
                new_company_ids.append(company_id)
        for company_id, match in existing.items():
            if match.active and company_id not in matched_ids:
                match.active = False
        screen.last_run_at = now
        db.commit()
        response["saved_screen_id"] = screen.id
        response["new_match_company_ids"] = new_company_ids
        return response

    def run(
        self,
        db: Session,
        *,
        criteria: list[dict[str, Any]],
        ranking_formula: str | None = None,
        ranking_direction: str = "desc",
        universe: str = "all",
    ) -> dict[str, Any]:
        from time import perf_counter

        timings: dict[str, float] = {}
        t0 = perf_counter()
        normalized = [self._criterion(item) for item in criteria]
        universe = normalize_screen_universe(universe)
        ranking = SafeFormula(ranking_formula) if ranking_formula else None
        definitions = CustomMetricService.active(db)
        timings["definitions"] = (perf_counter() - t0) * 1000
        # Parse every formula ONCE, outside the company loop: the set of names a
        # screen references is what decides which financial_facts rows are read.
        parsed_criteria = [
            (criterion, SafeFormula(criterion["left"]), SafeFormula(criterion["right"]))
            for criterion in normalized
        ]
        used_names: set[str] = set(ranking.names) if ranking else set()
        for _criterion_item, left, right in parsed_criteria:
            used_names.update(left.names | right.names)
        # Nombres que la corrida realmente consulta: los del screener mas los
        # de las formulas de metricas personalizadas (sus dependencias se
        # expanden en _expand_missing/_custom_metrics, mismas formulas).
        # Acotan tanto el read de calculated_metrics como el de contexto.
        referenced_names = set(used_names)
        for definition in definitions:
            try:
                referenced_names |= SafeFormula(definition.formula).names
            except ValueError:
                continue
        results = []
        # Names of the screen that at least ONE company has data for. A name
        # nobody has (typo, metric never ingested) used to look like "every
        # company is missing it" with no hint that the metric itself is the
        # problem.
        names_with_data: set[str] = set()
        t0 = perf_counter()
        companies_query = select(Company).order_by(Company.ticker)
        if universe == "watchlist":
            # Solo Seguimiento del tenant: símbolos normalizados como los
            # guarda la watchlist (trim + mayúsculas); una watchlist vacía
            # es un universo vacío honesto, no todo el motor.
            symbols = {
                symbol.strip().upper()
                for symbol in db.scalars(
                    select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))
                ).all()
                if symbol and symbol.strip()
            }
            companies_query = companies_query.where(
                func.upper(Company.ticker).in_(sorted(symbols))
            )
        companies = list(db.scalars(companies_query).all())
        timings["companies"] = (perf_counter() - t0) * 1000
        t0 = perf_counter()
        # Batch-fetch observations once: two queries per table instead of two
        # queries per company (2N -> 2 on every screener run).
        # Solo la ultima fila por (empresa, metrica) se usa (la primera en el
        # orden fiscal_year DESC NULLS LAST, id DESC): row_number con ese mismo
        # orden y rn = 1 la acota en SQL. Antes se leian TODOS los años y
        # periodos de TODAS las metricas calculadas en cada corrida del
        # screener (y de cada saved screen en cada market refresh).
        ranked_calculated = (
            select(
                CalculatedMetric.id.label("id"),
                func.row_number()
                .over(
                    partition_by=(CalculatedMetric.company_id, CalculatedMetric.metric),
                    order_by=_CALCULATED_WINDOW_ORDER,
                )
                .label("rn"),
            )
            .where(
                CalculatedMetric.value.is_not(None),
                CalculatedMetric.status == "ok",
                # Acotado a los nombres referenciados: la ventana particiona
                # por (company_id, metric), asi que excluir metricas enteras
                # no cambia rn de las que quedan (mismas filas, mismo orden).
                # Antes rankeaba TODAS las metricas calculadas del tenant
                # (todos los anos y periodos) en cada corrida; el resultado
                # por empresa solo usa los nombres referenciados. Con el
                # filtro, PG puede usar ix_calc_metrics_tenant_metric_ok
                # (tenant_id, metric) en vez de barrer el indice de la
                # ventana entero.
                CalculatedMetric.metric.in_(sorted(referenced_names)),
                *tenant_filters(db, CalculatedMetric),
            )
            .subquery("bounded_calculated_metrics")
        )
        calculated_by_company: dict[int, list[CalculatedMetric]] = {}
        for row in db.scalars(
            select(CalculatedMetric)
            .join(ranked_calculated, ranked_calculated.c.id == CalculatedMetric.id)
            .where(ranked_calculated.c.rn == 1)
            .order_by(
                CalculatedMetric.company_id,
                CalculatedMetric.metric,
                CalculatedMetric.fiscal_year.desc().nullslast(),
                desc(CalculatedMetric.id),
            )
        ).all():
            calculated_by_company.setdefault(row.company_id, []).append(row)
        timings["calculated_read"] = (perf_counter() - t0) * 1000
        t0 = perf_counter()
        facts_by_company = self._facts_by_company(db, self._required_fact_metrics(used_names, definitions))
        timings["facts_read"] = (perf_counter() - t0) * 1000
        t0 = perf_counter()
        # Valoracion, tesis y nivel DCA como nombres del screener (tambien
        # dentro de metricas personalizadas). Solo se leen si se usan.
        context_by_company = context_observations(db, referenced_names, companies)
        timings["context_read"] = (perf_counter() - t0) * 1000
        t0 = perf_counter()
        fx_cache: dict[str, Any] = {}
        for company in companies:
            observations = self._observations_from_rows(
                calculated_by_company.get(company.id, []),
                facts_by_company.get(company.id, []),
            )
            observations.update(context_by_company.get(company.id, {}))
            fx_missing = self._convert_monetary_to_usd(db, observations, fx_cache)
            # Las personalizadas se calculan con los importes ya convertidos,
            # pero una que dependa de un importe sin FX no puede entrar en
            # criterios ni ranking (A21): antes ``custom = revenue`` (EUR,
            # sin tipo) se comparaba cruda contra el umbral en USD porque el
            # N/D solo retiraba ``revenue``, no su derivada; y un ratio con
            # una pata convertida y otra no mezclaba divisas. La dependencia
            # se propaga (también entre personalizadas) y queda N/D con el
            # mismo motivo. Un ratio de la misma divisa sin FX también cae:
            # sin análisis dimensional no se distingue de un importe.
            self._custom_metrics(observations, definitions)
            if fx_missing:
                pending = list(definitions)
                for _ in range(len(pending) + 1):
                    changed = False
                    for definition in list(pending):
                        deps = SafeFormula(definition.formula).names & fx_missing.keys()
                        if deps and definition.metric_key not in fx_missing:
                            fx_missing[definition.metric_key] = fx_missing[sorted(deps)[0]]
                            pending.remove(definition)
                            changed = True
                    if not changed:
                        break
            values = {
                key: item.value
                for key, item in observations.items()
                if key not in fx_missing
            }
            names_with_data.update(
                name for name in used_names if name in observations and name not in fx_missing
            )
            criterion_results: list[dict[str, Any]] = []
            # Criteria and ranking are tracked separately ON PURPOSE. A ranking
            # formula is a tiebreaker: it orders the result set, it never decides
            # membership. Sharing one `missing` set let a company that satisfies
            # every criterion but lacks the ranking metric be reported
            # `matched: false`, be dropped from `match_count`, never become a
            # SavedScreenMatch and DEACTIVATE an existing match - silently
            # stopping its alerts.
            criteria_missing: set[str] = set()
            ranking_missing: set[str] = set()
            unevaluable_criteria: set[str] = set()
            for criterion, left, right in parsed_criteria:
                try:
                    left_value = left.evaluate(values)
                    right_value = right.evaluate(values)
                    passed = COMPARATORS[criterion["operator"]](left_value, right_value)
                    criterion_entry: dict[str, Any] = {
                        **criterion,
                        "left_value": str(left_value),
                        "right_value": str(right_value),
                        "passed": passed,
                    }
                    # Divisa real del valor (A19) cuando el lado izquierdo
                    # es una métrica monetaria simple: la UI la rotula con
                    # su divisa, no como USD por defecto.
                    left_obs = observations.get(criterion["left"].strip())
                    if left_obs is not None and left_obs.unit:
                        criterion_entry["left_unit"] = left_obs.unit
                    # El valor extremo sigue cumpliendo y visible; la marca
                    # solo pide a la UI etiquetarlo como extraordinario, y
                    # solo cuando cumple: un NO CUMPLE ya se explica solo.
                    if passed and is_extraordinary(criterion["left"], left_value):
                        criterion_entry["extraordinary"] = True
                    criterion_results.append(criterion_entry)
                except MissingVariables as exc:
                    expanded = self._expand_missing(exc.names, definitions, values)
                    criteria_missing.update(expanded)
                    entry_missing: dict[str, Any] = {
                        **criterion, "passed": False, "missing_fields": sorted(expanded)
                    }
                    # N/D con motivo: el dato existe pero sin tipo FX
                    # vigente no se compara en su divisa de reporte.
                    fx_fields = sorted(expanded & fx_missing.keys())
                    if fx_fields:
                        entry_missing["status"] = "fx_unavailable"
                        entry_missing["fx_missing_fields"] = fx_fields
                    criterion_results.append(entry_missing)
                except ValueError as exc:
                    # SafeFormula re-raises division-by-zero / non-finite results
                    # as ValueError. This company's data is unusable for THIS
                    # criterion; the rest of the universe is fine. Without this
                    # branch a single revenue == 0 under `fcf_margin > 0.1` took
                    # down the whole run (and, in the refresh path, the whole
                    # POST /api/portfolio/refresh-market after prices, FX,
                    # revaluation and the snapshot had already been committed).
                    unevaluable_criteria.add(criterion["left"])
                    # py/stack-trace-exposure (alerta 216): la razon publica es
                    # constante y el detalle de la excepcion va al log del
                    # servidor, nunca a la respuesta.
                    logger.warning(
                        "screener criterion %s unevaluable for company_id=%s: %s",
                        criterion["left"],
                        company.id,
                        exc,
                    )
                    criterion_results.append(
                        {
                            **criterion,
                            "passed": False,
                            "status": "unevaluable",
                            "error": CRITERION_UNEVALUABLE_REASON,
                        }
                    )
            rank_value = None
            ranking_unevaluable: str | None = None
            if ranking:
                try:
                    rank_value = ranking.evaluate(values)
                except MissingVariables as exc:
                    ranking_missing.update(self._expand_missing(exc.names, definitions, values))
                except ValueError as exc:
                    # Same isolation as the criteria: an unrankable company keeps
                    # its result row and simply sorts on the `rank_value is None`
                    # key. Its ranking fields are present but unusable, so they
                    # are NOT reported as missing data - that would be a false
                    # claim about the coverage of the screen.
                    ranking_unevaluable = str(exc)
                    logger.warning(
                        "screener ranking formula unevaluable for company_id=%s: %s",
                        company.id,
                        exc,
                    )
            # The union is only for RESULT QUALITY (which fields are missing,
            # coverage and confidence). Membership reads `criteria_missing` alone.
            missing = criteria_missing | ranking_missing
            available = {
                name
                for name in used_names - missing
                if name in observations and name not in fx_missing
            }
            confidence_values = [observations[name].confidence for name in available]
            dates: list[date | datetime] = [
                as_of for name in available if (as_of := observations[name].as_of) is not None
            ]
            # `entry`, not `row`: an annotated `row` here re-types the whole
            # function-scope name that the ORM batch loops above already bound
            # to CalculatedMetric / FinancialFact.
            entry: dict[str, Any] = {
                "company_id": company.id,
                "ticker": company.ticker,
                "name": company.name,
                "matched": not criteria_missing and all(item["passed"] for item in criterion_results),
                "rank_value": str(rank_value) if rank_value is not None else None,
                "coverage_percent": round(100 * len(available) / len(used_names), 1) if used_names else 100.0,
                "confidence": str(sum(confidence_values, Decimal("0")) / len(confidence_values))
                if confidence_values
                else "0",
                "latest_data_at": max(dates, key=_as_of_key).isoformat() if dates else None,
                # El dato MÁS VIEJO que entra en la fila (A19): enseñar solo
                # el más reciente escondía que un criterio se evaluó con un
                # hecho de hace años junto a otro de este mes.
                "oldest_data_at": min(dates, key=_as_of_key).isoformat() if dates else None,
                "missing_fields": sorted(missing),
                "criteria": criterion_results,
            }
            if unevaluable_criteria:
                entry["unevaluable_criteria"] = sorted(unevaluable_criteria)
            if ranking_unevaluable is not None:
                entry["ranking_status"] = "unevaluable"
            results.append(entry)

        # P9 screener pro: compuesto transversal robusto (percentil orientado
        # por criterio sobre el universo evaluado, sin imputar ausencias).
        # Direccion declarada por el operador del criterio; "==" no orienta.
        # No cambia la membresia ni el orden (manda la formula de ranking):
        # es una lectura comparable 0-100 con cobertura declarada.
        _directions: dict[str, str] = {}
        for _index, _criterion in enumerate(normalized):
            _operator = _criterion.get("operator")
            if _operator in (">", ">="):
                _directions[f"c{_index}"] = "higher"
            elif _operator in ("<", "<="):
                _directions[f"c{_index}"] = "lower"
        _score_rows: list[dict[str, float | None]] = []
        for _entry in results:
            _row: dict[str, float | None] = {}
            for _index, _criterion_result in enumerate(_entry.get("criteria", [])):
                _raw = _criterion_result.get("left_value")
                try:
                    _row[f"c{_index}"] = float(_raw) if _raw is not None else None
                except (TypeError, ValueError):
                    _row[f"c{_index}"] = None
            _score_rows.append(_row)
        for _entry, _pro in zip(results, composite_scores(_score_rows, _directions)):
            _entry["pro_score"] = {
                "score_0_100": _pro["score"],
                "coverage": _pro["coverage"],
                "scored_criteria": _pro["scored_metrics"],
                "total_criteria": _pro["total_metrics"],
                "percentiles": {
                    normalized[int(key[1:])].get("left", key): value
                    for key, value in _pro["percentiles"].items()
                },
                "method": "percentil_orientado_sin_imputacion_min5",
            }

        def result_order(row: dict[str, Any]) -> tuple[Any, ...]:
            missing_rank = row["rank_value"] is None
            rank_value = Decimal(row["rank_value"]) if row["rank_value"] is not None else Decimal("0")
            ordered_rank = rank_value if ranking_direction == "asc" else -rank_value
            return (not row["matched"], missing_rank, ordered_rank, row["ticker"])

        timings["eval_loop"] = (perf_counter() - t0) * 1000
        results.sort(key=result_order)
        # Desglose por etapa para medir el wall real en prod (A/B del piloto):
        # una linea por corrida, ~ns de coste por perf_counter.
        logger.info(
            "screener.run timings_ms=%s companies=%d matched=%d",
            {k: round(v, 1) for k, v in timings.items()},
            len(companies),
            sum(1 for row in results if row["matched"]),
        )
        return {
            "criteria": normalized,
            "ranking_formula": ranking_formula,
            "ranking_direction": ranking_direction,
            "universe": universe,
            "company_count": len(results),
            "match_count": sum(1 for row in results if row["matched"]),
            # Metrics the screen uses that NO company has data for. Empty when
            # the universe is empty (nothing to conclude).
            "metrics_without_data": sorted(used_names - names_with_data) if results else [],
            "results": results,
        }

    # Per-company cap on the financial_facts rows read for ONE metric. A screen
    # only reads the latest value and the CAGR endpoints, so a few dozen periods
    # per metric is plenty of history while still bounding the read.
    MAX_FACTS_PER_METRIC = 60

    def _facts_by_company(self, db: Session, metrics: set[str]) -> dict[int, list[FinancialFact]]:
        """Financial facts for the metrics this screen references, bounded.

        Unfiltered, this read the WHOLE `financial_facts` table (every metric of
        every company, full history) once per saved screen on every market
        refresh. It is now filtered to the referenced metric names and capped at
        `MAX_FACTS_PER_METRIC` rows per (company, metric) with a
        `row_number()` window, which both SQLite and Postgres support.

        Ordering is `(fiscal_year DESC NULLS LAST, id DESC)`: the newest
        fiscal year first, and within a year the newest ingested row first.
        `NULLS LAST` is explicit because SQLite sorts NULLs first on ASC while
        Postgres sorts them last, and a NULL-year fact must never outrank a real
        annual one.
        """
        if not metrics:
            return {}
        # Single-pass: la ventana se calcula sobre las filas que ya cumplen
        # metric/tenant y se filtra por rn en la MISMA consulta. La forma
        # anterior (subconsulta de ids + join de vuelta por id) leia la tabla
        # entera del tenant para reencontrar ~7k filas por id (MEDIDO en el
        # laboratorio 0120: 43,5 ms -> 5,9 ms con conjunto de filas identico).
        ranked = (
            select(
                FinancialFact,
                func.row_number()
                .over(
                    # Orden de claves de particion = orden del indice 0171
                    # (tenant_id, metric, company_id, fiscal_year DESC,
                    # created_at DESC), igual que en propicks_gems_service:
                    # las particiones son conjuntos (el orden de sus claves
                    # no cambia las filas de cada una ni el ORDER BY
                    # interno), pero con (company_id, metric) Postgres no
                    # puede servir la ventana desde el indice y ordena el
                    # slice entero de cada metrica (la clase de coste del
                    # incidente A11). El desempate por id (no created_at)
                    # deja como mucho un sort pequeno por grupo
                    # (metrica, empresa, ejercicio).
                    partition_by=(FinancialFact.metric, FinancialFact.company_id),
                    order_by=_FACT_WINDOW_ORDER,
                )
                .label("rn"),
            )
            .where(
                FinancialFact.metric.in_(sorted(metrics)),
                *tenant_filters(db, FinancialFact),
            )
            .subquery("bounded_financial_facts")
        )
        bounded_fact = aliased(FinancialFact, ranked)
        facts_by_company: dict[int, list[FinancialFact]] = {}
        for fact in db.scalars(
            select(bounded_fact)
            .where(ranked.c.rn <= self.MAX_FACTS_PER_METRIC)
            .order_by(
                bounded_fact.company_id,
                bounded_fact.metric,
                bounded_fact.fiscal_year.desc().nullslast(),
                desc(bounded_fact.id),
            )
        ).all():
            facts_by_company.setdefault(fact.company_id, []).append(fact)
        return facts_by_company

    def _required_fact_metrics(self, names: set[str], definitions: list[CustomMetricDefinition]) -> set[str]:
        """Fact metrics behind the names a screen references.

        Walks the same graph the observations do: a `*_cagr` name needs its base
        fact metric, `shares_cagr` needs `shares_diluted`, `fcf_per_share_cagr`
        needs `free_cash_flow` and `shares_diluted`, and a custom metric key
        needs every dependency of its formula (transitively).
        """
        by_key = {definition.metric_key: definition for definition in definitions}
        required: set[str] = set()
        pending = list(names)
        seen: set[str] = set()
        while pending:
            name = pending.pop()
            if name in seen:
                continue
            seen.add(name)
            required.add(name)
            for base in self._derived_fact_metrics(name):
                pending.append(base)
            definition = by_key.get(name)
            if definition is not None:
                pending.extend(SafeFormula(definition.formula).names)
        return required

    @staticmethod
    def _derived_fact_metrics(name: str) -> list[str]:
        """Fact metrics that back a derived screener observation."""
        if name == "shares_cagr":
            return ["shares_diluted"]
        if name == "fcf_per_share_cagr":
            return ["free_cash_flow", "shares_diluted"]
        if name.endswith("_cagr"):
            return [name[: -len("_cagr")]]
        return []

    @staticmethod
    def _expand_missing(
        names: set[str],
        definitions: list[CustomMetricDefinition],
        values: dict[str, Decimal],
    ) -> set[str]:
        by_key = {definition.metric_key: definition for definition in definitions}
        expanded = set(names)
        pending = list(names)
        while pending:
            name = pending.pop()
            definition = by_key.get(name)
            if definition is None:
                continue
            for dependency in SafeFormula(definition.formula).names:
                if dependency not in values and dependency not in expanded:
                    expanded.add(dependency)
                    pending.append(dependency)
        return expanded

    @staticmethod
    def _convert_monetary_to_usd(
        db: Session, observations: dict[str, Observation], fx_cache: dict[str, Any]
    ) -> dict[str, str]:
        """Importes absolutos y por acción a USD común antes de comparar.

        A19 declaró la divisa real de cada hecho, pero el criterio seguía
        comparando en divisa de reporte: ``revenue > 1000`` (M) era 1.000 M
        EUR para una emisora EUR y 1.000 M USD para una USD, y el ranking
        ordenaba yenes contra dólares (A20). Quedaban fuera las métricas
        por acción («EUR/share», «JPY/share»): ``eps_diluted > 5`` era
        5 EUR, 5 USD o 5 JPY (×150) según la emisora (A21). Ahora toda
        observación cuya unidad es una divisa o divisa/acción (no ratios;
        las subunidades GBp/ZAc entran con su divisor vía ``resolve_fx``)
        se convierte a USD o USD/share con el tipo vigente point-in-time
        de ``resolve_fx`` (≤7 días, nunca futuro) y la fila lo declara vía
        ``left_unit`` y la fuente. Sin tipo válido devuelve
        ``{nombre: divisa}`` y el llamador lo deja N/D con motivo
        (``fx_unavailable``): nunca un tipo inventado ni comparar el
        importe crudo contra un umbral en USD.
        """
        from app.valuation.currency import is_currency_code, resolve_fx

        fx_missing: dict[str, str] = {}
        for name, obs in observations.items():
            unit = (obs.unit or "").strip()
            per_share = unit.endswith(("/share", "/shares"))
            currency = unit.rsplit("/", 1)[0] if per_share else unit
            if not currency or currency == "USD" or not is_currency_code(currency):
                continue
            if currency not in fx_cache:
                fx_cache[currency] = resolve_fx(db, currency, "USD", local_today())
            fx = fx_cache[currency]
            if fx is None:
                fx_missing[name] = currency
                continue
            obs.value = obs.value * Decimal(str(fx.rate))
            obs.unit = "USD/share" if per_share else "USD"
            obs.source = f"{obs.source} · FX {currency}→USD {fx.rate_date or ''}".strip()
        return fx_missing

    @staticmethod
    def _criterion(item: dict[str, Any]) -> dict[str, str]:
        left = str(item.get("left") or item.get("metric") or "").strip()
        operator_key = str(item.get("operator") or "").strip()
        raw_right = item.get("right", item.get("value"))
        right = str(raw_right).strip()
        if not left or not right or operator_key not in COMPARATORS:
            raise ValueError("Cada criterio necesita valor izquierdo, operador y valor derecho")
        SafeFormula(left)
        SafeFormula(right)
        return {"left": left, "operator": operator_key, "right": right}

    def _observations(self, db: Session, company: Company) -> dict[str, Observation]:
        calculated = db.scalars(
            select(CalculatedMetric)
            .where(
                CalculatedMetric.company_id == company.id,
                CalculatedMetric.value.is_not(None),
                CalculatedMetric.status == "ok",
            )
            .order_by(
                CalculatedMetric.metric,
                CalculatedMetric.fiscal_year.desc().nullslast(),
                desc(CalculatedMetric.id),
            )
        ).all()
        facts = list(
            db.scalars(
                select(FinancialFact)
                .where(FinancialFact.company_id == company.id)
                .order_by(
                    FinancialFact.metric,
                    FinancialFact.fiscal_year.desc().nullslast(),
                    desc(FinancialFact.id),
                )
            ).all()
        )
        return self._observations_from_rows(calculated, facts)

    def _observations_from_rows(
        self,
        calculated: Sequence[CalculatedMetric],
        facts: Sequence[FinancialFact],
    ) -> dict[str, Observation]:
        result: dict[str, Observation] = {}
        for metric in calculated:
            if metric.metric not in result and metric.value is not None:
                result[metric.metric] = Observation(
                    metric.value,
                    metric.confidence,
                    _period_end_date(metric.period) or metric.updated_at,
                    metric.period,
                    "calculated_metric",
                    [metric.id],
                    unit=getattr(metric, "unit", None),
                )
        by_metric: dict[str, list[FinancialFact]] = {}
        for fact in facts:
            by_metric.setdefault(fact.metric, []).append(fact)
        for metric_name, series in by_metric.items():
            # DEDUP RULE: facts arrive ordered (fiscal_year DESC NULLS LAST,
            # id DESC): the newest fiscal year and, within a year, the newest
            # ingested row. Like `_cagr` (see `_newest_per_year`) an ANNUAL row
            # wins: a Q3 ingested after the FY is not the year's value, and a
            # criterion such as ``free_cash_flow > X`` or a custom formula mixing
            # metrics must not compare a quarter against annual figures. Only a
            # metric with no annual row at all falls back to the newest row.
            annual = ScreenerService._newest_per_year(series, annual_only=True)
            fact = annual[max(annual)] if annual else series[0]
            result.setdefault(
                metric_name,
                Observation(
                    fact.value,
                    fact.confidence,
                    _period_end_date(fact.period) or fact.updated_at,
                    fact.period,
                    fact.source_type,
                    [fact.id],
                    unit=getattr(fact, "unit", None),
                ),
            )
        for key, series in by_metric.items():
            cagr = self._cagr(series)
            if cagr:
                result[f"{key}_cagr"] = cagr
        if "shares_diluted_cagr" in result:
            result["shares_cagr"] = result["shares_diluted_cagr"]
        fcf_per_share = self._ratio_cagr(
            by_metric.get("free_cash_flow", []),
            by_metric.get("shares_diluted", []),
        )
        if fcf_per_share:
            result["fcf_per_share_cagr"] = fcf_per_share
        return result

    @staticmethod
    def _cagr(series: list[FinancialFact]) -> Observation | None:
        # DEDUP RULE, identical to the point observation in
        # `_observations_from_rows`: within one fiscal_year the NEWEST ingested
        # row wins, i.e. the FIRST one seen, because the series arrives ordered
        # (fiscal_year DESC NULLS LAST, id DESC) and a higher id is a later
        # insert. `financial_facts` has no unique constraint on
        # (tenant_id, company_id, metric, fiscal_year) and several documents
        # legitimately author the same year, so a restated issuer has two rows
        # per year. Building this dict by comprehension kept the LAST write and
        # therefore the LOWEST id: the CAGR base was the OLD restatement while
        # the point value was the NEW one, and growth was systematically wrong.
        annual = ScreenerService._newest_per_year(series, annual_only=True)
        years = sorted(annual)
        if len(years) < 2:
            return None
        first, last = annual[years[0]], annual[years[-1]]
        if first.value <= 0 or last.value < 0:
            return None
        value = (last.value / first.value) ** (Decimal("1") / (years[-1] - years[0])) - 1
        return Observation(
            value,
            min(first.confidence, last.confidence),
            _period_end_date(last.period) or last.updated_at,
            f"FY{years[0]}-FY{years[-1]}",
            "calculated_cagr",
            [first.id, last.id],
        )

    @staticmethod
    def _newest_per_year(
        rows: Iterable[FinancialFact], *, annual_only: bool = False
    ) -> dict[int, FinancialFact]:
        """Newest-ingested row per fiscal_year; first row wins (see `_cagr`)."""
        by_year: dict[int, FinancialFact] = {}
        for row in rows:
            if row.fiscal_year is None:
                continue
            if annual_only and (row.fiscal_quarter or "").upper().startswith("Q"):
                continue
            by_year.setdefault(row.fiscal_year, row)
        return by_year

    def _ratio_cagr(
        self, numerators: list[FinancialFact], denominators: list[FinancialFact]
    ) -> Observation | None:
        # Same dedup rule as `_cagr`: newest row per fiscal_year, not the last
        # write of a comprehension over an unsorted series.
        # Solo filas anuales, igual que `_cagr`: un trimestre ingerido despues
        # del anual no puede ocupar el lugar del ano.
        numerator_by_year = self._newest_per_year(numerators, annual_only=True)
        denominator_by_year = self._newest_per_year(denominators, annual_only=True)
        years = sorted(numerator_by_year.keys() & denominator_by_year.keys())
        if len(years) < 2:
            return None
        first_year, last_year = years[0], years[-1]
        first_n, last_n = numerator_by_year[first_year], numerator_by_year[last_year]
        first_d, last_d = denominator_by_year[first_year], denominator_by_year[last_year]
        if first_d.value == 0 or last_d.value == 0:
            return None
        synthetic = [
            FinancialFact(
                id=first_n.id,
                company_id=first_n.company_id,
                metric="fcf_per_share",
                value=first_n.value / first_d.value,
                period=f"FY{first_year}",
                fiscal_year=first_year,
                confidence=min(first_n.confidence, first_d.confidence),
            ),
            FinancialFact(
                id=last_n.id,
                company_id=last_n.company_id,
                metric="fcf_per_share",
                value=last_n.value / last_d.value,
                period=f"FY{last_year}",
                fiscal_year=last_year,
                confidence=min(last_n.confidence, last_d.confidence),
            ),
        ]
        observation = self._cagr(synthetic)
        if observation:
            observation.source_ids = [first_n.id, first_d.id, last_n.id, last_d.id]
            observation.as_of = _period_end_date(last_n.period) or last_n.updated_at
        return observation

    @staticmethod
    def _custom_metrics(
        observations: dict[str, Observation],
        definitions: list[CustomMetricDefinition],
    ) -> None:
        pending = list(definitions)
        for _ in range(len(pending) + 1):
            changed = False
            values = {key: item.value for key, item in observations.items()}
            for definition in list(pending):
                formula = SafeFormula(definition.formula)
                try:
                    value = formula.evaluate(values)
                except MissingVariables:
                    continue
                except ValueError as exc:
                    # A custom metric that cannot be computed on THIS company's
                    # data (division by zero, non-finite) is left unobserved, so
                    # the screen reports it as missing instead of the whole run
                    # raising out of here.
                    logger.warning("custom metric %s unevaluable: %s", definition.metric_key, exc)
                    continue
                dependencies = [observations[name] for name in formula.names]
                observations[definition.metric_key] = Observation(
                    value=value,
                    confidence=min(
                        (item.confidence for item in dependencies),
                        default=Decimal("0"),
                    ),
                    # El dato más viejo que entra en la fórmula (A21): con
                    # max() una personalizada sobre un hecho FY2020 y otro
                    # FY2025 enseñaba frescura FY2025 en la fila.
                    as_of=min(
                        (item.as_of for item in dependencies if item.as_of),
                        key=_as_of_key,
                        default=None,
                    ),
                    period=max((item.period for item in dependencies), default="unknown"),
                    source=f"custom_metric_v{definition.version}",
                    source_ids=[source_id for item in dependencies for source_id in item.source_ids],
                )
                pending.remove(definition)
                changed = True
            if not changed:
                break
