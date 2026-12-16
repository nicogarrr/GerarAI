"""Proveedor de niveles 1-4 por valoracion para el esqueleto ``entry_level_alerts``.

Conecta el valor justo canonico (``fair_value_service``: tesis publicada o
motor publicable, con la precedencia ya resuelta por ``choose``) con la
costura ``LevelProvider`` del esqueleto neutral de avisos de nivel, sin
modificarlo. Es el segundo proveedor sobre la misma costura: el primero es
el DCA (``dca_level_provider.py``, PR #2258), que mira el precio contra su
propia historia; este mira el precio contra su valor.

Regla (decision de producto, 2026-12-07; umbrales ajustables tras uso real):
el margen de seguridad ``(V - P) / V`` — la misma convencion que
``ThesisVersion.margin_of_safety`` y ``margen_seguridad_pct`` de
``thesis_invalidation_rules`` — se traduce a nivel con los umbrales de
``ValuationLevelParams`` (por defecto 20 % / 35 % / 50 %):

* margen >= 50 % -> nivel 4 (descuento excepcional);
* margen >= 35 % -> nivel 3 (descuento profundo);
* margen >= 20 % -> nivel 2 (margen de seguridad clasico: el minimo que
  Graham pedia antes de comprar);
* por debajo -> nivel 1 (aportacion normal: sin descuento suficiente).

El empate en un umbral sube al nivel superior (``>=``); es la unica
interpretacion que no deja un margen exactamente en el corte sin nivel.

Garantias (nunca se inventa un nivel):

* sin valor justo publicable o unidades comparables no hay lectura;
* ambas cifras deben estar fechadas, nunca después del día evaluado;
* valor justo desactualizado (``fair_value_stale``: tesis antigua o
  desplazada segun ``choose``) no da lectura: jamas un nivel con datos
  viejos. La lectura provisional existe solo para el precio: si el ultimo
  cierre asentado no es el de hoy, el nivel puede cambiar con el proximo
  cierre y la lectura es ``provisional``; con cierre de hoy es
  ``confirmed``.
* sin precio (o precio no positivo) no hay lectura;
* valor justo fuera de la banda de plausibilidad del motor
  (``PLAUSIBILITY_BAND``, 0,2x-5x el precio, la misma de
  ``app.valuation.normalized_fcf.plausibility_warning``) no da lectura:
  la ficha lo muestra con aviso, pero un DCF a 26x el precio (PRM en
  prod 2026-12-12: valor 322 frente a cierre 12, WACC 4,9 % y 87 % del
  valor en el terminal) no es un «descuento excepcional» nivel 4 ni
  debe disparar avisos de compra. A21: 90 de 661 valoraciones
  publicables y 91 de 648 tesis publicadas caian fuera de banda;
* ``model_version`` = ``ValuationLevelParams.version``; ``data_source``
  declara la fuente del valor (tesis/motor) y la del cierre.

El import del esqueleto es perezoso, como en el proveedor DCA: si ese modulo
aun no esta en la rama, este proveedor sigue importando y ``read`` lanza
``RuntimeError`` explicito.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

RULE_SOURCE = "Valoración por margen de seguridad (valor justo)"

# Umbrales por defecto: decision de producto 2026-12-07 (ver docstring del
# modulo). Se ajustan cambiando ValuationLevelParams, no el codigo.
LEVEL2_MARGIN = 0.20
LEVEL3_MARGIN = 0.35
LEVEL4_MARGIN = 0.50

# Misma banda que normalized_fcf.PLAUSIBILITY_BAND (no se importa: ese
# modulo arrastra el motor DCF entero y este proveedor es stdlib puro;
# un test fija que ambas coinciden).
PLAUSIBILITY_BAND = (0.2, 5.0)


def fair_value_plausible(fair_value: float | None, price: float | None) -> bool:
    """True si valor/precio cae en la banda 0,2x-5x (bordes incluidos).

    Sin cifra comparable devuelve False: no plausible y sin dato se
    tratan igual aqui (sin lectura), nunca como nivel inventado.
    """
    try:
        value = float(fair_value)  # type: ignore[arg-type]
        close = float(price)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    if not math.isfinite(value) or not math.isfinite(close):
        return False
    if value <= 0 or close <= 0:
        return False
    low, high = PLAUSIBILITY_BAND
    # Epsilon relativo: 2,4/12 = 0,19999999999999998 en binario y el borde
    # exacto 0,2x (documentado como incluido) quedaba fuera sin el.
    ratio = value / close
    return low * (1 - 1e-9) <= ratio <= high * (1 + 1e-9)


@dataclass(frozen=True)
class ValuationLevelParams:
    """Umbrales de margen por nivel (tanto por uno) y version del modelo."""

    level2_margin: float = LEVEL2_MARGIN
    level3_margin: float = LEVEL3_MARGIN
    level4_margin: float = LEVEL4_MARGIN
    version: str = "valuation-levels-v1"

    def __post_init__(self) -> None:
        margins = (self.level2_margin, self.level3_margin, self.level4_margin)
        if any(not math.isfinite(m) or not 0 < m < 1 for m in margins):
            raise ValueError(f"umbrales de margen fuera de (0, 1): {margins!r}")
        if not self.level2_margin < self.level3_margin < self.level4_margin:
            raise ValueError(f"umbrales de margen sin ordenar: {margins!r}")


DEFAULT_PARAMS = ValuationLevelParams()


@dataclass(frozen=True)
class ValuationSnapshot:
    """Lo que el proveedor necesita para un ticker: valor justo y precio.

    ``fair_value_stale`` es el ``stale`` de la lectura canonica
    (``fair_value_service.choose``): True = tesis antigua o desplazada.
    """

    fair_value: float | None
    fair_value_as_of: date | None
    fair_value_source: str  # "tesis" | "motor" | "motor_orientativo" | ...
    fair_value_stale: bool
    price: float | None
    price_as_of: date | None
    price_source: str
    currency: str | None = None
    thesis_version: int | None = None
    fair_value_publishable: bool = True
    price_comparable: bool = True

    def skip_reason(self, today: date) -> str | None:
        """Una regla para la lectura, el motivo devuelto y la vigencia del nivel."""
        if self.fair_value is None:
            return "sin_valor_justo"
        if self.fair_value_stale:
            return "valor_desactualizado"
        if not self.fair_value_publishable or self.fair_value_source == "motor_orientativo":
            return "valor_no_publicable"
        if self.fair_value_as_of is None or self.fair_value_as_of > today:
            return "fecha_valor_no_valida"
        if not self.price_comparable:
            return "divisa_no_comparable"
        if self.price is None:
            return "sin_precio"
        if self.price_as_of is None or self.price_as_of > today:
            return "fecha_precio_no_valida"
        if not fair_value_plausible(self.fair_value, self.price):
            return "valor_no_plausible"
        return None


SnapshotLoader = Callable[[str], ValuationSnapshot | None]


def margin_of_safety(fair_value: float | None, price: float | None) -> float | None:
    """``(V - P) / V`` en tanto por uno, o None si no hay cifra comparable.

    Un valor justo no positivo no es comparable con ningun precio; un precio
    no positivo tampoco es un precio. Ambos casos son «sin dato», nunca un
    margen inventado.
    """
    try:
        value = float(fair_value)  # type: ignore[arg-type]
        close = float(price)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or not math.isfinite(close):
        return None
    if value <= 0 or close <= 0:
        return None
    from app.valuation.margin_convention import guarded_margin_of_safety

    margin, _reason = guarded_margin_of_safety(value, close)
    return margin


def margin_to_level(margin: float, params: ValuationLevelParams = DEFAULT_PARAMS) -> int:
    """Nivel 1..4 del esqueleto para un margen de seguridad (tanto por uno)."""
    if not math.isfinite(margin):
        raise ValueError(f"margen no finito: {margin!r}")
    if margin >= params.level4_margin:
        return 4
    if margin >= params.level3_margin:
        return 3
    if margin >= params.level2_margin:
        return 2
    return 1


@dataclass
class ValuationLevelProvider:
    """Implementa ``entry_level_alerts.LevelProvider`` con el valor justo.

    ``load_snapshot(ticker)`` devuelve el valor justo canonico ya resuelto
    (precedencia tesis/motor de ``fair_value_service``) y el ultimo cierre
    asentado, o ``None`` si no hay dato fiable (sin dato no se inventa
    lectura).
    """

    load_snapshot: SnapshotLoader
    params: ValuationLevelParams = DEFAULT_PARAMS
    today: date | None = None

    def read(self, ticker: str) -> Any:
        try:
            from app.services.entry_level_alerts import LevelReading
        except ImportError as exc:  # pragma: no cover - depende de la rama
            raise RuntimeError("entry_level_alerts no esta disponible en esta rama") from exc
        snapshot = self.load_snapshot(ticker)
        today = self.today or date.today()
        if snapshot is None or snapshot.skip_reason(today) or snapshot.price_as_of is None:
            return None
        margin = margin_of_safety(snapshot.fair_value, snapshot.price)
        if margin is None:
            return None
        return LevelReading(
            ticker=ticker.strip().upper(),
            level=margin_to_level(margin, self.params),
            signal_date=snapshot.price_as_of,
            close=snapshot.price,
            rule_source=RULE_SOURCE,
            model_version=self.params.version,
            data_source=(
                f"valor justo ({snapshot.fair_value_source}) + cierre {snapshot.price_source}"
            ),
            data_as_of=snapshot.price_as_of,
            status="confirmed" if snapshot.price_as_of == today else "provisional",
        )
