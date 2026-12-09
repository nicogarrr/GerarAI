"""Registro de comprobaciones y fallos del Laboratorio (PR-C). Puro (sin BD ni red).

Cada comprobacion devuelve ``estado`` en {pasa, falla, nd}, el ``valor`` medido, el ``umbral`` usado y el
``motivo`` en una frase. Reglas:
* Un fallo NUNCA se oculta ni se resume fuera: viaja en la lista y en el recuento.
* ``nd`` = no calculable con los datos (muestra corta, dato ausente): no cuenta como pasa ni como falla.
* Los umbrales son constantes declaradas SIN calibrar con datos; el DSR reutiliza los del motor.
* ``n_variantes`` es el contador de pruebas del lote; ``n_comprobaciones`` son estas comprobaciones: no son lo mismo.
"""

from __future__ import annotations

from typing import Any

from app.services.strategy_lab_overfitting import DSR_OK

PBO_MAX = 0.5
RETRASO_MIN_RATIO = 0.5
PASA, FALLA, ND = "pasa", "falla", "nd"


def _c(
    id_: str, nombre: str, estado: str, motivo: str, valor: Any = None, umbral: Any = None
) -> dict[str, Any]:
    return {"id": id_, "nombre": nombre, "estado": estado, "valor": valor, "umbral": umbral, "motivo": motivo}


def _causalidad(fila: dict) -> dict:
    est = fila.get("estado")
    if est == "no_causal":
        return _c(
            "causalidad",
            "Causalidad (sin mirar el futuro)",
            FALLA,
            "Cambia sus retornos al ver datos futuros.",
        )
    if fila.get("metricas") is None:
        return _c("causalidad", "Causalidad (sin mirar el futuro)", ND, f"No se pudo evaluar: estado {est}.")
    return _c(
        "causalidad", "Causalidad (sin mirar el futuro)", PASA, "Mismos retornos con el panel truncado."
    )


def _dsr(fila: dict) -> dict:
    d = fila.get("dsr")
    v = d.get("dsr") if isinstance(d, dict) else None
    if v is None:
        return _c("dsr", "Sharpe deflactado (DSR)", ND, "DSR no calculable con esta muestra.", umbral=DSR_OK)
    ok = v >= DSR_OK
    return _c(
        "dsr",
        "Sharpe deflactado (DSR)",
        PASA if ok else FALLA,
        "DSR sobre el umbral."
        if ok
        else "DSR bajo el umbral: el Sharpe se explica por azar y variantes probadas.",
        valor=v,
        umbral=DSR_OK,
    )


def _pbo(lote: dict) -> dict:
    p = lote.get("pbo")
    v = p.get("pbo") if isinstance(p, dict) else None
    if v is None:
        return _c(
            "pbo",
            "Probabilidad de sobreajuste (PBO)",
            ND,
            "PBO no calculable (menos de 2 candidatas viables).",
            umbral=PBO_MAX,
        )
    ok = v <= PBO_MAX
    return _c(
        "pbo",
        "Probabilidad de sobreajuste (PBO)",
        PASA if ok else FALLA,
        "PBO bajo el umbral." if ok else "La mejor en muestra suele caer bajo la mediana fuera de muestra.",
        valor=v,
        umbral=PBO_MAX,
    )


def _bate(id_: str, nombre: str, valor: bool | None, quien: str) -> dict:
    if valor is None:
        return _c(id_, nombre, ND, f"Sharpe no calculable frente a {quien}.")
    return _c(
        id_,
        nombre,
        PASA if valor else FALLA,
        f"Sharpe superior al de {quien}." if valor else f"No bate a {quien} en Sharpe.",
        valor=valor,
    )


