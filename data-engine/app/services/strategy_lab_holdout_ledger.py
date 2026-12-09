"""Libro del holdout: registra cada evaluacion final y impide repetirla. Puro: sin BD ni red.

Reglas (declaradas, sin calibrar con datos):
- Una candidata (por huella) solo se evalua una vez sobre el holdout; repetir lanza ``HoldoutYaUsado``.
- Cada candidata distinta evaluada gasta parte del holdout: desde la segunda, el libro marca
  ``contaminado`` y el resultado ya no cuenta como holdout limpio.
- El libro se serializa (``to_dict``/``from_dict``) para que la persistencia (PR 6) no cambie las reglas.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.strategy_lab_lote import Candidata, evaluar_holdout
from app.services.strategy_lab_validation import HOLDOUT_SESSIONS

Series = Sequence[float]
Panel = Mapping[str, Series]

AVISO_CONTAMINADO = (
    "El holdout ya se uso con otra candidata: este resultado no es un holdout limpio y no valida la estrategia."
)


class HoldoutYaUsado(Exception):
    """La candidata ya consumio su evaluacion sobre el holdout."""


class HoldoutLedger:
    def __init__(self) -> None:
        self._entradas: list[dict[str, Any]] = []

    def evaluaciones(self) -> int:
        return len(self._entradas)

    def usado(self, huella: str) -> bool:
        return any(e["huella"] == huella for e in self._entradas)

    def evaluar(self, c: Candidata, huella: str, fechas: Series, precios: Panel,
                tipos: Panel | None = None, *, holdout: int = HOLDOUT_SESSIONS) -> dict:
        if not huella or not isinstance(huella, str):
            raise ValueError("huella obligatoria: identifica candidata, parametros y panel")
        if self.usado(huella):
            raise HoldoutYaUsado(f"la huella {huella} ya consumio su evaluacion sobre el holdout")
        # Se registra antes de evaluar: un fallo no devuelve la evaluacion (evita reintentos a la carta).
        entrada: dict[str, Any] = {"huella": huella, "nombre": c.nombre, "orden": len(self._entradas) + 1,
                                   "estado": None}
        self._entradas.append(entrada)
        res = evaluar_holdout(c, fechas, precios, tipos, holdout=holdout)
        entrada["estado"] = res.get("estado")
        res = dict(res)
        res["avisos"] = list(res.get("avisos", []))
        res["orden_holdout"] = entrada["orden"]
        res["contaminado"] = entrada["orden"] > 1
        if res["contaminado"]:
            res["avisos"].append(AVISO_CONTAMINADO)
        return res

    def to_dict(self) -> dict[str, Any]:
        return {"version": 1, "entradas": [dict(e) for e in self._entradas]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HoldoutLedger:
        if data.get("version") != 1:
            raise ValueError("version de libro no soportada")
        led = cls()
        huellas: set[str] = set()
        for i, e in enumerate(data.get("entradas", []), start=1):
            if e["huella"] in huellas or e.get("orden") != i:
                raise ValueError("libro inconsistente: huella repetida u orden roto")
            huellas.add(e["huella"])
            led._entradas.append(dict(e))
        return led
