"""Laboratorio de estrategias: lecturas y corrida del lote sin flag.

Las lecturas (veredictos, comparación, calidad de datos, prerregistros)
se montan sin flag: /propicks/estrategias las necesita y sin ellas la
página solo enseñaba un error de carga. Ejecutar el lote tampoco exige
ya ``CAVAAI_ENABLE_STRATEGY_LAB``: el compose de producción ni inyecta
la variable, así que el botón de auditoría nacía deshabilitado y el
veredicto no podía llegar nunca. La corrida es del tenant autenticado,
idempotente por huella del panel y devuelve ``datos_pendientes`` sin
escribir nada si faltan series. Crear prerregistros sigue tras flag.
"""
import os
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.tenancy import tenant_filters
from app.core.ui_errors import ui_error
from app.models.strategy_lab_preregistration import StrategyLabPreregistration
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services.strategy_lab_comparison import compare_verdicts
from app.services.strategy_lab_data_quality import ticker_report, universe_report
from app.services.strategy_lab_prereg import registrar
from app.services.strategy_lab_runner import VERSION, cargar_panel, ejecutar_lote, panel_resumen
from app.services.strategy_lab_universe import point_in_time_universe

router = APIRouter()


def _lab_enabled() -> bool:
    return os.getenv("CAVAAI_ENABLE_STRATEGY_LAB") == "1"


def _require_lab_enabled() -> None:
    if not _lab_enabled():
        raise HTTPException(status_code=404, detail="Not Found")


@router.get("/data-quality")
async def data_quality(db: Session = Depends(get_db)) -> dict:
    return await run_in_threadpool(universe_report, db)


@router.get("/data-quality/{ticker}")
async def data_quality_ticker(ticker: str = Path(min_length=1, max_length=20), db: Session = Depends(get_db)) -> dict:
    report = await run_in_threadpool(ticker_report, db, ticker)
    if report is None:
        raise HTTPException(status_code=404, detail=ui_error(404, "company_not_registered").detail)
    return report


def _verdict_rows(db: Session, limit: int) -> list[dict]:
    rows = db.scalars(
        select(StrategyLabVerdict).where(*tenant_filters(db, StrategyLabVerdict))
        .order_by(StrategyLabVerdict.created_at.desc(), StrategyLabVerdict.id.desc()).limit(limit)
    ).all()
    return [{"run_key": r.run_key, "estrategia": r.strategy_key, "veredicto": r.veredicto,
             "estado": r.estado, "dsr": r.dsr, "n_trials": r.n_trials, "n_obs": r.n_obs,
             "as_of": r.as_of.isoformat() if r.as_of else None,
             "lote": (r.raw or {}).get("lote"), "avisos": r.avisos} for r in rows]


@router.get("/verdicts")
async def verdicts(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)) -> dict:
    """Veredictos guardados, el mas reciente primero. Solo lectura; nada se recalcula."""
    rows = await run_in_threadpool(_verdict_rows, db, limit)
    payload = {"count": len(rows), "verdicts": rows, "puede_ejecutar": True}
    if rows:
        return payload
    # Sin veredictos, la página necesita distinguir «faltan datos» de
    # «datos listos, auditoría sin correr»: el resumen del panel lo dice
    # con series y sesiones reales, sin ejecutar nada.
    return {**payload, "panel": await run_in_threadpool(panel_resumen, db)}


@router.get("/comparison")
async def comparison(db: Session = Depends(get_db)) -> dict:
    """Comparación riesgo/rentabilidad/consistencia del último veredicto por estrategia."""
    rows = await run_in_threadpool(_verdict_rows, db, 100)
    return compare_verdicts(rows)


@router.get("/universe")
async def universe(as_of: date = Query(...), db: Session = Depends(get_db)) -> dict:
    """Universo point-in-time en ``as_of``: sin lookahead y con las deslistadas dentro."""
    return await run_in_threadpool(point_in_time_universe, db, as_of)


@router.post("/runs", status_code=201)
async def run_lote_endpoint(seed: int = Query(0, ge=0, le=1_000_000), db: Session = Depends(get_db)) -> dict:
    """Corre el lote sobre los datos guardados y guarda un veredicto por candidata (idempotente).

    Sin los 8 ETFs y el T-bill devuelve ``datos_pendientes`` y no escribe nada.
    Sin flag de entorno: ver el docstring del módulo.
    """
    return await run_in_threadpool(ejecutar_lote, db, db.info.get("tenant_id"), seed=seed)


class PreregIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=160)
    hipotesis: str = Field(min_length=1, max_length=4000)
    reglas: dict
    grid: list = Field(default_factory=list, max_length=500)


def _prereg_json(r: StrategyLabPreregistration) -> dict:
    return {"sha": r.sha, "nombre": r.nombre, "hipotesis": r.hipotesis, "reglas": r.reglas, "grid": r.grid,
            "version": r.version, "panel_huella": r.panel_huella, "datos_hasta": r.datos_hasta.isoformat(),
            "registrada_en": r.created_at.isoformat() if r.created_at else None}


@router.post("/preregistrations")
async def crear_prereg(body: PreregIn, db: Session = Depends(get_db)) -> dict:
    """Congela hipotesis, reglas, rejilla y huella de datos antes del backtest. Idempotente; inmutable."""
    _require_lab_enabled()

    def _crear() -> dict:
        panel = cargar_panel(db)
        if panel["estado"] != "ok":
            return {"estado": panel["estado"], "faltan": panel["faltan"], "creada": False}
        try:
            fila, creada = registrar(db, db.info.get("tenant_id"), panel, nombre=body.nombre,
                                     hipotesis=body.hipotesis, reglas=body.reglas, grid=body.grid, version=VERSION)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"estado": "ok", "creada": creada, **_prereg_json(fila)}

    return await run_in_threadpool(_crear)


@router.get("/preregistrations")
async def listar_prereg(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)) -> dict:
    def _leer() -> dict:
        rows = db.scalars(
            select(StrategyLabPreregistration).where(*tenant_filters(db, StrategyLabPreregistration))
            .order_by(StrategyLabPreregistration.created_at.desc(), StrategyLabPreregistration.id.desc())
            .limit(limit)).all()
        return {"count": len(rows), "preregistros": [_prereg_json(r) for r in rows]}

    return await run_in_threadpool(_leer)
