"""Corrida del lote del Strategy Lab sobre datos guardados (PR 6a). 0 EUR, sin red.

Lee ``benchmark_prices`` (SPY, 7 ETFs y DTB3), arma el panel comun, corre ``run_lote`` con las
candidatas hmp04, hmp09 y el benchmark SPY a 10 % de vol, y guarda un veredicto por candidata.

Reglas:
- Sin los 8 ETFs con cierre ajustado y la serie DTB3 no se corre nada ni se escribe nada: estado
  ``datos_pendientes`` con la lista de lo que falta. Nunca se rellena una serie ausente.
- DTB3 es un tipo (% anual), no un precio: se guarda en ``close`` con ``adj_close`` NULL por
  diseño (el validador de ingesta lo exige) y se lee de ``close``. Los ETFs se leen de
  ``adj_close``; un ETF solo con ``close`` sigue contando como ausente.
- Solo fechas en las que existen los 8 ETFs. DTB3 se arrastra hasta 7 dias naturales (los festivos
  no tienen dato); un hueco mayor descarta la fecha y se cuenta.
- El holdout no se toca aqui: esta corrida solo explora ``[0, fin)``. La evaluacion final es
  aparte y pasa por ``HoldoutLedger``.
- Idempotente: ``run_key`` incluye la huella de los datos, la semilla y el holdout.
"""
from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models.benchmark_price import BenchmarkPrice
from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services.benchmark_etf_ingest import TBILL_SYMBOL
from app.services.market_calendar import market_session_dates
from app.services.strategy_lab_candidatas import (
    ETFS_8,
    benchmark_spy_vol10,
    hmp04_erc_filtro12m,
    hmp09_erc_filtro12m_vol10,
)
from app.services.strategy_lab_checks import comprobaciones
from app.services.strategy_lab_lote import run_lote
from app.services.strategy_lab_prereg import estado_prereg
from app.services.strategy_lab_validation import HOLDOUT_SESSIONS
from app.services.strategy_lab_verdicts import persist_lab_verdict

MAX_HUECO_TBILL_DIAS = 7
# v2: veredicto compuesto (fallos degradan el verde), previas 86/213 en el
# contador DSR y benchmark como referencia. La version entra en run_key y
# en el atajo de vigente: sin bump, el veredicto viejo se servia para siempre.
VERSION = "lote_runner_v2"
AVISOS = [
    "Datos de uso personal (Tiingo Starter gratis y FRED); cierres ajustados por dividendos y splits.",
    "T-bill DTB3 arrastrado hasta 7 dias naturales; fechas con hueco mayor descartadas.",
]


def _valor_util():
    """Valor que cuenta por serie: ``close`` para DTB3 (tipo % anual, sin
    ajustar) y ``adj_close`` para los ETFs. DTB3 puede valer 0 o negativo,
    asi que no se exige > 0; basta que el valor exista."""
    return case(
        (BenchmarkPrice.symbol == TBILL_SYMBOL, BenchmarkPrice.close),
        else_=BenchmarkPrice.adj_close,
    )


def _fila_util():
    """Fila utilizable del panel: DTB3 con ``close`` (su ``adj_close`` es
    NULL por diseño) o ETF con ``adj_close``. Un ETF solo con ``close``
    no cuenta: sin ajuste por dividendos/splits no es comparable."""
    return or_(
        and_(BenchmarkPrice.symbol == TBILL_SYMBOL, BenchmarkPrice.close.isnot(None)),
        and_(BenchmarkPrice.symbol.in_(ETFS_8), BenchmarkPrice.adj_close.isnot(None)),
    )


def _dtb3_cubre_fecha(dia: date, ultimo_tbill: date | None) -> bool:
    return ultimo_tbill is not None and 0 <= (dia - ultimo_tbill).days <= MAX_HUECO_TBILL_DIAS


