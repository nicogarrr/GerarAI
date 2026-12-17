"""Job en segundo plano del panel de expertos (fundamental/valoración/riesgo/noticias/fiscal).

Auditoría A21 (2026-12-12): el panel estaba encendido en producción
(EXPERT_TEAM_ENABLED=1) pero nada lo disparaba desde la UI — la pantalla de
tesis solo leía GET /thesis/{ticker}/experts y ``runResearchWorkflow`` no
tenía ningún llamante, así que ``workflow_runs`` no tenía ni una corrida de
``ExpertTeamThesisWorkflow`` y el panel nunca se pintaba. Este job es el
disparador que faltaba, con el mismo sobre durable que el desglose SOTP
(``workflow_runs`` + Dramatiq, cola ``thesis``): un clic encola, el actor
corre el equipo y el resultado queda donde la vista ya lo lee
(``status="completed"`` + ``result_payload["result"]``). El informe no crea
una versión de la tesis fundamental. Una corrida activa del
mismo tenant y ticker se reutiliza (no se duplica ni se gasta cuota dos
veces). Con el flag apagado la ruta responde 404 y aquí no se encola nada.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, desc, func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.entities import WorkflowRun

logger = logging.getLogger(__name__)

WORKFLOW_NAME = "ExpertTeamThesisWorkflow"
ACTIVE_STATUSES = ("queued", "running")
#: Una corrida activa más vieja que esto se da por muerta (el worker se reinició).
STALE_AFTER = timedelta(minutes=20)


def job_payload(run: WorkflowRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    result = dict(run.result_payload or {})
    raw = result.get("result")
    team = raw if isinstance(raw, dict) else {}
    reports = [r for r in team.get("reports") or [] if isinstance(r, dict)]
    # El workflow síncrono puede completar sus pasos sin producir un informe.
    # El botón solo entiende completed/failed y no debe anunciar un éxito vacío.
    status, error_class = run.status, run.error_class
    if status == "succeeded":
        report = result.get("expert_report")
        if isinstance(report, dict) and report.get("status") == "draft":
            status = "completed"
        else:
            status = "failed"
            error_class = "NoExpertAnswered" if "expert_report" in result else "ExpertReportUnavailable"
    elif status in ACTIVE_STATUSES and _stale(run, datetime.now(UTC)):
        # Permite reintentar sin escribir en GET. enqueue cierra la corrida vieja.
        status, error_class = "failed", "StaleRun"
    return {
        "id": run.id,
        "status": status,
        "ticker": (run.input_payload or {}).get("ticker"),
        "plan": list(team.get("plan") or []),
        "answered": [
            str(r.get("expert") or "")
            for r in reports
            if any(isinstance(c, dict) and not c.get("reason") for c in r.get("claims") or [])
        ],
        "thesis_version_id": result.get("thesis_version_id"),
        "error_class": error_class,
        "created_at": run.created_at.isoformat() if getattr(run, "created_at", None) else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def latest_run(db: Session, ticker: str) -> WorkflowRun | None:
    # El ámbito ORM por tenant filtra la consulta como en GET /thesis/{ticker}/experts.
    # Una corrida síncrona más reciente no debe ocultar un job aún en curso:
    # /job dejaría de seguirlo y /run volvería a encolarlo gastando cuota.
    active = and_(
        WorkflowRun.status.in_(ACTIVE_STATUSES),
        func.coalesce(WorkflowRun.started_at, WorkflowRun.created_at) > datetime.now(UTC) - STALE_AFTER,
    )
    return db.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.workflow_name == WORKFLOW_NAME,
            WorkflowRun.input_payload["ticker"].as_string() == ticker.upper(),
        )
        .order_by(case((active, 0), else_=1), desc(WorkflowRun.id))
        .limit(1)
    )


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _stale(run: WorkflowRun, now: datetime) -> bool:
    stamp = _utc(run.started_at) or _utc(run.created_at)
    return stamp is not None and now - stamp >= STALE_AFTER


def _dispatch(run: WorkflowRun) -> None:
    from app.workers.dramatiq_app import generate_expert_team_job

    generate_expert_team_job.send(run.id)


def enqueue(db: Session, ticker: str, *, dispatch=None) -> tuple[WorkflowRun, bool]:
    """Encola (o devuelve la activa). ``dispatch`` inyectable en tests."""
    ticker = ticker.upper()
    tenant_id = db.info.get("tenant_id")
    user_id = str(db.info.get("user_id") or "").strip() or None
    active = latest_run(db, ticker)
    now = datetime.now(UTC)
    if active is not None and active.status in ACTIVE_STATUSES:
        if not _stale(active, now):
            return active, False
        active.status = "failed"
        active.error_class = "StaleRun"
        active.error_message = "El trabajo anterior no terminó (worker reiniciado)"
        active.finished_at = now
    payload: dict[str, Any] = {"ticker": ticker}
    if tenant_id is not None:
        payload["tenant_id"] = int(tenant_id)
    if user_id is not None:
        payload["user_id"] = user_id
    run = WorkflowRun(
        tenant_id=tenant_id,
        workflow_name=WORKFLOW_NAME,
        execution_mode="expert_team",
        status="queued",
        idempotency_key=f"expert-team:{ticker}:{uuid.uuid4().hex}",
        input_payload=payload,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    try:
        (dispatch or _dispatch)(run)
    except Exception as exc:  # noqa: BLE001 - sin broker no hay trabajo: fallo honesto
        run.status = "failed"
        run.error_class = type(exc).__name__
        run.error_message = "No se pudo encolar el trabajo"
        run.finished_at = datetime.now(UTC)
        db.commit()
    return run, True


def run_job(run_id: int, *, reasoner=None, session_factory=None) -> None:
    """Ejecuta una corrida encolada: equipo completo y su informe no publicado."""
    import contextlib

    from app.models.entities import Company
    from app.services.async_bridge import run_from_any_context
    from app.services.company_resolver import resolve_company
    from app.services.expert_team.service import build_team, run_context
    from app.services.expert_team.thesis_store import prepare_team_report

    db = (session_factory or SessionLocal)()
    stack = contextlib.ExitStack()
    try:
        run = db.scalar(
            select(WorkflowRun)
            .where(WorkflowRun.id == run_id)
            .execution_options(include_all_tenants=True)
        )
        if run is None or run.workflow_name != WORKFLOW_NAME or run.status not in ACTIVE_STATUSES:
            return
        payload = dict(run.input_payload or {})
        tenant_id = payload.get("tenant_id")
        if tenant_id is not None:
            db.info["tenant_id"] = int(tenant_id)
            db.info["user_id"] = payload.get("user_id")
            try:
                from app.llm.tenant_config import tenant_llm_config_scope
                from app.services.tenant_llm_settings_service import load_config_for_tenant

                stack.enter_context(tenant_llm_config_scope(load_config_for_tenant(db, int(tenant_id))))
            except Exception as exc:  # noqa: BLE001 - sin configuración propia, la de la app
                logger.info("expert team: sin config LLM del tenant (%s)", type(exc).__name__)
        run.status = "running"
        run.started_at = datetime.now(UTC)
        db.commit()
        ticker = str(payload.get("ticker") or "").upper()
        company = resolve_company(db, ticker) or db.scalar(select(Company).where(Company.ticker == ticker))
        if company is None:
            run.status = "failed"
            run.error_class = "CompanyNotFound"
            run.error_message = "Empresa desconocida"
            run.finished_at = datetime.now(UTC)
            db.commit()
            return
        team = build_team(db, reasoner=reasoner)
        ctx = run_context(db, ticker=ticker, mode="thesis")
        result = run_from_any_context(team.run(ctx)).to_dict()
        report = prepare_team_report(result, ticker, workflow_run_id=run.id)
        if report["expert_report"] is None:
            # Una corrida vacía no debe tapar el último informe con evidencia.
            run.result_payload = {"status": "failed", **report}
            run.status = "failed"
            run.error_class = "NoExpertAnswered"
            run.error_message = "Ningún experto respondió con afirmaciones con fuente"
            run.finished_at = datetime.now(UTC)
            db.commit()
            return
        # La vista (expert_team.view) lee status="completed" y result_payload["result"].
        run.result_payload = {"status": "completed", **report}
        run.status = "completed"
        run.error_class = None
        run.error_message = None
        run.finished_at = datetime.now(UTC)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("expert team job %s falló", run_id)
        try:
            run = db.get(WorkflowRun, run_id, execution_options={"include_all_tenants": True})
            if run is not None and run.status in ACTIVE_STATUSES:
                run.status = "failed"
                run.error_class = type(exc).__name__
                run.error_message = "El equipo de expertos no pudo completar la corrida"
                run.finished_at = datetime.now(UTC)
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    finally:
        stack.close()
        db.close()


__all__ = ["ACTIVE_STATUSES", "WORKFLOW_NAME", "enqueue", "job_payload", "latest_run", "run_job"]
