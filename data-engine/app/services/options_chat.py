"""Chat: precio teorico y griegas de una opcion europea, solo con datos EXPLICITOS.

Determinista y sin LLM: lee spot, strike, plazo, tipo, dividendo y volatilidad
del propio mensaje. Si falta o es ambiguo cualquiera, los pide; nunca los inventa
(ni siquiera dividendo 0). No es una cotizacion ni una recomendacion.
"""

from __future__ import annotations

import re

from app.schemas import ChatResponse
from app.services.options_education import Inputs as OptionInputs
from app.services.options_education import european_greeks, european_price

_ORDER_RE = re.compile(r"(?i)\b(?:compra|comprar|vende|vender|ejecuta|abre|abrir|buy|sell)\b")
_OPTION_RE = re.compile(r"(?i)\b(?:opci[oó]n(?:es)?|calls?|puts?|griegas|greeks|black[\s-]?scholes)\b")
_CALC_RE = re.compile(
    r"(?i)\b(?:precio\s+te[oó]rico|valor\s+te[oó]rico|griegas|greeks|delta|gamma|theta|vega|"
    r"black[\s-]?scholes|calcula\w*|valora\w*|cu[aá]nto\s+vale)\b"
)
# Numero sin separador de miles: «1.250,5» no casa y se pide de nuevo (ambiguo).
MIN_LABELLED_INPUTS = 2
MAX_VOL_PCT = 300.0
MAX_YEARS = 30.0
MAX_RATE_PCT = 100.0
_NUM = r"(\d+(?:[.,]\d+)?)(?![\d.,]*\d)"
_SEP = r"\s*(?:de|en|a|=|:)?\s*"


def _find(text: str, label: str, *, pct: bool = False) -> list[float]:
    tail = r"\s*%" if pct else r"(?!\s*%)"
    found = re.findall(rf"(?i)\b(?:{label}){_SEP}{_NUM}{tail}", text)
    return sorted({float(v.replace(",", ".")) for v in found})


def _es(value: float, digits: int = 4) -> str:
    value = 0.0 if round(value, digits) == 0 else value  # sin «-0,0000»
    text = f"{value:,.{digits}f}".replace(",", "\x07").replace(".", ",").replace("\x07", ".")
    return text


def _response(lines: list[str], tag: str) -> ChatResponse:
    return ChatResponse(
        answer="\n\n".join(lines),
        sources=[],
        model="deterministic",
        prompt_version="options-chat-v1",
        confidence=0.9,
        llm_trace={"path": tag, "provider_calls": 0, "generated": False},
    )


_WARNING = (
    "Aviso: es el modelo europeo de Black-Scholes-Merton con dividendo continuo. No es una cotizacion "
    "ni una recomendacion, no cubre ejercicio americano ni dividendos discretos, y la delta no es la "
    "probabilidad de ganar."
)

_FIELDS = (
    "spot (precio del subyacente)",
    "strike (precio de ejercicio)",
    "plazo (en años, meses o días)",
    "tipo libre de riesgo (en %)",
    "dividendo (en %, indica 0 % si no paga)",
    "volatilidad (en %)",
)


def options_answer(question: str) -> ChatResponse | None:
    """None si no es una peticion de precio teorico/griegas de una opcion."""
    if _ORDER_RE.search(question) or not _OPTION_RE.search(question) or not _CALC_RE.search(question):
        return None
    kinds = {k.lower() for k in re.findall(r"(?i)\b(call|put)s?\b", question)}
    spot = _find(question, r"spot|subyacente")
    strike = _find(question, r"strike|precio\s+de\s+ejercicio|ejercicio")
    rate = _find(
        question,
        r"tipo(?:\s+libre\s+de\s+riesgo)?|tasa(?:\s+libre\s+de\s+riesgo)?|libre\s+de\s+riesgo",
        pct=True,
    )
    div = _find(question, r"dividendo|rentabilidad\s+por\s+dividendo|dividend\s+yield", pct=True)
    vol = _find(question, r"volatilidad|vol|sigma", pct=True)
    years: list[float] = []
    for value, unit in re.findall(rf"(?i){_NUM}\s*(a[nñ]os?|meses|d[ií]as)\b", question):
        number = float(value.replace(",", "."))
        unit = unit.lower()
        years.append(number if unit.startswith("a") else number / 12 if unit == "meses" else number / 365)
    years = sorted(set(years))

    # Solo se interviene con datos numericos etiquetados (>= 2 de los 6): sin ellos la
    # pregunta es conceptual o de la cartera y sigue su ruta normal.
    labelled = sum(bool(v) for v in (spot, strike, years, rate, div, vol))
    if labelled < MIN_LABELLED_INPUTS:
        return None
    out_of_range = (
        any(v > MAX_VOL_PCT for v in vol)
        or any(v > MAX_YEARS for v in years)
        or any(abs(v) > MAX_RATE_PCT for v in rate)
        or any(not 0 <= v <= MAX_RATE_PCT for v in div)
    )
    if out_of_range:
        return _response(
            [
                f"Algun dato esta fuera de rango razonable (volatilidad hasta {MAX_VOL_PCT:.0f} %, plazo hasta "
                f"{MAX_YEARS:.0f} años, tipo hasta ±{MAX_RATE_PCT:.0f} %, dividendo entre 0 y {MAX_RATE_PCT:.0f} %). "
                "Revisalo, por ejemplo si pusiste 20 donde querias 20 %.",
                _WARNING,
            ],
            "options_invalid",
        )
    values = [
        (len(kinds) == 1, "tipo de opcion (call o put)"),
        (len(spot) == 1, _FIELDS[0]),
        (len(strike) == 1, _FIELDS[1]),
        (len(years) == 1, _FIELDS[2]),
        (len(rate) == 1, _FIELDS[3]),
        (len(div) == 1, _FIELDS[4]),
        (len(vol) == 1, _FIELDS[5]),
    ]
    missing = [name for ok, name in values if not ok]
    if missing:
        return _response(
            [
                "Para calcular el precio teorico y las griegas necesito datos explicitos y no voy a suponer "
                "ninguno. Faltan o son ambiguos:\n- " + "\n- ".join(missing),
                _WARNING,
            ],
            "options_inputs_needed",
        )
    kind = next(iter(kinds))
    try:
        inputs = OptionInputs(spot[0], strike[0], years[0], rate[0] / 100, div[0] / 100, vol[0] / 100, kind)
        price = european_price(inputs)
        greeks = european_greeks(inputs)
    except ValueError:
        return _response(
            [
                "Los datos indicados no son validos (precios positivos, plazo y volatilidad no negativos).",
                _WARNING,
            ],
            "options_invalid",
        )
    lines = [
        f"{kind.capitalize()} europea, spot {_es(inputs.spot, 2)}, strike {_es(inputs.strike, 2)}, plazo "
        f"{_es(inputs.years)} años (ACT/365; meses = meses/12), tipo {_es(rate[0], 2)} %, dividendo "
        f"{_es(div[0], 2)} %, volatilidad {_es(vol[0], 2)} %.",
        f"Precio teorico por accion: {_es(price)}.",
    ]
    if greeks is None:
        lines.append("Griegas: N/D (no estan definidas con vencimiento inmediato o volatilidad 0).")
    else:
        lines.append(
            f"Delta {_es(greeks.delta)}, gamma {_es(greeks.gamma)}, vega {_es(greeks.vega_per_point)} por punto "
            f"de volatilidad, theta {_es(greeks.theta_per_day)} por dia natural, rho {_es(greeks.rho_per_point)} "
            "por punto de tipo."
        )
    lines.append(_WARNING)
    return _response(lines, "options_education")