def cargar_panel(db: Session) -> dict[str, Any]:
    """Panel comun de los 8 ETFs mas el T-bill. ``estado`` ok o datos_pendientes."""
    simbolos = (*ETFS_8, TBILL_SYMBOL)
    rows = db.execute(
        select(BenchmarkPrice.symbol, BenchmarkPrice.date, _valor_util())
        .where(BenchmarkPrice.symbol.in_(simbolos), _fila_util())
    ).all()
    series: dict[str, dict[date, float]] = {s: {} for s in simbolos}
    for sym, dia, valor in rows:
        series[sym][dia] = float(valor)
    faltan = [s for s in simbolos if not series[s]]
    if faltan:
        return {"estado": "datos_pendientes", "faltan": faltan, "avisos": list(AVISOS)}
    comunes = sorted(set.intersection(*(set(series[s]) for s in ETFS_8)))
    tb_dias = sorted(series[TBILL_SYMBOL])
    fechas: list[date] = []
    tbill: list[float] = []
    descartadas = 0
    j = -1
    for dia in comunes:
        while j + 1 < len(tb_dias) and tb_dias[j + 1] <= dia:
            j += 1
        if not _dtb3_cubre_fecha(dia, tb_dias[j] if j >= 0 else None):
            descartadas += 1
            continue
        fechas.append(dia)
        tbill.append(series[TBILL_SYMBOL][tb_dias[j]] / 100.0)
    if not fechas:
        return {"estado": "datos_pendientes", "faltan": ["fechas_comunes"], "avisos": list(AVISOS)}
    precios = {s: [series[s][d] for d in fechas] for s in ETFS_8}
    huella = hashlib.sha256(
        "|".join([VERSION, *(f"{s}:{','.join(repr(v) for v in precios[s])}" for s in ETFS_8),
                  ",".join(repr(v) for v in tbill), ",".join(d.isoformat() for d in fechas)]).encode()
    ).hexdigest()
    return {"estado": "ok", "fechas": fechas, "precios": precios, "tipos": {"TBILL": tbill},
            "huella": huella, "descartadas_tbill": descartadas, "avisos": list(AVISOS)}


def _cobertura_calendario(fechas_etf: set[date], utilizables: set[date],
                          desde: date | None, hasta: date | None) -> dict[str, Any]:
    """Diagnóstico del tramo interior, no valida ni cambia los datos de una corrida."""
    bolsa = "XNYS"  # Calendario de referencia para el panel fijo de ETFs de EE. UU.
    if desde is None or hasta is None:
        return {"bolsa": bolsa, "estado": "no_disponible", "motivo": "sin_fechas_utilizables"}
    try:
        esperadas = set(market_session_dates(bolsa, desde, hasta))
    except ValueError:
        return {"bolsa": bolsa, "estado": "no_disponible", "motivo": "calendario_fuera_de_rango"}
    faltantes = sorted(esperadas - utilizables)
    sin_etf = esperadas - fechas_etf
    return {
        "bolsa": bolsa, "estado": "medido", "desde": desde.isoformat(), "hasta": hasta.isoformat(),
        "sesiones_esperadas": len(esperadas),
        "sesiones_utilizables": len(esperadas & utilizables),
        "sesiones_faltantes": len(faltantes),
        "sin_cierres_etf": len(sin_etf),
        "sin_dtb3_vigente": len(faltantes) - len(sin_etf),
        "fechas_utilizables_fuera_de_sesion": len(utilizables - esperadas),
        "muestra_faltantes": [dia.isoformat() for dia in faltantes[:5]],
    }


