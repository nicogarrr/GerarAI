"""INE (API Tempus, sin clave): series macro de España con procedencia.

Hueco que tapa (informe APIs gratuitas 2026-12-12, equipo macro): la macro
de España dependía de agregados Eurostat/OCDE; el INE es la fuente primaria
de IPC, PIB (Contabilidad Nacional) y EPA/paro, y permite contrastar el
HICP de Eurostat/BCE sin mezclar IPC con HICP.

Licencia [leída 2026-12-12, aviso legal del INE]: la información estadística
cuya fuente original es el propio INE es CC BY 4.0 salvo indicación
contraria. Toda serie servida lleva atribución «Fuente: INE».

Fail-closed, tras flag apagado por defecto:
- Sin ``GERARAI_INE_MACRO_ENABLED=1`` el cliente NO toca la red y levanta
  ``IneDisabled``. Nada en producción cambia hasta activarlo a propósito.
- Código de serie validado (sin inyección en la URL), respuesta con COD
  distinto al pedido, datos vacíos, periodos duplicados o valores no
  finitos = error, nunca una cifra inventada ni rellenada con la anterior.
- Un valor nulo publicado se conserva como ``None`` (hueco visible).
"""

from __future__ import annotations

import json
import math
import os
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

REGISTRY_KEY = "ine"
FLAG_ENV = "GERARAI_INE_MACRO_ENABLED"
BASE_URL = "https://servicios.ine.es/wstempus/js/ES/DATOS_SERIE"
ATTRIBUTION = "Fuente: INE"
LICENSE = "CC BY 4.0"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}
_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TRUE = {"1", "true", "yes", "on"}


class IneError(Exception):
    """Respuesta del INE inutilizable (formato, código, duplicados)."""


class IneDisabled(IneError):
    """Flag apagado: el conector no debe tocar la red."""


def ine_enabled(env: dict[str, str] | None = None) -> bool:
    """Flag apagado por defecto; solo valores explícitos lo encienden."""
    source = os.environ if env is None else env
    return str(source.get(FLAG_ENV, "")).strip().lower() in _TRUE


@dataclass(frozen=True)
class InePoint:
    period: str  # fecha ISO del periodo, tal como la fecha el INE
    value: float | None


@dataclass(frozen=True)
class IneSeries:
    code: str
    name: str
    points: tuple[InePoint, ...]  # orden cronológico
    attribution: str = ATTRIBUTION
    license: str = LICENSE
    source: str = "INE"


def _period(raw: Any, code: str) -> str:
    if isinstance(raw, bool):
        raise IneError(f"{code}: Fecha no válida")
    if isinstance(raw, (int, float)):
        # Tempus publica Fecha como milisegundos epoch (UTC).
        if not math.isfinite(raw):
            raise IneError(f"{code}: Fecha no válida")
        return datetime.fromtimestamp(raw / 1000, tz=UTC).date().isoformat()
    if isinstance(raw, str) and raw.strip():
        return raw.strip()[:10]
    raise IneError(f"{code}: Fecha no válida")


def parse_datos_serie(payload: Any, *, code: str) -> IneSeries:
    """Parsea la respuesta DATOS_SERIE de UNA serie, sin rellenar huecos."""
    if not _CODE_RE.match(code):
        raise IneError("código de serie INE no válido")
    if isinstance(payload, list):
        if len(payload) != 1:
            raise IneError(f"{code}: se esperaba una serie, llegaron {len(payload)}")
        payload = payload[0]
    if not isinstance(payload, dict):
        raise IneError(f"{code}: formato Tempus inesperado")
    if str(payload.get("COD", "")) != code:
        raise IneError(f"{code}: la respuesta trae otro COD")
    data = payload.get("Data")
    if not isinstance(data, list) or not data:
        raise IneError(f"{code}: sin datos")
    points: list[InePoint] = []
    seen: set[str] = set()
    for row in data:
        if not isinstance(row, dict) or "Fecha" not in row or "Valor" not in row:
            raise IneError(f"{code}: fila sin Fecha/Valor")
        period = _period(row["Fecha"], code)
        if period in seen:
            raise IneError(f"{code}: periodo duplicado {period}")
        seen.add(period)
        raw = row["Valor"]
        if raw is None:
            value = None
        elif isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
            raise IneError(f"{code}: Valor no numérico en {period}")
        else:
            value = float(raw)
        points.append(InePoint(period=period, value=value))
    points.sort(key=lambda p: p.period)
    return IneSeries(code=code, name=str(payload.get("Nombre", code)), points=tuple(points))


class IneClient:
    """Cliente síncrono mínimo; ``opener`` inyectable para tests sin red."""

    def __init__(self, opener: Callable[[str], bytes] | None = None, *, timeout: float = 30.0) -> None:
        self._opener = opener
        self._timeout = timeout

    def series(self, code: str, *, nult: int = 24) -> IneSeries:
        if not ine_enabled():
            raise IneDisabled(f"INE apagado: activa {FLAG_ENV}=1 para usarlo")
        if not _CODE_RE.match(code):
            raise IneError("código de serie INE no válido")
        nult = max(1, min(int(nult), 500))
        url = f"{BASE_URL}/{code}?nult={nult}"
        try:
            if self._opener is not None:
                raw = self._opener(url)
            else:
                request = urllib.request.Request(url, headers=_HEADERS)
                with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 - host fijo INE
                    raw = response.read()
            payload = json.loads(raw.decode("utf-8"))
        except IneError:
            raise
        except Exception as exc:  # red o JSON: fail-closed, sin cifra
            raise IneError(f"{code}: INE no disponible ({type(exc).__name__})") from exc
        return parse_datos_serie(payload, code=code)
