"""Singleflight del recalculo de valoracion por empresa.

La pestana Valoracion pide el mismo motor dos veces a la vez:
``GET /api/valuation/{ticker}`` (workspace de entrada) y
``GET /api/valuation/{ticker}/what-to-believe`` (seccion diferida que
arranca con la carcasa). Cada uno ejecutaba ``value_company`` entero
--el coste real de la pestana, con un unico proceso uvicorn y el GIL
serializando el CPU-- y la seccion tardaba el doble de lo que tarda
una sola pasada (carga de Valoracion >20 s, retest 2026-12-17).

Esto NO es una cache: no hay TTL ni copia servida a una peticion
posterior. Solo las peticiones que coinciden EN VUELO comparten el
resultado del lider; la siguiente carga recalcula como siempre, asi
que un supuesto editado se ve en la recarga siguiente. La clave lleva
bind + tenant + empresa + idioma + dia (la salida lleva textos y la
cotizacion del dia); cada llamador recibe una copia profunda, porque
los consumidores pueden anotar el dict y no deben pisarse.
"""

from __future__ import annotations

import threading
from copy import deepcopy
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.i18n import current_language
from app.models import Company
from app.services.valuation_service import ValuationService


class _Flight:
    __slots__ = ("done", "error", "result")

    def __init__(self) -> None:
        self.done = threading.Event()
        self.result: dict[str, Any] | None = None
        self.error: BaseException | None = None


_flights: dict[tuple, _Flight] = {}
_flights_guard = threading.Lock()


def _flight_key(db: Session, company: Company) -> tuple:
    return (
        db.get_bind(),
        db.info.get("tenant_id"),
        int(company.id),
        current_language(),
        date.today().isoformat(),
    )


def value_company_singleflight(db: Session, company: Company) -> dict[str, Any]:
    """``ValuationService().value_company`` colapsando duplicados en vuelo."""
    key = _flight_key(db, company)
    while True:
        with _flights_guard:
            flight = _flights.get(key)
            leader = flight is None
            if leader:
                flight = _Flight()
                _flights[key] = flight
        if leader:
            try:
                flight.result = ValuationService().value_company(db, company)
            except BaseException as exc:  # noqa: BLE001 - se propaga tal cual
                flight.error = exc
            finally:
                with _flights_guard:
                    if _flights.get(key) is flight:
                        del _flights[key]
                flight.done.set()
            if flight.error is not None:
                raise flight.error
            assert flight.result is not None
            return deepcopy(flight.result)
        # Esperar sin retener una conexion del pool: en un GET no hay
        # nada que perder y el lider necesita la suya para calcular.
        db.rollback()
        flight.done.wait()
        if flight.error is None and flight.result is not None:
            return deepcopy(flight.result)
        # El lider fallo: este llamador reintenta como lider con su
        # propia sesion en vez de heredar un error ajeno.