def panel_resumen(db: Session) -> dict[str, Any]:
    """Cobertura común de los 8 ETFs y DTB3, sin cargar precios ni correr la auditoría.

    «Listo» indica que hay sesiones compatibles, no certifica longitud suficiente
    para todas las candidatas ni que exista un veredicto.
    """
    simbolos = (*ETFS_8, TBILL_SYMBOL)
    filas = db.execute(
        select(BenchmarkPrice.symbol, func.count(), func.min(BenchmarkPrice.date),
               func.max(BenchmarkPrice.date))
        .where(BenchmarkPrice.symbol.in_(simbolos), _fila_util())
        .group_by(BenchmarkPrice.symbol)
    ).all()
    series = {s: {"sesiones": 0, "desde": None, "hasta": None} for s in simbolos}
    for sym, n, desde, hasta in filas:
        series[sym] = {"sesiones": int(n),
                       "desde": desde.isoformat() if desde else None,
                       "hasta": hasta.isoformat() if hasta else None}
    faltan = [s for s in simbolos if series[s]["sesiones"] == 0]
    fechas_etf: set[date] = set()
    utilizables: set[date] = set()
    desde_comun = hasta_comun = None
    if not faltan:
        sub = (
            select(BenchmarkPrice.date)
            .where(BenchmarkPrice.symbol.in_(ETFS_8), BenchmarkPrice.adj_close.isnot(None))
            .group_by(BenchmarkPrice.date)
            .having(func.count(func.distinct(BenchmarkPrice.symbol)) == len(ETFS_8))
            .subquery()
        )
        # Una sola fecha DTB3 por sesión común: la última observada hasta ese día.
        # La clave (symbol, date) permite resolverla sin cargar los precios del panel.
        dialecto = db.get_bind().dialect.name
        condiciones_tbill = [BenchmarkPrice.symbol == TBILL_SYMBOL,
                             BenchmarkPrice.close.isnot(None), BenchmarkPrice.date <= sub.c.date]
        # Acota por ambos lados la misma clave (symbol, date). No apliques una
        # función a la fecha indexada de DTB3: el límite se computa desde la sesión.
        if dialecto == "postgresql":
            condiciones_tbill.append(BenchmarkPrice.date >= sub.c.date - MAX_HUECO_TBILL_DIAS)
        elif dialecto == "sqlite":
            condiciones_tbill.append(BenchmarkPrice.date >= func.date(
                sub.c.date, f"-{MAX_HUECO_TBILL_DIAS} days"))
        ultimo_tbill = (
            select(BenchmarkPrice.date)
            .where(*condiciones_tbill)
            .order_by(BenchmarkPrice.date.desc())
            .limit(1)
            .correlate(sub)
            .scalar_subquery()
        )
        for dia, obs in db.execute(select(sub.c.date, ultimo_tbill).order_by(sub.c.date)):
            fechas_etf.add(dia)
            if not _dtb3_cubre_fecha(dia, obs):
                continue
            if desde_comun is None:
                desde_comun = dia
            hasta_comun = dia
            utilizables.add(dia)
    comunes = len(utilizables)
    listo = not faltan and comunes > 0
    # Series rezagadas: ETF cuya ultima sesion queda mas de una semana
    # natural por detras de la serie mas fresca del panel (SPY y DTB3 se
    # actualizan a diario sin clave; los 7 ETF dependen de Tiingo BYOK).
    # Nombrarlas es lo que convierte un «datos hasta el 7 dic» mudo en un
    # motivo accionable; sin esto la pagina parecia simplemente vieja.
    hastas = {s: date.fromisoformat(v["hasta"]) for s, v in series.items() if v["hasta"]}
    referencia = max(hastas.values()) if hastas else None
    rezagadas = [s for s in ETFS_8
                 if referencia is not None
                 and (s not in hastas or (referencia - hastas[s]).days > MAX_HUECO_TBILL_DIAS)]
    return {"estado": "listo" if listo else "datos_pendientes",
            "faltan": faltan if faltan else ([] if comunes else ["fechas_comunes"]),
            "sesiones_comunes": comunes,
            "desde": desde_comun.isoformat() if desde_comun else None,
            "hasta": hasta_comun.isoformat() if hasta_comun else None,
            "rezagadas": rezagadas,
            "series": series,
            "cobertura_calendario": _cobertura_calendario(fechas_etf, utilizables, desde_comun, hasta_comun)}


