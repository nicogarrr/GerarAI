"""Endpoint de solo lectura: patrones de comportamiento del inversor.

Sin persistencia: se computa al leer del tenant autenticado (get_db fija el
contexto y los guards de escritura). No acepta filas del cliente: solo lee
las operaciones y decisiones verificadas del tenant en Postgres.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.behavior_analytics_service import analyze, load_journal_decisions
from app.services.sim_vs_real_service import load_real_events

router = APIRouter()


@router.get("/patterns")
def behavior_patterns(db: Session = Depends(get_db)) -> dict:
    # Sin lookup de variación previa cableado todavía: el patrón de compra
    # tras subida se devuelve "no_calculable" con motivo, nunca supone 0 %.
    decisions, journal_report = load_journal_decisions(db)
    return analyze(
        load_real_events(db),
        decisions,
        prior_change_pct=None,
        journal_load_report=journal_report,
    )
