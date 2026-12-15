"""Banco de España (servicio web de Estadísticas, sin clave): series macro ES.

Hueco que tapa (informe APIs gratuitas 2026-12-12, equipo macro): el BdE solo
entraba por RSS de noticias; la macro de España (deuda PDE, déficit, bono
español a 10 años, FX oficial) no tenía API de series cableada. El BCE ya
existía (tipos, euríbor, bono AAA, SDMX curva/FX); esto añade la pata España.

API pública sin clave (verificada 2026-12-12 contra la documentación oficial
y respuestas reales): ``favoritas`` (último dato) y ``listaSeries`` (serie con
rango) en app.bde.es/bierest. Sin límite numérico publicado: se respeta con
paciencia propia (≥1 s entre peticiones, una petición por lote, caché).

Licencia por conjunto, no en bloque: el Catálogo de Datos del BdE anuncia
licencias abiertas CC BY 4.0, pero parte del contenido es de terceros. Cada
serie del catálogo declara origen y licencia:
- Series propias del BdE (deuda PDE, bono ES): CC BY 4.0 citando «Fuente:
  Banco de España» según el conjunto; verificar la ficha del conjunto antes
  de activar en producción comercial.
- FX EUR/USD: espejo del BCE (el propio cuadro BdE lo titula «Cambios
  oficiales del euro del BCE»): NO es un testigo independiente del BCE,
  solo detecta fallos de ingesta del espejo. Se declara ``espejo_de="BCE"``.
- Déficit: fuente IGAE/INE según la metainformación de la propia serie.
- Euríbor: índice de un administrador tercero (EMMI); la redistribución
  comercial vía BdE NO está acreditada. Tras flag propio
  (``GERARAI_BDE_EURIBOR_ENABLED``), apagado aunque el resto se active.

Fail-closed, tras flag apagado por defecto (patrón INE #8244):
- Sin ``GERARAI_BDE_MACRO_ENABLED=1`` el cliente NO toca la red y levanta
  ``BdeDisabled``. Nada en producción cambia hasta activarlo a propósito.
- Código fuera del catálogo, respuesta con otra serie, fechas/valores de
  distinta longitud, periodos duplicados o valores no finitos = error,
  nunca una cifra inventada ni promediada con otra fuente.
- Un valor nulo publicado se conserva como ``None`` (hueco visible).
- Cada serie servida lleva procedencia: fuente, código, origen, licencia,
  periodo de cada punto y vintage (fecha de extracción UTC).

Contraste BCE vs BdE: ``contrast()`` compara el mismo concepto/periodo y, si
discrepa fuera de tolerancia, marca ``en_revision`` mostrando ambas cifras;
nunca promedia en silencio. Si la serie BdE es espejo del BCE, el contraste
se declara no independiente.

Pendiente declarado: crédito/depósitos España no entra porque no se verificó
un código de serie oficial en esta pasada; no se inventa un código. Añadirlo
al catálogo cuando se confirme en HERMES/CSV del cuadro correspondiente.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

REGISTRY_KEY = "bde"
FLAG_ENV = "GERARAI_BDE_MACRO_ENABLED"
EURIBOR_FLAG_ENV = "GERARAI_BDE_EURIBOR_ENABLED"
BASE_URL = "https://app.bde.es/bierest/resources/srdatosapp"
ATTRIBUTION = "Fuente: Banco de España"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "application/json"}
_TRUE = {"1", "true", "yes", "on"}
_RANGO_RE = re.compile(r"^(3M|12M|30M|36M|60M|MAX|\d{4})$")
# Paciencia propia: la API no publica límite numérico; 1 req/s como techo.
MIN_INTERVAL_SECONDS = 1.0
CACHE_TTL_SECONDS = 6 * 3600


# Techo defensivo de descompresion: una respuesta real de listaSeries MAX
# cabe con muchisima holgura; por encima se rechaza, no se procesa.
MAX_DECOMPRESSED_BYTES = 32 * 1024 * 1024


def _gunzip_bounded(raw: bytes) -> bytes:
    """gzip con techo y stream completo; todo fallo es BdeError (fail-closed)."""
    decomp = zlib.decompressobj(wbits=31)
    try:
        out = decomp.decompress(raw, MAX_DECOMPRESSED_BYTES + 1)
        if decomp.unconsumed_tail:
            # Techo alcanzado: NO seguir con flush(), que inflaria sin limite.
            raise BdeError("respuesta gzip excede el tamano maximo")
        out += decomp.flush()
    except zlib.error as exc:
        raise BdeError("respuesta gzip invalida o truncada") from exc
    if not decomp.eof or decomp.unused_data:
        raise BdeError("respuesta gzip truncada o con datos de mas")
    return out


class BdeError(Exception):
    """Respuesta del BdE inutilizable (formato, código, duplicados)."""


class BdeDisabled(BdeError):
    """Flag apagado: el conector no debe tocar la red."""


def _flag(env: dict[str, str] | None, name: str) -> bool:
    source = os.environ if env is None else env
    return str(source.get(name, "")).strip().lower() in _TRUE


def bde_enabled(env: dict[str, str] | None = None) -> bool:
    """Flag apagado por defecto; solo valores explícitos lo encienden."""
    return _flag(env, FLAG_ENV)


def euribor_enabled(env: dict[str, str] | None = None) -> bool:
    """Euríbor exige ADEMÁS su flag de licencia, también apagado."""
    return bde_enabled(env) and _flag(env, EURIBOR_FLAG_ENV)


@dataclass(frozen=True)
class BdeSeriesSpec:
    """Una serie del catálogo con su procedencia y licencia declaradas."""

    id: str
    code: str  # código oficial BdE (CSV de cuadro / ejemplo de la API)
    nombre: str
    unidad: str
    frecuencia: str  # D, M, Q, A según la API
    origen: str  # quién produce el dato (BdE, BCE, IGAE/INE, EMMI…)
    licencia: str
    concepto: str  # concepto canónico para contraste entre fuentes
    espejo_de: str | None = None  # si republica a otro, no es testigo libre
    euribor: bool = False  # segregado tras flag de licencia


# Códigos verificados 2026-12-12: deuda/déficit/euríbor en los ejemplos
# oficiales de la API y respuestas reales; FX y bono en la cabecera oficial
# de los CSV de cuadro (tc_1_1 «Cambios oficiales del euro del BCE»,
# ti_1_3.11 bonos/obligaciones del Estado a 10 años, mercado secundario).
CATALOG: tuple[BdeSeriesSpec, ...] = (
    BdeSeriesSpec(
        id="deuda_pde_pib",
        code="DTNPDE2010_P0000P_PS_APU",
        nombre="Deuda de las Administraciones Públicas según el PDE (% del PIB)",
        unidad="%",
        frecuencia="Q",
        origen="Banco de España",
        licencia="CC BY 4.0 por conjunto (Catálogo de Datos BdE), citando la fuente",
        concepto="deuda_publica_es_pib",
    ),
    BdeSeriesSpec(
        id="deficit_pib",
        code="DTNSEC2010_S0000P_APU_SUMAMOVIL",
        nombre="Déficit de las Administraciones Públicas (% del PIB, acumulado 4 trimestres)",
        unidad="%",
        frecuencia="Q",
        origen="IGAE / INE (según metainformación de la serie BdE)",
        licencia="CC BY 4.0 por conjunto (Catálogo de Datos BdE), citando la fuente",
        concepto="deficit_publico_es_pib",
    ),
    BdeSeriesSpec(
        id="bono_es_10a",
        code="D_G0B1F0ZP",
        nombre="Rendimiento de bonos y obligaciones del Estado a 10 años (mercado secundario)",
        unidad="%",
        frecuencia="D",
        origen="Banco de España",
        licencia="CC BY 4.0 por conjunto (Catálogo de Datos BdE), citando la fuente",
        concepto="bono_es_10a",
    ),
    BdeSeriesSpec(
        id="fx_eur_usd",
        code="DTCCBCEUSDEUR.B",
        nombre="Tipo de cambio oficial EUR/USD (USD por euro, referencia BCE)",
        unidad="USD/EUR",
        frecuencia="D",
        origen="BCE (republicado por el Banco de España)",
        licencia="Uso libre citando al BCE; referencia oficial, no precio negociable",
        concepto="eur_usd_oficial",
        espejo_de="BCE",
    ),
    BdeSeriesSpec(
        id="euribor_1a",
        code="D_1NBAF472",
        nombre="Euríbor a un año (media mensual)",
        unidad="%",
        frecuencia="M",
        origen="EMMI (índice de tercero, republicado por el Banco de España)",
        licencia="Redistribución comercial NO acreditada: tras flag de licencia",
        concepto="euribor_1a",
        euribor=True,
    ),
    BdeSeriesSpec(
        id="euribor_3m",
        code="D_DNBAD172",
        nombre="Euríbor a 3 meses (diario)",
        unidad="%",
        frecuencia="D",
        origen="EMMI (índice de tercero, republicado por el Banco de España)",
        licencia="Redistribución comercial NO acreditada: tras flag de licencia",
        concepto="euribor_3m",
        euribor=True,
    ),
)

_BY_ID = {spec.id: spec for spec in CATALOG}
_BY_CODE = {spec.code: spec for spec in CATALOG}


def spec_for(series_id: str) -> BdeSeriesSpec:
    spec = _BY_ID.get(series_id)
    if spec is None:
        raise BdeError(f"serie BdE no catalogada: {series_id!r}")
    return spec


@dataclass(frozen=True)
class BdePoint:
    period: str  # fecha ISO del periodo, tal como la fecha el BdE
    value: float | None


@dataclass(frozen=True)
class BdeSeries:
    spec: BdeSeriesSpec
    points: tuple[BdePoint, ...]  # orden cronológico
    vintage: str  # fecha/hora UTC de extracción (la API no versiona)
    attribution: str = ATTRIBUTION
    source: str = "Banco de España"

    @property
    def latest(self) -> BdePoint | None:
        for point in reversed(self.points):
            if point.value is not None:
                return point
        return None


def _period(raw: Any, code: str) -> str:
    if not isinstance(raw, str) or len(raw) < 10:
        raise BdeError(f"{code}: fecha no válida")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError as exc:
        raise BdeError(f"{code}: fecha no válida {raw!r}") from exc


def _value(raw: Any, code: str, period: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
        raise BdeError(f"{code}: valor no numérico en {period}")
    return float(raw)


def parse_lista_series(payload: Any, *, spec: BdeSeriesSpec, vintage: str) -> BdeSeries:
    """Parsea la respuesta listaSeries de UNA serie, sin rellenar huecos."""
    if isinstance(payload, list):
        matches = [row for row in payload if isinstance(row, dict) and row.get("serie") == spec.code]
        if len(matches) != 1:
            raise BdeError(f"{spec.code}: se esperaba una serie, llegaron {len(matches)}")
        payload = matches[0]
    if not isinstance(payload, dict) or payload.get("serie") != spec.code:
        raise BdeError(f"{spec.code}: la respuesta trae otra serie")
    fechas, valores = payload.get("fechas"), payload.get("valores")
    if not isinstance(fechas, list) or not isinstance(valores, list) or not fechas:
        raise BdeError(f"{spec.code}: sin datos")
    if len(fechas) != len(valores):
        raise BdeError(f"{spec.code}: fechas/valores de distinta longitud")
    points: list[BdePoint] = []
    seen: set[str] = set()
    for raw_fecha, raw_valor in zip(fechas, valores, strict=True):
        period = _period(raw_fecha, spec.code)
        if period in seen:
            raise BdeError(f"{spec.code}: periodo duplicado {period}")
        seen.add(period)
        points.append(BdePoint(period=period, value=_value(raw_valor, spec.code, period)))
    points.sort(key=lambda p: p.period)
    return BdeSeries(spec=spec, points=tuple(points), vintage=vintage)


def parse_favoritas(payload: Any, *, specs: tuple[BdeSeriesSpec, ...], vintage: str) -> dict[str, BdeSeries]:
    """Parsea favoritas (último dato) exigiendo exactamente lo pedido."""
    if not isinstance(payload, list):
        raise BdeError("favoritas: formato inesperado")
    by_code: dict[str, Any] = {}
    for row in payload:
        if not isinstance(row, dict) or not isinstance(row.get("serie"), str):
            raise BdeError("favoritas: fila sin serie")
        if row["serie"] in by_code:
            raise BdeError(f"favoritas: serie duplicada {row['serie']}")
        by_code[row["serie"]] = row
    out: dict[str, BdeSeries] = {}
    for spec in specs:
        row = by_code.get(spec.code)
        if row is None or "fechaValor" not in row or "valor" not in row:
            raise BdeError(f"{spec.code}: favoritas no trae la serie pedida")
        period = _period(row["fechaValor"], spec.code)
        point = BdePoint(period=period, value=_value(row["valor"], spec.code, period))
        out[spec.id] = BdeSeries(spec=spec, points=(point,), vintage=vintage)
    return out


@dataclass(frozen=True)
class Contrast:
    """Resultado de contrastar BdE contra otra fuente (p. ej. BCE)."""

    concepto: str
    periodo: str
    valor_bde: float
    valor_otra: float
    otra_fuente: str
    estado: str  # "ok" | "en_revision"
    independiente: bool  # False si BdE es espejo de la otra fuente
    aviso: str


def contrast(
    series: BdeSeries,
    *,
    otra_fuente: str,
    otro_valor: float,
    otro_periodo: str,
    tolerancia: float,
) -> Contrast:
    """Compara sin promediar: discrepancia = en_revision con ambas cifras.

    Solo contrasta el mismo periodo; periodos distintos no son discrepancia,
    son datos distintos, y se rechaza el contraste en vez de fingirlo.
    """
    latest = series.latest
    if latest is None or latest.value is None:
        raise BdeError(f"{series.spec.code}: sin valor que contrastar")
    if otro_periodo != latest.period:
        raise BdeError(
            f"{series.spec.concepto}: periodos distintos ({latest.period} vs {otro_periodo}), no se contrasta"
        )
    if not math.isfinite(otro_valor) or tolerancia < 0:
        raise BdeError(f"{series.spec.concepto}: valor/tolerancia de contraste no válidos")
    independiente = series.spec.espejo_de is None or series.spec.espejo_de != otra_fuente
    diff = abs(latest.value - otro_valor)
    estado = "ok" if diff <= tolerancia else "en_revision"
    if estado == "ok":
        aviso = f"BdE y {otra_fuente} coinciden en {latest.period} (dif. {diff:g})."
    else:
        aviso = (
            f"Discrepancia en revisión ({series.spec.concepto}, {latest.period}): "
            f"BdE {latest.value:g} vs {otra_fuente} {otro_valor:g}; no se promedia."
        )
    if not independiente:
        aviso += f" Ojo: BdE republica a {otra_fuente} en esta serie; no es un testigo independiente."
    return Contrast(
        concepto=series.spec.concepto,
        periodo=latest.period,
        valor_bde=latest.value,
        valor_otra=float(otro_valor),
        otra_fuente=otra_fuente,
        estado=estado,
        independiente=independiente,
        aviso=aviso,
    )


@dataclass
class BdeClient:
    """Cliente síncrono mínimo; ``opener`` inyectable para tests sin red.

    Rate-limit respetuoso (≥1 s entre peticiones, reloj/dormir inyectables)
    y caché en memoria con TTL: la macro diaria/trimestral no se pide por
    usuario ni por pregunta.
    """

    opener: Callable[[str], bytes] | None = None
    timeout: float = 30.0
    min_interval: float = MIN_INTERVAL_SECONDS
    cache_ttl: float = CACHE_TTL_SECONDS
    _clock: Callable[[], float] = time.monotonic
    _sleep: Callable[[float], None] = time.sleep
    _last_request: float | None = field(default=None, init=False)
    _cache: dict[str, tuple[float, Any]] = field(default_factory=dict, init=False)

    def _check_flags(self, specs: tuple[BdeSeriesSpec, ...]) -> None:
        if not bde_enabled():
            raise BdeDisabled(f"BdE apagado: activa {FLAG_ENV}=1 para usarlo")
        if any(spec.euribor for spec in specs) and not euribor_enabled():
            raise BdeDisabled(
                f"Euríbor BdE segregado: la redistribución comercial no está acreditada; "
                f"activa también {EURIBOR_FLAG_ENV}=1 solo con licencia aclarada"
            )

    def _fetch(self, url: str) -> Any:
        now = self._clock()
        if self._last_request is not None:
            wait = self.min_interval - (now - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()
        try:
            if self.opener is not None:
                raw = self.opener(url)
            else:
                request = urllib.request.Request(url, headers=_HEADERS)
                with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - host fijo BdE
                    raw = response.read()
            # El BdE sirve SIEMPRE gzip (content-encoding: gzip aunque no se
            # pida; medido en vivo 2026-12-14). Sin descomprimir, toda
            # respuesta real fallaba al decodificar UTF-8 y el conector se
            # declaraba "no disponible" en cada llamada. La descompresion
            # va con techo y exige stream completo: truncada, corrupta o
            # inflada sin limite es BdeError, nunca excepcion suelta.
            if raw[:2] == b"\x1f\x8b":
                raw = _gunzip_bounded(raw)
            return json.loads(raw.decode("utf-8"))
        except BdeError:
            raise
        except Exception as exc:  # red o JSON: fail-closed, sin cifra
            raise BdeError(f"BdE no disponible ({type(exc).__name__})") from exc

    @staticmethod
    def _vintage() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def latest(self, series_ids: tuple[str, ...]) -> dict[str, BdeSeries]:
        """Último dato de varias series en UNA petición (favoritas)."""
        specs = tuple(spec_for(sid) for sid in series_ids)
        if not specs:
            raise BdeError("sin series pedidas")
        self._check_flags(specs)
        key = "favoritas:" + ",".join(spec.code for spec in specs)
        hit = self._cache.get(key)
        if hit is not None and 0 <= self._clock() - hit[0] < self.cache_ttl:
            return hit[1]
        codes = ",".join(urllib.parse.quote(spec.code, safe="._") for spec in specs)
        payload = self._fetch(f"{BASE_URL}/favoritas?idioma=es&series={codes}")
        result = parse_favoritas(payload, specs=specs, vintage=self._vintage())
        self._cache[key] = (self._clock(), result)
        return result

    def series(self, series_id: str, *, rango: str = "30M") -> BdeSeries:
        """Serie con historia (listaSeries); rango según la API oficial."""
        spec = spec_for(series_id)
        self._check_flags((spec,))
        if not _RANGO_RE.match(rango):
            raise BdeError(f"rango BdE no válido: {rango!r}")
        key = f"listaSeries:{spec.code}:{rango}"
        hit = self._cache.get(key)
        if hit is not None and 0 <= self._clock() - hit[0] < self.cache_ttl:
            return hit[1]
        code = urllib.parse.quote(spec.code, safe="._")
        payload = self._fetch(f"{BASE_URL}/listaSeries?idioma=es&series={code}&rango={rango}")
        result = parse_lista_series(payload, spec=spec, vintage=self._vintage())
        self._cache[key] = (self._clock(), result)
        return result