def _resultado_veredicto(fila: dict[str, Any], lote: dict[str, Any],
                         prereg: dict[str, Any] | None = None) -> dict[str, Any]:
    dsr = fila.get("dsr")
    base: dict[str, Any] = dict(dsr) if isinstance(dsr, dict) else {
        "estado": fila.get("estado") or "no_declarado", "veredicto": "no_calculable", "avisos": []}
    base["avisos"] = list(dict.fromkeys([*base.get("avisos", []), *fila.get("avisos", []), *lote.get("avisos", [])]))
    checks = comprobaciones(fila, lote, prereg)
    # Veredicto compuesto: el DSR solo no puede dar verde con comprobaciones
    # en Falla (se veia «Sin senal de sobreajuste» con 2 fallos). El verde
    # exige DSR sobre el umbral Y ninguna comprobacion fallida; con fallos
    # baja a dudoso y el motivo viaja en avisos. El benchmark es referencia.
    if fila.get("es_benchmark"):
        base["veredicto"] = "referencia"
        base["dsr"] = None
    elif base.get("veredicto") == "sin_senal_de_overfitting_detectada" and checks["n_falla"] > 0:
        base["veredicto"] = "dudoso"
        base["avisos"].append(
            f"Veredicto degradado a dudoso: {checks['n_falla']} comprobacion(es) en Falla "
            f"({', '.join(checks['fallos'])}); el DSR solo no da el verde.")
    base["lote"] = {
        "metodo": lote.get("metodo"), "contador_total": lote.get("contador_total"),
        "es_benchmark": bool(fila.get("es_benchmark")), "n_pruebas": fila.get("n_pruebas"),
        "n_sesiones": lote.get("n_sesiones"), "fin_exploracion": lote.get("fin_exploracion"),
        "estado_candidata": fila.get("estado"), "metricas": fila.get("metricas"),
        "delta_sharpe_vs_benchmark": fila.get("delta_sharpe_vs_benchmark"),
        "bate_benchmark": fila.get("bate_benchmark"), "rotacion_anual": fila.get("rotacion_anual"),
        "estabilidad_tramos": fila.get("estabilidad_tramos"),
        "coste_lado_bp": None if fila.get("coste_lado") is None else fila["coste_lado"] * 10000,
        "coste_equilibrio_bp_lado": fila.get("coste_equilibrio_bp_lado"),
        "pbo": lote.get("pbo"),
        "prereg": prereg,
        "auditoria": fila.get("auditoria"),
        "comprobaciones": checks,
    }
    return base


def _veredicto_vigente(db: Session, tenant_id: int | None) -> dict[str, Any] | None:
    """Veredictos ya calculados hasta la ultima sesion de los ETF, o None.

    Atajo para la corrida programada (diaria y de arranque): si las tres
    candidatas ya tienen veredicto con corte en la sesion mas reciente
    que comparten los ETF en BD, no hay sesion nueva que juzgar y no se
    carga el panel entero ni se recalcula el lote. Con series rezagadas
    (sin clave Tiingo) el corte comun se queda donde estaba: el
    veredicto existente sigue siendo el honesto sobre esos datos y la
    pagina declara la frescura; en cuanto entre una sesion nueva, el
    corte avanza y el atajo deja de aplicar. Si el panel comun quedara
    por detras del minimo de los ETF (huecos al final), el atajo no
    aplica y manda la huella de ``ejecutar_lote``.
    """
    filas = db.execute(
        select(BenchmarkPrice.symbol, func.max(BenchmarkPrice.date))
        .where(BenchmarkPrice.symbol.in_((*ETFS_8, TBILL_SYMBOL)), _fila_util())
        .group_by(BenchmarkPrice.symbol)
    ).all()
    hastas = {sym: hasta for sym, hasta in filas if hasta is not None}
    if len(hastas) != len(ETFS_8) + 1:
        return None
    corte = min(hastas[s] for s in ETFS_8)
    nombres = [c.nombre for c in
               (hmp04_erc_filtro12m(), hmp09_erc_filtro12m_vol10(), benchmark_spy_vol10())]
    rows = db.scalars(
        select(StrategyLabVerdict).where(
            StrategyLabVerdict.tenant_id == tenant_id,
            StrategyLabVerdict.strategy_key.in_(nombres),
            StrategyLabVerdict.as_of >= datetime.combine(corte, datetime.min.time()),
        ).order_by(StrategyLabVerdict.created_at.desc(), StrategyLabVerdict.id.desc())
    ).all()
    ultimas: dict[str, StrategyLabVerdict] = {}
    for r in rows:
        # Un veredicto de una VERSION anterior del motor no es vigente
        # aunque el corte de datos sea el mismo: se recalcula una vez.
        if not r.run_key.startswith(f"{VERSION}|"):
            continue
        ultimas.setdefault(r.strategy_key, r)
    if len(ultimas) != len(nombres):
        return None
    return {"estado": "ya_calculado",
            "veredictos": [{"estrategia": n, "veredicto": ultimas[n].veredicto,
                            "estado": ultimas[n].estado, "dsr": ultimas[n].dsr,
                            "creada": False} for n in nombres],
            "avisos": list(AVISOS)}


