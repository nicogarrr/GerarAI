"""Backfill acotado del sello Lean 4 para tesis ya publicadas.

El sello solo se emitía al publicar (``thesis_approval_service``), así que
las tesis publicadas antes de encenderlo quedan sin insignia para siempre
aunque su aritmética compile. Este módulo las sella a posteriori sin
republicar nada: no toca estado, versión, cifras ni ``updated_at``; solo
añade ``valuation_basis["lean_seal"]`` cuando la prueba compila, con el
mismo payload y la misma etiqueta que al publicar.

Seguridad e idempotencia:

- Solo ``status == "published"``, en tandas acotadas por ``limit`` y con
  cursor ``after_id``; cada tesis se confirma en su propia transacción,
  así que interrumpir la tanda no pierde lo sellado ni deja medias filas.
- Una tesis con sello válido (``lean_seal_of``) se salta sin compilar:
  re-ejecutar la tanda entera es inocuo.
- Presupuesto por tesis: el de siempre (``thesis_lean_timeout_seconds``,
  defecto 15 s, techo duro 30 s en el núcleo). Nada bloquea publicación
  ni lectura: esto corre solo cuando un operador lanza el script
  ``scripts/backfill_thesis_lean_seals.py``.
- Si no compila por la aritmética (fallo determinista para esa
  evidencia), queda sin sello y registrado en ``audit_logs``
  (``thesis.lean_backfill_not_sealed`` con la identidad de la evidencia);
  las siguientes tandas lo saltan sin recompilar mientras las cifras no
  cambien. Si el fallo es del entorno (sin binario, timeout), no se
  registra como definitivo: se reintenta en la siguiente pasada y, si
  falta el compilador, la tanda se detiene en vez de fallar 729 veces.
- Pesos recuperados (esquema 3): el histórico publicado hasta el
  2026-12-09 mezclaba valores/esperado del motor con probabilidades del
  modelo a largo plazo, así que ninguna tesis formalizable cuadraba a
  medio céntimo (0/555) aunque las probabilidades del motor, guardadas
  en la traza de la corrida (``valuation_models.calculation_trace``),
  cuadran en 554/554. Si los pesos persistidos no cuadran, se busca la
  corrida de la misma empresa y tenant cuyos bear/base/bull coinciden
  con los de la tesis y cuyos pesos de traza reproducen el esperado a
  medio céntimo (réplica exacta previa, sin compilar a ciegas); solo
  entonces se formaliza con esos pesos, declarados en el fichero y en
  el sello. Sin corrida que cuadre, no se relaja nada: queda sin sello.
- Los fallos deterministas registrados por una versión anterior del
  backfill (sin ``backfill_version`` en el audit) no se saltan: aquella
  pasada no conocía la recuperación y saltarlas dejaría las 555 sin
  sellar para siempre.
- Tras compilar se relee con bloqueo breve (SKIP LOCKED en PostgreSQL).
  Si está ocupada, si dejó de estar publicada, si las
  cifras cambiaron durante la compilación o si otro proceso ya la selló,
  no se escribe nada (nunca se adjunta un sello a datos que ya no son
  los compilados).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Text, cast, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AuditLog, Company, ThesisVersion, ValuationModel, ValuationOutput
from app.services.audit_service import record_audit_event
from app.services.thesis_lean_seal import LEAN_SEAL_KEY, lean_seal_of

logger = logging.getLogger(__name__)

AUDIT_SEALED = "thesis.lean_backfill_sealed"
AUDIT_NOT_SEALED = "thesis.lean_backfill_not_sealed"

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

# Versión del procedimiento de backfill que se estampa en el audit de
# fallo determinista. La 1 (sin estampa) no recuperaba pesos de la traza;
# sus fallos se reintentan una vez con el procedimiento actual.
BACKFILL_VERSION = 2

# Motivos del núcleo (thesis_lean.verify_lean_source) que son del entorno,
# no de la tesis: reintentar cuando el entorno se arregle puede sellar.
_ENVIRONMENT_PREFIXES = (
    "Lean no instalado",
    "No se pudo identificar el compilador",
    "No se pudo ejecutar Lean",
)
_TIMEOUT_PREFIX = "Lean supero"


def _classify_failure(reason: str | None) -> str:
    """``environment`` | ``timeout`` | ``deterministic`` para un no-compila."""
    text = reason or ""
    if text.startswith(_ENVIRONMENT_PREFIXES):
        return "environment"
    if text.startswith(_TIMEOUT_PREFIX):
        return "timeout"
    return "deterministic"


def _identity_of(core: Any, inp: Any) -> str:
    """Identidad de la evidencia; el núcleo real ya la trae en el input."""
    fn = getattr(core, "evidence_identity", None)
    if callable(fn):
        try:
            return str(fn(inp) or "")
        except Exception:  # noqa: BLE001 - sin identidad no se sella a ciegas
            return ""
    return ""


def _matches_verified_source(
    core: Any, thesis: ThesisVersion, ticker: str, identity: str, source: str,
    recovered: dict[str, Any] | None = None,
) -> bool:
    """Reproducir la fuente es local; no volver a invocar al compilador bajo el bloqueo."""
    if not identity or (thesis.valuation_basis is not None and not isinstance(thesis.valuation_basis, dict)):
        return False
    try:
        fresh = (
            core.from_thesis_version(
                thesis, ticker,
                probabilities=recovered["probabilities"],
                probability_source=recovered["probability_source"],
                valuation_model_id=recovered["valuation_model_id"],
            )
            if recovered else core.from_thesis_version(thesis, ticker)
        )
        if fresh is None:
            return False
        fresh_identity = getattr(fresh, "evidence_identity", "") or _identity_of(core, fresh)
        # La identidad no incluye la descripción de una regla, pero el fichero
        # y su SHA sí. Comparar con el texto que ya validó seal_payload.
        return fresh_identity == identity and core.generate_lean_source(fresh) == source
    except (ArithmeticError, AttributeError, TypeError, ValueError):
        # Una edición incompatible durante Lean no debe abortar la tanda.
        return False


def _known_deterministic_failures(db: Session, thesis_ids: list[int]) -> set[tuple[str, str]]:
    """(thesis_id, evidence_identity) ya registrados como no compilables."""
    if not thesis_ids:
        return set()
    rows = db.scalars(
        select(AuditLog).where(
            AuditLog.action == AUDIT_NOT_SEALED,
            AuditLog.resource_type == "thesis_version",
            AuditLog.resource_id.in_([str(i) for i in thesis_ids]),
        )
    ).all()
    known: set[tuple[str, str]] = set()
    for row in rows:
        state = row.after_state if isinstance(row.after_state, dict) else {}
        # Fallos de un procedimiento anterior (p. ej. sin recuperación de
        # pesos de la traza) se reintentan: no prueban que hoy no compile.
        if state.get("backfill_version") != BACKFILL_VERSION:
            continue
        identity = state.get("evidence_identity")
        if row.resource_id and isinstance(identity, str) and identity:
            known.add((row.resource_id, identity))
    return known


_VALUE_MATCH_TOLERANCE = Decimal("0.001")


def _engine_probability_candidates(db: Session, thesis: ThesisVersion) -> list[dict[str, Any]]:
    """Corridas del motor que pudieron producir esta tesis, de más a menos cercana.

    Misma empresa y tenant, bear/base/bull de ``valuation_outputs``
    coincidentes con los persistidos en la tesis (columnas Numeric(20,4),
    sin desenvolver el payload) y pesos en la traza
    (``calculation_trace.scenarios.<nombre>.definition.probability``).
    Que una candidata sea la buena lo decide quien llama comprobando que
    sus pesos reproducen el esperado a medio céntimo; aquí solo se
    ordenan por cercanía temporal a la creación de la tesis.
    """
    values = {name: getattr(thesis, f"{name}_value", None) for name in ("bear", "base", "bull")}
    if any(value is None for value in values.values()):
        return []
    query = (
        select(
            ValuationOutput.valuation_model_id,
            ValuationOutput.scenario,
            ValuationOutput.value_per_share,
            ValuationModel.created_at,
            ValuationModel.calculation_trace,
        )
        .join(ValuationModel, ValuationModel.id == ValuationOutput.valuation_model_id)
        .where(
            ValuationModel.company_id == thesis.company_id,
            ValuationOutput.scenario.in_(tuple(values)),
        )
    )
    if thesis.tenant_id is not None:
        query = query.where(
            or_(ValuationModel.tenant_id == thesis.tenant_id, ValuationModel.tenant_id.is_(None))
        )
    runs: dict[int, dict[str, Any]] = {}
    for model_id, scenario, value_per_share, created_at, trace in db.execute(query).all():
        run = runs.setdefault(
            model_id, {"valuation_model_id": model_id, "created_at": created_at, "trace": trace, "values": {}}
        )
        run["values"][scenario] = value_per_share
    candidates: list[dict[str, Any]] = []
    for run in runs.values():
        if set(run["values"]) != set(values):
            continue
        try:
            if any(
                abs(Decimal(str(run["values"][name])) - Decimal(str(values[name])))
                > _VALUE_MATCH_TOLERANCE
                for name in values
            ):
                continue
        except (InvalidOperation, ValueError):
            continue
        trace = run["trace"] if isinstance(run["trace"], dict) else {}
        scenarios = trace.get("scenarios") if isinstance(trace.get("scenarios"), dict) else {}
        probabilities: dict[str, Any] = {}
        for name in values:
            scenario = scenarios.get(name) if isinstance(scenarios.get(name), dict) else {}
            definition = scenario.get("definition") if isinstance(scenario.get("definition"), dict) else {}
            probability = definition.get("probability")
            if not isinstance(probability, (int, float)) or isinstance(probability, bool):
                probabilities = {}
                break
            probabilities[name] = probability
        if probabilities:
            candidates.append({
                "probabilities": probabilities,
                "probability_source": "valuation_trace",
                "valuation_model_id": run["valuation_model_id"],
                "_created_at": run["created_at"],
            })

    def _distance(candidate: dict[str, Any]) -> float:
        created, thesis_created = candidate["_created_at"], thesis.created_at
        if not isinstance(created, datetime) or not isinstance(thesis_created, datetime):
            return float("inf")
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if thesis_created.tzinfo is None:
            thesis_created = thesis_created.replace(tzinfo=UTC)
        return abs((created - thesis_created).total_seconds())

    candidates.sort(key=_distance)
    for candidate in candidates:
        del candidate["_created_at"]
    return candidates


def _result(thesis: ThesisVersion, ticker: str, status: str, reason: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "thesis_id": thesis.id,
        "ticker": ticker,
        "version": thesis.version,
        "status": status,
    }
    if reason:
        out["reason"] = reason[:500]
    return out


def backfill_published_lean_seals(
    db: Session,
    *,
    limit: int = DEFAULT_LIMIT,
    after_id: int = 0,
    timeout_seconds: float | None = None,
    dry_run: bool = False,
    core: Any = None,
    settings: Any = None,
) -> dict[str, Any]:
    """Sella una tanda de tesis publicadas sin sello. Devuelve el parte.

    ``dry_run`` inventaría sin compilar ni escribir. ``core`` y
    ``settings`` son inyectables para tests; en producción son
    ``app.services.thesis_lean`` y la configuración real. Respeta el
    interruptor del sello: con ``THESIS_LEAN_SEAL_ENABLED=false`` no
    escribe (el backfill no resucita un sello apagado a propósito).
    """
    settings = settings if settings is not None else get_settings()
    limit = max(1, min(int(limit), MAX_LIMIT))
    report: dict[str, Any] = {
        "dry_run": dry_run,
        "limit": limit,
        "after_id": after_id,
        "scanned": 0,
        "sealed": 0,
        "sealed_with_recovered_probabilities": 0,
        "would_seal_attempt": 0,
        "already_sealed": 0,
        "not_formalizable": 0,
        "not_sealed_deterministic": 0,
        "not_sealed_transient": 0,
        "skipped_known_failure": 0,
        "stale_skipped": 0,
        "environment_unavailable": False,
        "seal_disabled": False,
        "next_after_id": after_id,
        "results": [],
    }
    if not dry_run and not bool(getattr(settings, "thesis_lean_seal_enabled", False)):
        report["seal_disabled"] = True
        return report

    if core is None:
        from app.services import thesis_lean as core  # noqa: PLC0415 - import perezoso, como en aprobación

    timeout = timeout_seconds
    if timeout is None:
        timeout = getattr(settings, "thesis_lean_timeout_seconds", 15.0)
    bounded = getattr(core, "bounded_timeout", None)
    if callable(bounded):
        timeout = bounded(timeout)
    else:
        timeout = max(0.1, min(float(timeout), 30.0))

    # Una omisión hace rollback y expira todas las entidades de la sesión.
    # Conservar claves escalares: si también borran la siguiente tesis, se
    # puede informar y avanzar sin acceder a una instancia ORM eliminada.
    candidates = db.execute(
        select(ThesisVersion.id, ThesisVersion.company_id, ThesisVersion.tenant_id, ThesisVersion.version, Company.ticker)
        .outerjoin(Company, Company.id == ThesisVersion.company_id)
        .where(ThesisVersion.status == "published", ThesisVersion.id > after_id)
        .order_by(ThesisVersion.id.asc())
        .limit(limit)
    ).all()
    known_failures = _known_deterministic_failures(db, [t.id for t in candidates])

    last_completed_id = after_id
    for thesis_id, company_id, tenant_id, version, company_ticker in candidates:
        ticker = company_ticker or ""
        report["scanned"] += 1
        stale = {
            "thesis_id": thesis_id,
            "ticker": ticker,
            "version": version,
            "status": "stale_skipped",
            "reason": "tesis ocupada o modificada durante el sellado",
        }
        thesis = db.get(ThesisVersion, thesis_id, populate_existing=True)
        if (
            thesis is None or thesis.status != "published" or thesis.company_id != company_id
            or thesis.tenant_id != tenant_id or thesis.version != version or not ticker
        ):
            report["stale_skipped"] += 1
            report["results"].append(stale)
            last_completed_id = thesis_id
            continue

        if lean_seal_of(thesis) is not None:
            report["already_sealed"] += 1
            report["results"].append(_result(thesis, ticker, "already_sealed"))
            last_completed_id = thesis.id
            continue

        try:
            inp = core.from_thesis_version(thesis, ticker)
        except Exception as exc:  # noqa: BLE001 - una tesis rara no tumba la tanda
            logger.warning("backfill Lean: tesis id=%s no formalizable (%s)", thesis.id, type(exc).__name__)
            inp = None
        if inp is None:
            # Barato de re-comprobar (sin compilar): no se registra como
            # definitivo; si mañana hay escenarios, la siguiente pasada sella.
            report["not_formalizable"] += 1
            report["results"].append(
                _result(thesis, ticker, "not_formalizable", "la tesis no tiene datos formalizables en Lean")
            )
            last_completed_id = thesis.id
            continue

        # Si los pesos persistidos no cuadran con el esperado (mezcla
        # histórica de modelos), probar los pesos de la traza del motor:
        # solo entran si reproducen el esperado a medio céntimo en la
        # réplica exacta; la proposición Lean no se relaja.
        recovered: dict[str, Any] | None = None
        expected_foots = getattr(core, "expected_foots", None)
        if callable(expected_foots) and not expected_foots(inp):
            for candidate in _engine_probability_candidates(db, thesis):
                try:
                    recovered_inp = core.from_thesis_version(
                        thesis, ticker,
                        probabilities=candidate["probabilities"],
                        probability_source=candidate["probability_source"],
                        valuation_model_id=candidate["valuation_model_id"],
                    )
                except Exception:  # noqa: BLE001 - candidata rara: probar la siguiente
                    recovered_inp = None
                if recovered_inp is not None and expected_foots(recovered_inp):
                    inp, recovered = recovered_inp, candidate
                    break

        identity = getattr(inp, "evidence_identity", "") or _identity_of(core, inp)
        if identity and (str(thesis.id), identity) in known_failures:
            report["skipped_known_failure"] += 1
            report["results"].append(
                _result(thesis, ticker, "skipped_known_failure", "ya registrado: no compila con estas cifras")
            )
            last_completed_id = thesis.id
            continue

        if dry_run:
            report["would_seal_attempt"] += 1
            if recovered:
                report["sealed_with_recovered_probabilities"] += 1
            result = _result(thesis, ticker, "would_seal_attempt")
            if recovered:
                result["probability_source"] = recovered["probability_source"]
            report["results"].append(result)
            last_completed_id = thesis.id
            continue

        try:
            source = core.generate_lean_source(inp)
            verification = core.verify_lean_source(source, timeout=timeout)
            seal = core.seal_payload(inp, verification)
        except Exception as exc:  # noqa: BLE001 - transitorio: se reintenta en otra pasada
            logger.warning("backfill Lean: verificación no disponible para id=%s: %s", thesis.id, exc)
            report["not_sealed_transient"] += 1
            report["results"].append(
                _result(
                    thesis, ticker, "not_sealed_transient",
                    f"verificación no disponible: {type(exc).__name__}",
                )
            )
            last_completed_id = thesis.id
            continue

        if not seal:
            reason = getattr(verification, "error", None) or "el fichero Lean no compiló"
            kind = _classify_failure(reason)
            if kind == "environment":
                # Sin compilador fallaría toda la tanda igual: parar aquí
                # y no avanzar el cursor sobre esta tesis, para reintentarla
                # cuando el entorno esté arreglado.
                report["environment_unavailable"] = True
                report["not_sealed_transient"] += 1
                report["results"].append(_result(thesis, ticker, "not_sealed_transient", reason))
                logger.warning("backfill Lean detenido: %s", reason)
                break
            if kind == "timeout":
                report["not_sealed_transient"] += 1
                report["results"].append(_result(thesis, ticker, "not_sealed_transient", reason))
                last_completed_id = thesis.id
                continue
            # Determinista: sin sello, registrado con la identidad de la
            # evidencia para no recompilar lo mismo en cada pasada.
            record_audit_event(
                db,
                action=AUDIT_NOT_SEALED,
                resource_type="thesis_version",
                resource_id=str(thesis.id),
                tenant_id=thesis.tenant_id,
                after_state={
                    "ticker": ticker,
                    "version": thesis.version,
                    "evidence_identity": identity,
                    "reason": str(reason)[:500],
                    "via": "lean_backfill",
                    "backfill_version": BACKFILL_VERSION,
                    "probability_source": (
                        recovered["probability_source"] if recovered else "thesis"
                    ),
                },
            )
            failure = _result(thesis, ticker, "not_sealed_deterministic", str(reason))
            db.commit()
            report["not_sealed_deterministic"] += 1
            report["results"].append(failure)
            last_completed_id = thesis_id
            continue

        # No mantener un bloqueo durante Lean. Una lectura normal seguida de
        # UPDATE permite pisar ediciones o sellos concurrentes incluso aunque
        # la identidad fuese correcta al releer. Refrescar también el identity map.
        raw_basis = cast(ThesisVersion.valuation_basis, Text)
        raw_date = cast(ThesisVersion.updated_at, Text)
        snapshot = db.execute(
            select(ThesisVersion, raw_basis.label("basis_snapshot"), raw_date.label("date_snapshot"))
            .join(Company, Company.id == ThesisVersion.company_id)
            .where(
                ThesisVersion.id == thesis.id,
                ThesisVersion.status == "published",
                ThesisVersion.company_id == company_id,
                ThesisVersion.tenant_id == tenant_id,
                Company.ticker == ticker,
            )
            # El ticker también está en el fichero y reside en la empresa.
            .with_for_update(of=[ThesisVersion, Company], skip_locked=True)
            .execution_options(populate_existing=True)
        ).one_or_none()
        if snapshot is None:
            db.rollback()
            report["stale_skipped"] += 1
            report["results"].append(stale)
            last_completed_id = thesis_id
            continue
        thesis, basis_snapshot, date_snapshot = snapshot
        if lean_seal_of(thesis) is not None:
            already_sealed = _result(thesis, ticker, "already_sealed")
            db.rollback()
            report["already_sealed"] += 1
            report["results"].append(already_sealed)
            last_completed_id = already_sealed["thesis_id"]
            continue
        if not _matches_verified_source(core, thesis, ticker, identity, source, recovered):
            db.rollback()
            report["stale_skipped"] += 1
            report["results"].append(stale)
            last_completed_id = thesis_id
            continue

        # SQLite ignora FOR UPDATE: comparar también los valores en disco
        # (sin reserializar el JSON; otro sello conserva la fecha). Asignar
        # la propia columna evita tanto el onupdate como restaurar una fecha vieja.
        basis = thesis.valuation_basis or {}
        written = db.execute(
            update(ThesisVersion)
            .where(
                ThesisVersion.id == thesis.id,
                ThesisVersion.status == "published",
                ThesisVersion.company_id == company_id,
                ThesisVersion.tenant_id == tenant_id,
                select(Company.id).where(Company.id == company_id, Company.ticker == ticker).exists(),
                raw_basis.is_not_distinct_from(basis_snapshot),
                raw_date == date_snapshot,
            )
            .values(valuation_basis={**basis, LEAN_SEAL_KEY: seal}, updated_at=ThesisVersion.updated_at)
            .execution_options(synchronize_session=False)
        ).rowcount
        if written != 1:
            db.rollback()
            report["stale_skipped"] += 1
            report["results"].append(stale)
            last_completed_id = thesis_id
            continue
        record_audit_event(
            db,
            action=AUDIT_SEALED,
            resource_type="thesis_version",
            resource_id=str(thesis.id),
            tenant_id=thesis.tenant_id,
            after_state={
                "ticker": ticker,
                "version": thesis.version,
                "evidence_identity": identity,
                "sha256": seal.get("sha256"),
                "via": "lean_backfill",
                "backfill_version": BACKFILL_VERSION,
                "probability_source": (
                    recovered["probability_source"] if recovered else "thesis"
                ),
            },
        )
        success = _result(thesis, ticker, "sealed")
        if recovered:
            success["probability_source"] = recovered["probability_source"]
            report["sealed_with_recovered_probabilities"] += 1
        db.commit()
        db.expire(thesis)
        report["sealed"] += 1
        report["results"].append(success)
        last_completed_id = thesis_id

    report["next_after_id"] = last_completed_id
    return report