def _retraso(aud: dict | None) -> dict:
    r = (aud or {}).get("retraso") or {}
    if r.get("estado") != "ok" or r.get("sharpe_base") is None or r.get("sharpe_retraso") is None:
        return _c(
            "retraso",
            "Un dia extra de retraso",
            ND,
            r.get("nota") or "Sin variante con retraso calculable.",
            umbral=RETRASO_MIN_RATIO,
        )
    sb, sr = r["sharpe_base"], r["sharpe_retraso"]
    if sb <= 0:
        return _c(
            "retraso",
            "Un dia extra de retraso",
            ND,
            "Sharpe base no positivo: la razon no tiene sentido.",
            valor=sr,
            umbral=RETRASO_MIN_RATIO,
        )
    ratio = sr / sb
    ok = ratio >= RETRASO_MIN_RATIO
    return _c(
        "retraso",
        "Un dia extra de retraso",
        PASA if ok else FALLA,
        "Conserva la mayor parte del Sharpe."
        if ok
        else "Pierde mas de la mitad del Sharpe con un dia de retraso.",
        valor=ratio,
        umbral=RETRASO_MIN_RATIO,
    )


def _coste(fila: dict) -> dict:
    c0 = None if fila.get("coste_lado") is None else fila["coste_lado"] * 10000
    cstar = fila.get("coste_equilibrio_bp_lado")
    if cstar is None or c0 is None:
        return _c(
            "coste", "Margen sobre el coste declarado", ND, "Coste de equilibrio no calculable.", umbral=c0
        )
    ok = cstar > c0
    return _c(
        "coste",
        "Margen sobre el coste declarado",
        PASA if ok else FALLA,
        "Sigue batiendo al benchmark con el coste declarado."
        if ok
        else "Con el coste declarado ya no bate al benchmark.",
        valor=cstar,
        umbral=c0,
    )


def _regimenes(aud: dict | None) -> dict:
    reg = (aud or {}).get("regimenes")
    if not reg:
        return _c("regimenes", "Sin regimen perdedor", ND, "Regimenes no calculables (sin SPY).")
    malos, medidos = [], 0
    for grupo in ("tendencia", "volatilidad"):
        for nombre, m in reg[grupo].items():
            if m.get("estado") == "ok" and m.get("sharpe") is not None:
                medidos += 1
                if m["sharpe"] < 0:
                    malos.append(nombre)
    if medidos == 0:
        return _c("regimenes", "Sin regimen perdedor", ND, "Ningun regimen con muestra suficiente.")
    if malos:
        return _c(
            "regimenes",
            "Sin regimen perdedor",
            FALLA,
            "Sharpe negativo en: " + ", ".join(malos) + ".",
            valor=malos,
            umbral=0,
        )
    return _c(
        "regimenes",
        "Sin regimen perdedor",
        PASA,
        "Sharpe no negativo en los regimenes con muestra.",
        valor=[],
        umbral=0,
    )


def _prereg(prereg: dict | None) -> dict:
    if not prereg:
        return _c("prereg", "Pre-registrada antes del run", ND, "Sin dato de pre-registro.")
    if prereg.get("estado") == "preregistrada":
        return _c(
            "prereg",
            "Pre-registrada antes del run",
            PASA,
            "Hipotesis, reglas y datos congelados antes del run.",
            valor=prereg.get("sha"),
        )
    return _c(
        "prereg", "Pre-registrada antes del run", FALLA, "Sin pre-registro previo: resultado exploratorio."
    )


def comprobaciones(fila: dict, lote: dict, prereg: dict | None) -> dict[str, Any]:
    """Lista de comprobaciones de una candidata y el recuento. Los fallos no se filtran."""
    aud = fila.get("auditoria") or {}
    vs = aud.get("vs_mercado") or {}
    items = [
        _causalidad(fila),
        _prereg(prereg),
        _dsr(fila),
        _pbo(lote),
        _bate(
            "bench",
            "Bate al benchmark a mismo riesgo",
            fila.get("bate_benchmark"),
            "el benchmark a mismo riesgo",
        ),
        _bate("mercado", "Bate al mercado (SPY)", vs.get("bate_mercado"), "SPY comprado y mantenido"),
        _retraso(aud),
        _coste(fila),
        _regimenes(aud),
    ]
    return {
        "n_comprobaciones": len(items),
        "n_pasa": sum(i["estado"] == PASA for i in items),
        "n_falla": sum(i["estado"] == FALLA for i in items),
        "n_nd": sum(i["estado"] == ND for i in items),
        "n_variantes": lote.get("contador_total"),
        "items": items,
        "fallos": [i["id"] for i in items if i["estado"] == FALLA],
        "aviso": "Umbrales sin calibrar con datos. Resultado historico: no es una prediccion ni un consejo.",
    }