def ejecutar_lote(db: Session, tenant_id: int | None, *, seed: int = 0, holdout: int = HOLDOUT_SESSIONS,
                  as_of: datetime | None = None, forzar: bool = False) -> dict[str, Any]:
    """Corre el lote y guarda un veredicto por candidata. Sin datos suficientes no escribe.

    La corrida programada (configuracion por defecto, sin ``forzar``)
    usa el atajo de veredicto vigente: sin sesion nueva en BD no
    recalcula. El disparo manual pasa ``forzar=True`` para que una
    correccion de cierres ya guardados tambien se re-juzgue por huella.
    """
    if not forzar and seed == 0 and holdout == HOLDOUT_SESSIONS and as_of is None:
        vigente = _veredicto_vigente(db, tenant_id)
        if vigente is not None:
            return vigente
    panel = cargar_panel(db)
    if panel["estado"] != "ok":
        return {"estado": panel["estado"], "faltan": panel["faltan"], "veredictos": [],
                "avisos": panel["avisos"]}
    n_sesiones = len(panel["fechas"])
    if holdout >= n_sesiones:
        # El panel puede contener todas las series pero no dejar ni una fecha
        # de exploración tras reservar el holdout. No se crea ningún veredicto.
        return {"estado": "historia_insuficiente", "n_sesiones": n_sesiones,
                "holdout_sesiones": holdout, "veredictos": [], "avisos": panel["avisos"]}
    candidatas = [hmp04_erc_filtro12m(), hmp09_erc_filtro12m_vol10(), benchmark_spy_vol10()]
    base_key = f"{VERSION}|{panel['huella'][:24]}|seed={seed}|h={holdout}"
    # Disparo desde la pagina: si este panel exacto ya tiene veredicto de
    # las tres candidatas, no se recalcula el lote entero para devolver lo
    # mismo. La huella manda: con datos nuevos la clave cambia y si corre.
    existentes = db.scalars(
        select(StrategyLabVerdict).where(
            StrategyLabVerdict.tenant_id == tenant_id,
            StrategyLabVerdict.run_key.in_([f"{base_key}|{c.nombre}" for c in candidatas]),
        )
    ).all()
    if len({r.strategy_key for r in existentes}) == len(candidatas):
        return {"estado": "ya_calculado", "run_key": base_key,
                "n_sesiones": len(panel["fechas"]),
                "veredictos": [{"estrategia": r.strategy_key, "veredicto": r.veredicto,
                                "estado": r.estado, "dsr": r.dsr, "creada": False}
                               for r in existentes],
                "avisos": list(panel["avisos"])}
    lote = run_lote(candidatas, panel["fechas"], panel["precios"], panel["tipos"], holdout=holdout, seed=seed)
    costes = {c.nombre: c.coste_lado for c in candidatas}
    run_at = datetime.now(UTC)
    veredictos = []
    for fila in lote["candidatas"]:
        fila = {**fila, "coste_lado": costes.get(fila["nombre"])}
        prereg = estado_prereg(db, tenant_id, fila["nombre"], panel, run_at)
        row, creada = persist_lab_verdict(
            db, tenant_id, run_key=f"{base_key}|{fila['nombre']}", strategy_key=fila["nombre"],
            result=_resultado_veredicto(fila, lote, prereg), as_of=as_of or datetime.combine(
                panel["fechas"][-1], datetime.min.time()))
        veredictos.append({"estrategia": fila["nombre"], "veredicto": row.veredicto, "estado": row.estado,
                           "dsr": row.dsr, "creada": creada})
    return {"estado": lote["estado"], "run_key": base_key, "n_sesiones": lote["n_sesiones"],
            "contador_total": lote["contador_total"], "veredictos": veredictos,
            "avisos": [*panel["avisos"], *lote["avisos"]]}
