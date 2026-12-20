"""Laboratorio de estrategias: lecturas y corrida del lote sin flag.

Las lecturas (veredictos, comparación, calidad de datos, prerregistros)
se montan sin flag: /propicks/estrategias las necesita y sin ellas la
página solo enseñaba un error de carga. Ni la corrida manual ni el lote
diario programado exigen ``CAVAAI_ENABLE_STRATEGY_LAB``: es el mismo
cálculo idempotente sobre datos guardados, y exigir el flag solo para la
corrida programada dejaba la página sin veredicto salvo clic manual.
La corrida es del tenant autenticado, idempotente por huella del panel
y devuelve ``datos_pendientes`` sin escribir nada si faltan series.
Crear prerregistros sigue tras flag.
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
from app.services.benchmark_etf_ingest import tenant_tiene_clave_tiingo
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


def _panel_con_frescura(db: Session) -> dict:
    """Resumen del panel + si los ETF se actualizan solos para este tenant.

    ``actualizacion_etf``: la ingesta diaria esta programada siempre, con
    clave Tiingo del tenant o, sin ella, por el respaldo Yahoo sin clave
    (misma fuente que SPY). ``sin_clave_tiingo`` ya no significa bloqueo;
    se conserva el valor para clientes viejos solo si no hay tenant.
    """
    panel = panel_resumen(db)
    panel["actualizacion_etf"] = "programada"
    panel["fuente_etf"] = (
        "tiingo" if tenant_tiene_clave_tiingo(db, db.info.get("tenant_id")) else "yahoo"
    )
    return panel


@router.get("/verdicts")
async def verdicts(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)) -> dict:
    """Veredictos guardados, el mas reciente primero. Solo lectura; nada se recalcula."""
    rows = await run_in_threadpool(_verdict_rows, db, limit)
    # El panel va SIEMPRE, tambien con veredictos: sin el, un veredicto
    # calculado sobre series de hace 13 dias se enseñaba como vigente y
    # la frescura solo se declaraba en el estado vacio. Pero es auxiliar:
    # si su consulta falla, los veredictos guardados siguen saliendo con
    # panel=None (la pagina declara la frescura no confirmada) en vez de
    # tumbar la lectura entera como «motor no responde» sin veredicto.
    try:
        panel = await run_in_threadpool(_panel_con_frescura, db)
    except Exception:  # noqa: BLE001 - degradar el panel, no la lectura
        await run_in_threadpool(db.rollback)
        panel = None
    return {"count": len(rows), "verdicts": rows, "puede_ejecutar": True, "panel": panel}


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
    # Manual = forzar: re-juzga por huella aunque ya haya veredicto con
    # el mismo corte (correcciones de cierres). La programada no fuerza.
    return await run_in_threadpool(ejecutar_lote, db, db.info.get("tenant_id"), seed=seed, forzar=True)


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
