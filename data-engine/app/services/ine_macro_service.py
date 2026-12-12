"""Macro de España del INE para el Cerebro (tras flag apagado).

Cumple el contrato del registro macro (``macro_source_registry``) sobre el
cliente Tempus ya en main (``connectors.ine``, #8244): cada indicador lleva
fuente, periodo, estado y aviso literal; con el flag apagado no se toca la
red ni se muestra ninguna cifra y se dice por qué. Ámbito solo «cerebro»:
el pack de evidencia de tesis no cambia.

Series (códigos Tempus verificados 2026-12-12 contra INEbase; ojo, el IPC
cambió de base y la serie antigua IPC251856 quedó congelada en dic-2025):
- IPC290750: IPC nacional, índice general, variación anual (base 2025).
- EPA452434: tasa de paro, ambos sexos, total nacional (EPA).
- CNTR6654: PIB a precios de mercado, variación anual en volumen,
  ajustado de estacionalidad y calendario (Contabilidad Nacional Trimestral).

Un último punto nulo publicado es ``sin_datos`` (hueco visible, nunca se
rellena con el periodo anterior) y un periodo demasiado viejo para su
frecuencia es ``desfasado`` con aviso: la cifra se muestra fechada, no se
finge fresca. Atribución CC BY 4.0: «Fuente: INE» viaja en cada indicador.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.connectors.ine import (
    ATTRIBUTION,
    BASE_URL,
    LICENSE,
    IneClient,
    IneDisabled,
    IneError,
    ine_enabled,
)

FUENTE = "INE"


@dataclass(frozen=True)
class IneIndicatorSpec:
    id: str
    code: str
    nombre: str
    unidad: str
    tipo: str  # mensual | trimestral
    # Más viejo que esto para su frecuencia = desfasado (p. ej. serie
    # congelada por cambio de base): se declara, no se presenta como actual.
    max_age_days: int


SERIES: tuple[IneIndicatorSpec, ...] = (
    IneIndicatorSpec(
        id="ine_ipc_anual",
        code="IPC290750",
        nombre="IPC de España, variación anual",
        unidad="%",
        tipo="mensual",
        max_age_days=75,
    ),
    IneIndicatorSpec(
        id="ine_paro_epa",
        code="EPA452434",
        nombre="Tasa de paro de España (EPA)",
        unidad="%",
        tipo="trimestral",
        max_age_days=200,
    ),
    IneIndicatorSpec(
        id="ine_pib_anual",
        code="CNTR6654",
        nombre="PIB de España, variación anual en volumen",
        unidad="%",
        tipo="trimestral",
        max_age_days=200,
    ),
)


def _base(spec: IneIndicatorSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "nombre": spec.nombre,
        "unidad": spec.unidad,
        "fuente": FUENTE,
        "fuente_url": f"{BASE_URL}/{spec.code}",
        "tipo": spec.tipo,
        "valor": None,
        "periodo": None,
        # Procedencia completa: serie Tempus, atribución y licencia.
        "serie": spec.code,
        "atribucion": ATTRIBUTION,
        "licencia": LICENSE,
    }


def _unavailable(spec: IneIndicatorSpec, aviso: str) -> dict[str, Any]:
    return {**_base(spec), "estado": "no_disponible", "aviso": aviso}


def _period_label(spec: IneIndicatorSpec, period: str) -> str:
    """«2026-10-01» mensual -> «2026-10»; trimestral -> «2026 T4»."""
    try:
        parsed = date.fromisoformat(period)
    except ValueError:
        return period
    if spec.tipo == "trimestral":
        return f"{parsed.year} T{(parsed.month - 1) // 3 + 1}"
    return f"{parsed.year}-{parsed.month:02d}"


def _indicator(spec: IneIndicatorSpec, client: IneClient, *, today: date) -> dict[str, Any]:
    try:
        series = client.series(spec.code, nult=6)
    except IneDisabled as exc:
        return _unavailable(spec, str(exc))
    except IneError:
        return _unavailable(
            spec,
            "El INE no responde ahora mismo para esta serie. No se muestra ninguna cifra.",
        )
    point = series.points[-1]
    if point.value is None:
        return {
            **_base(spec),
            "estado": "sin_datos",
            "periodo": point.period,
            "periodo_texto": _period_label(spec, point.period),
            "aviso": "El INE publica este periodo sin valor. No se muestra ninguna cifra "
            "ni se rellena con el periodo anterior.",
        }
    aviso = None
    estado = "ok"
    try:
        age_days = (today - date.fromisoformat(point.period)).days
    except ValueError:
        age_days = None
    if age_days is not None and age_days > spec.max_age_days:
        estado = "desfasado"
        aviso = (
            f"Último periodo publicado por el INE: {_period_label(spec, point.period)}; "
            "es más antiguo de lo esperado para esta frecuencia (posible cambio de base "
            "o serie interrumpida), no lo tomes por el dato actual."
        )
    return {
        **_base(spec),
        "valor": point.value,
        "periodo": point.period,
        "periodo_texto": _period_label(spec, point.period),
        "estado": estado,
        "aviso": aviso,
        "nombre_serie": series.name,
    }


async def get_ine_indicators(client: IneClient | None = None) -> dict[str, Any]:
    if not ine_enabled():
        aviso = (
            "INE apagado por flag (GERARAI_INE_MACRO_ENABLED): "
            "no se consulta la red ni se muestra ninguna cifra."
        )
        return {"status": "unavailable", "indicators": [_unavailable(spec, aviso) for spec in SERIES]}
    client = client or IneClient()
    today = local_today()
    # El cliente es síncrono (urllib); fuera del event loop. Una serie caída
    # degrada solo su indicador (partial), no tumba las demás.
    indicators = [
        await asyncio.to_thread(_indicator, spec, client, today=today) for spec in SERIES
    ]
    shown = sum(1 for i in indicators if i["estado"] in ("ok", "desfasado"))
    status = "ok" if shown == len(indicators) else ("unavailable" if shown == 0 else "partial")
    return {"status": status, "indicators": indicators}
