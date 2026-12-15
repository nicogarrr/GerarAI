"""Divisa de cotizacion por listado y subunidades (peniques, centavos, agorot).

Yahoo y FMP cotizan Londres en peniques (``GBp``/``GBX``), Johannesburgo en
centavos de rand (``ZAc``/``ZAC``) y Tel Aviv en agorot (``ILA``). Guardar ese
numero y compararlo con un valor en libras daba errores x100 (CGEO.L: 4.255
peniques frente a un valor de 42,55 GBP). Nada de lo guardado se reescribe:
``MarketPrice`` conserva el precio tal y como lo da el proveedor y la
conversion a la unidad principal se hace al LEER, en las fronteras de
valoracion y cartera.

Fuentes de las subunidades: ISO 4217 no define codigos para subunidades;
``GBX``/``ZAC``/``ILA`` son la convencion de mercado (Bloomberg, LSEG) y
``GBp``/``ZAc`` la de Yahoo. 1 GBP = 100 peniques, 1 ZAR = 100 centavos,
1 ILS = 100 agorot.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache

from sqlalchemy.orm import Session

from app.valuation.call_cache import cached

# Codigo de subunidad -> (divisa ISO principal, divisor). Las claves en
# minusculas mixtas (``GBp``) se comparan SIN pasar a mayusculas: ``GBP`` en
# mayusculas son libras, ``GBp`` son peniques.
MINOR_UNITS: dict[str, tuple[str, int]] = {
    "GBX": ("GBP", 100),
    "GBp": ("GBP", 100),
    "GBPENCE": ("GBP", 100),
    "ZAC": ("ZAR", 100),
    "ZAc": ("ZAR", 100),
    "ILA": ("ILS", 100),
    "ILa": ("ILS", 100),
    "ILX": ("ILS", 100),
}

# ISO 4217 vigentes (lista de la ISO/SIX, 2026) + CNH (yuan offshore: IBKR y
# Yahoo lo usan como divisa de liquidacion). Tres letras cualesquiera
# («NaN», «XYZ») ya no pasan: ningun tipo de cambio sabria convertirlas y la
# posicion quedaria «incompleta» para siempre.
ISO_4217_CODES: frozenset[str] = frozenset(
    [
        "AED", "AFN", "ALL", "AMD", "ANG", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM", "BBD",
        "BDT", "BGN", "BHD", "BIF", "BMD", "BND", "BOB", "BOV", "BRL", "BSD", "BTN", "BWP",
        "BYN", "BZD", "CAD", "CDF", "CHE", "CHF", "CHW", "CLF", "CLP", "CNY", "COP", "COU",
        "CRC", "CUC", "CUP", "CVE", "CZK", "DJF", "DKK", "DOP", "DZD", "EGP", "ERN", "ETB",
        "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GNF", "GTQ", "GYD", "HKD",
        "HNL", "HRK", "HTG", "HUF", "IDR", "ILS", "INR", "IQD", "IRR", "ISK", "JMD", "JOD",
        "JPY", "KES", "KGS", "KHR", "KMF", "KPW", "KRW", "KWD", "KYD", "KZT", "LAK", "LBP",
        "LKR", "LRD", "LSL", "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU",
        "MUR", "MVR", "MWK", "MXN", "MXV", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR",
        "NZD", "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR", "RON", "RSD",
        "RUB", "RWF", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE", "SLL", "SOS",
        "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB", "TJS", "TMT", "TND", "TOP", "TRY",
        "TTD", "TWD", "TZS", "UAH", "UGX", "USD", "USN", "UYI", "UYU", "UYW", "UZS", "VED",
        "VES", "VND", "VUV", "WST", "XAF", "XAG", "XAU", "XBA", "XBB", "XBC", "XBD", "XCD",
        "XCG", "XDR", "XOF", "XPD", "XPF", "XPT", "XSU", "XUA", "YER", "ZAR", "ZMW", "ZWG",
        "ZWL", "CNH",
    ]
)

_MINOR_UNIT_CODES_UPPER = frozenset(code.upper() for code in MINOR_UNITS)


def is_currency_code(raw: str | None, *, allow_subunits: bool = True) -> bool:
    """``True`` si ``raw`` es un codigo ISO 4217 (sin distinguir mayusculas)
    o, con ``allow_subunits``, una subunidad de cotizacion (GBp, GBX, ZAc...)."""
    text = (raw or "").strip()
    if text in MINOR_UNITS:  # «GBp» son peniques aunque en mayusculas sea GBP
        return allow_subunits
    if text.upper() in ISO_4217_CODES:
        return True
    return allow_subunits and text.upper() in _MINOR_UNIT_CODES_UPPER


_FX_PAIR_SYMBOL = re.compile(r"^([A-Z]{3})\.([A-Z]{3})$")


_STRIP_CHARS = " \t\n\r\f\v"  # misma normalización que export_price_gap_30d.sql


def fx_pair_shape_codes(raw: str | None) -> tuple[str, str] | None:
    """Dos ISO 4217 distintos separados por punto, o ``None`` (forma inequivoca).

    Solo la forma exacta AAA.BBB con ambos codigos ISO: BRK.B, CGEO.L o
    SAN.MC no coinciden. No decide mercado ni divisa de ninguna accion.
    Normalización explícita compartida con el SQL del KPI: espacios,
    tabulaciones y saltos al inicio/fin (``_STRIP_CHARS``) y mayúsculas.
    """
    match = _FX_PAIR_SYMBOL.fullmatch((raw or "").strip(_STRIP_CHARS).upper())
    if not match:
        return None
    base, quote = match.groups()
    if base == quote or base not in ISO_4217_CODES or quote not in ISO_4217_CODES:
        return None
    return base, quote


def is_fx_pair_symbol(raw: str | None) -> bool:
    """``True`` si ``raw`` tiene forma inequivoca de par de divisas (EUR.USD)."""
    return fx_pair_shape_codes(raw) is not None


# Unidad en la que cotiza cada sufijo de Yahoo. Londres, Johannesburgo y Tel
# Aviv cotizan acciones en subunidad. Solo sufijos con una divisa inequivoca.
SUFFIX_QUOTE_UNIT: dict[str, str] = {
    ".L": "GBX",
    ".JO": "ZAC",
    ".TA": "ILA",
    ".MC": "EUR",
    ".PA": "EUR",
    ".DE": "EUR",
    ".F": "EUR",
    ".AS": "EUR",
    ".BR": "EUR",
    ".MI": "EUR",
    ".LS": "EUR",
    ".VI": "EUR",
    ".HE": "EUR",
    ".IR": "EUR",
    ".SW": "CHF",
    ".T": "JPY",
    ".HK": "HKD",
    ".TO": "CAD",
    ".V": "CAD",
    ".AX": "AUD",
    ".ST": "SEK",
    ".CO": "DKK",
    ".OL": "NOK",
    ".SS": "CNY",
    ".SZ": "CNY",
    ".KS": "KRW",
    ".TW": "TWD",
    ".SA": "BRL",
    ".MX": "MXN",
    ".NS": "INR",
    ".BO": "INR",
    ".SI": "SGD",
    ".WA": "PLN",
}


@lru_cache(maxsize=512)
def normalize_currency(raw: str | None) -> tuple[str | None, int]:
    """``(divisa ISO principal, divisor)`` de un codigo de divisa del proveedor.

    ``"GBp"`` -> ``("GBP", 100)``; ``"usd"`` -> ``("USD", 1)``; vacio -> ``(None, 1)``.
    Pura y con un puñado de codigos distintos: se memoriza (la reconstruccion
    de la cartera la llama decenas de miles de veces por vista).
    """
    text = (raw or "").strip()
    if not text:
        return None, 1
    if text in MINOR_UNITS:
        return MINOR_UNITS[text]
    upper = text.upper()
    if upper in MINOR_UNITS:
        return MINOR_UNITS[upper]
    return upper, 1


def monetary_amount_scale(raw: str | None) -> tuple[str, int] | None:
    """Identidad y escala de un importe monetario, nunca un ratio ni por acción."""
    if not is_currency_code(raw):
        return None
    major, divisor = normalize_currency(raw)
    return (major, divisor) if major is not None else None


def canonical_currency_code(raw: str | None) -> str:
    """Codigo de divisa listo para guardar, sin perder la subunidad.

    ``.upper()`` a secas convierte ``GBp`` (peniques) en ``GBP`` (libras) y
    multiplica el importe por 100. Aqui una subunidad conocida conserva su
    forma (``GBp``, ``ZAc``, ``ILa``, ``GBX``) y el resto va en mayusculas.
    """
    text = (raw or "").strip()
    if text in MINOR_UNITS:
        return text
    return text.upper()


def _ticker_suffix(ticker: str) -> str | None:
    text = (ticker or "").strip().upper()
    if "." not in text:
        return None
    return "." + text.rsplit(".", 1)[1]


def listing_quote_unit(ticker: str | None, company_currency: str | None = None) -> str:
    """Unidad en la que el proveedor cotiza este listado (puede ser subunidad).

    Precedencia: una subunidad declarada en ``Company.currency`` (``GBX``) >
    el sufijo del ticker (``.L`` -> ``GBX``, ``.MC`` -> ``EUR``) >
    ``Company.currency`` > ``USD``. El sufijo manda sobre ``Company.currency``
    porque el enriquecimiento crea las fichas con ``USD`` por defecto.
    """
    declared = (company_currency or "").strip()
    if declared and (declared in MINOR_UNITS or declared.upper() in MINOR_UNITS):
        return declared
    suffix = _ticker_suffix(ticker or "")
    if suffix and suffix in SUFFIX_QUOTE_UNIT:
        return SUFFIX_QUOTE_UNIT[suffix]
    major, _ = normalize_currency(declared)
    return major or "USD"


def listing_currency(ticker: str | None, company_currency: str | None = None) -> str:
    """Divisa ISO principal del listado (``CGEO.L`` -> ``GBP``)."""
    major, _ = normalize_currency(listing_quote_unit(ticker, company_currency))
    return major or "USD"


@dataclass(frozen=True)
class MajorAmount:
    value: float
    currency: str


def to_major_units(value: float | Decimal, unit: str | None) -> MajorAmount | None:
    """Convierte un importe de ``unit`` (quiza subunidad) a su divisa principal.

    ``to_major_units(4255, "GBX")`` -> ``MajorAmount(42.55, "GBP")``. None si la
    unidad es desconocida: nunca se supone una divisa.
    """
    major, divisor = normalize_currency(unit)
    if major is None:
        return None
    return MajorAmount(value=float(value) / divisor, currency=major)


# ---------------------------------------------------------------------------
# Divisa de los hechos y conversion FX point-in-time
# ---------------------------------------------------------------------------

_NON_MONETARY_UNITS = frozenset({"SHARES", "DECIMAL", "PURE", "RATIO", "PERCENT", "PCT", "X", "%", "BPS"})

# Antiguedad maxima del tipo de cambio respecto a la fecha del precio. El BCE
# publica cada dia habil: un fin de semana largo con festivo son 4-5 dias.
FX_MAX_AGE_DAYS = 7


def fact_currency(unit: str | None) -> str | None:
    """Divisa de un hecho monetario segun su unidad; None si no es monetario.

    ``"CNY"`` -> ``"CNY"``; ``"USD/share"`` -> ``"USD"``; ``"shares"``,
    ``"decimal"`` -> None.
    """
    text = (unit or "").strip()
    if not text:
        return None
    head = text.split("/", 1)[0].strip()
    if head.upper() in _NON_MONETARY_UNITS:
        return None
    major, _ = normalize_currency(head)
    if major is None or len(major) != 3 or not major.isalpha():
        return None
    return major


def reporting_currencies(units: Iterable[str | None]) -> set[str]:
    """Divisas monetarias distintas presentes en un conjunto de unidades."""
    found: set[str] = set()
    for unit in units:
        code = fact_currency(unit)
        if code is not None:
            found.add(code)
    return found


@dataclass(frozen=True)
class FxQuote:
    """``amount_from * rate = amount_to`` a la fecha ``rate_date`` (<= ``on``)."""

    from_currency: str
    to_currency: str
    rate: float
    rate_date: date | None
    source: str | None
    path: tuple[str, ...]

    def as_trace(self) -> dict:
        return {
            "from": self.from_currency,
            "to": self.to_currency,
            "rate": self.rate,
            "rate_date": self.rate_date.isoformat() if self.rate_date else None,
            "source": self.source,
            "path": list(self.path),
        }


def _leg(
    db: Session, from_ccy: str, to_ccy: str, on: date, *, max_age_days: int = FX_MAX_AGE_DAYS
) -> tuple[float, date | None, str | None] | None:
    from app.services.portfolio_fx_service import PortfolioFXService

    found = PortfolioFXService().rate_with_provenance(
        db, quote_currency=from_ccy, base_currency=to_ccy, as_of=on, max_age_days=max_age_days
    )
    if not found or found.get("rate") is None:
        return None
    rate = float(found["rate"])
    if not rate > 0:
        return None
    return rate, found.get("rate_date"), found.get("source")


def resolve_fx(
    db: Session,
    from_currency: str,
    to_currency: str,
    on: date,
    *,
    max_age_days: int = FX_MAX_AGE_DAYS,
    pivots: Iterable[str] = ("EUR", "USD"),
) -> FxQuote | None:
    """Tipo de cambio POINT-IN-TIME de ``fx_rates``; None si no hay uno valido.

    Solo filas con ``rate_date <= on`` (nunca un tipo futuro) y con como mucho
    ``max_age_days`` de antiguedad: un tipo de hace meses no se usa como si
    fuera el del dia. Directo o inverso primero; si no, cruzado por una divisa
    pivote (la tabla del BCE es EUR->X, asi que CNY->USD = CNY->EUR->USD).
    Nunca se inventa un tipo.
    """
    # Misma consulta repetida dentro de una valoracion (14 SELECTs a fx_rates
    # medidos por llamada): cache acotada a la llamada; la clave es la peticion
    # completa (par, fecha, edad maxima y pivotes).
    return cached(
        db,
        "resolve_fx",
        (from_currency, to_currency, on.isoformat(), max_age_days, tuple(p.upper() for p in pivots)),
        lambda: _resolve_fx_uncached(db, from_currency, to_currency, on, max_age_days=max_age_days, pivots=pivots),
    )


def _resolve_fx_uncached(
    db: Session,
    from_currency: str,
    to_currency: str,
    on: date,
    *,
    max_age_days: int = FX_MAX_AGE_DAYS,
    pivots: Iterable[str] = ("EUR", "USD"),
) -> FxQuote | None:
    # ``.upper()`` a secas convertiria ``GBp`` (peniques) en ``GBP`` (libras):
    # tipo x100. La subunidad se conserva y el servicio FX aplica su divisor.
    src = canonical_currency_code(from_currency)
    dst = canonical_currency_code(to_currency)
    src_major, src_divisor = normalize_currency(src)
    dst_major, dst_divisor = normalize_currency(dst)
    if src_major == dst_major:
        # Misma divisa (quiza subunidad): conversion exacta, sin tabla FX.
        path = (src,) if src == dst else (src, dst)
        return FxQuote(src, dst, dst_divisor / src_divisor, None, None, path)

    def fresh(rate_date: date | None) -> bool:
        return rate_date is not None and (on - rate_date).days <= max_age_days

    direct = _leg(db, src, dst, on, max_age_days=max_age_days)
    if direct is not None and fresh(direct[1]):
        return FxQuote(src, dst, direct[0], direct[1], direct[2], (src, dst))
    for pivot in pivots:
        pivot = pivot.upper()
        if pivot in {src_major, dst_major}:
            continue
        first = _leg(db, src, pivot, on, max_age_days=max_age_days)
        second = _leg(db, pivot, dst, on, max_age_days=max_age_days)
        if first is None or second is None:
            continue
        if not (fresh(first[1]) and fresh(second[1])):
            continue
        dates = [d for d in (first[1], second[1]) if d is not None]
        oldest = min(dates) if dates else None
        source = first[2] if first[2] == second[2] else f"{first[2]}+{second[2]}"
        return FxQuote(src, dst, first[0] * second[0], oldest, source, (src, pivot, dst))
    return None


def _price_es(value: float) -> str:
    """Precio con dos decimales en formato español (1.234,56), como el texto del DCF inverso."""
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _rescale_reverse_explanation(reverse: dict, old_price: object, new_price: object) -> None:
    """El texto del DCF inverso cita el precio con el que se resolvió.

    El motor lo resuelve con el precio traducido a la divisa de las cuentas;
    tras reescalar ``market_price`` a la divisa del listado, el texto
    («El precio de X descuenta…», «…justifica el precio de X.») tiene que citar
    ese mismo precio y no el traducido. Solo cambia la cifra del precio: las
    tasas del texto (crecimiento, margen, WACC) no dependen de la divisa.
    """
    text = reverse.get("explanation_es")
    if not isinstance(text, str) or not text:
        return
    if isinstance(old_price, bool) or isinstance(new_price, bool):
        return
    if not isinstance(old_price, (int, float)) or not isinstance(new_price, (int, float)):
        return
    before, after = _price_es(old_price), _price_es(new_price)
    if before == after:
        return
    reverse["explanation_es"] = text.replace(f"precio de {before}", f"precio de {after}")


# Campos por accion del resultado de un motor, en la divisa del motor.
_PER_SHARE_FIELDS = ("bear_value", "base_value", "bull_value", "expected_value")


def scale_per_share_outputs(result: dict, factor: float) -> None:
    """Multiplica por ``factor`` los importes por accion del resultado (in situ).

    Ratios (margen de seguridad, crecimiento implicito, WACC) son invariantes
    a la divisa y no se tocan.
    """

    def scaled(value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return value
        return value * factor

    for key in _PER_SHARE_FIELDS:
        if key in result:
            result[key] = scaled(result[key])
    listed = result.get("listed_share_values")
    if isinstance(listed, dict):
        result["listed_share_values"] = {k: scaled(v) for k, v in listed.items()}
    sensitivity = result.get("sensitivity")
    if isinstance(sensitivity, dict):
        for row in sensitivity.get("rows") or []:
            if not isinstance(row, dict):
                continue
            for cell in row.get("values") or []:
                if isinstance(cell, dict) and "value_per_share" in cell:
                    cell["value_per_share"] = scaled(cell["value_per_share"])
    reverse = result.get("reverse_dcf")
    if isinstance(reverse, dict):
        engine_price = reverse.get("market_price")
        for key in ("market_price", "solved_value_per_share"):
            if key in reverse:
                reverse[key] = scaled(reverse[key])
        _rescale_reverse_explanation(reverse, engine_price, reverse.get("market_price"))
    scenarios = result.get("scenarios")
    if isinstance(scenarios, dict):
        for data in scenarios.values():
            if isinstance(data, dict) and "value_per_share" in data:
                data["value_per_share"] = scaled(data["value_per_share"])
