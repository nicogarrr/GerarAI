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
from app.services.options_mc import MAX_CELLS, MAX_STEPS, MCResult, mc_asian, mc_barrier

_ORDER_RE = re.compile(r"(?i)\b(?:compra|comprar|vende|vender|ejecuta|abre|abrir|buy|sell)\b")
_OPTION_RE = re.compile(r"(?i)\b(?:opci[oó]n(?:es)?|calls?|puts?|griegas|greeks|black[\s-]?scholes)\b")
_CALC_RE = re.compile(
    r"(?i)\b(?:precio\s+te[oó]rico|valor\s+te[oó]rico|griegas|greeks|delta|gamma|theta|vega|"
    r"black[\s-]?scholes|calcula\w*|valora\w*|cu[aá]nto\s+vale)\b"
)
_ASIAN_RE = re.compile(r"(?i)\basi[aá]tic\w*|\basian\b")
_BARRIER_RE = re.compile(r"(?i)\bbarrer\w*|\bbarrier\b|\bknock[\s-]?(?:in|out)\b|\b(?:up|down)[\s-]and[\s-](?:in|out)\b")
_UP_RE = re.compile(r"(?i)\bup\b|barrera\s+(?:superior|alta)|\bpor\s+encima\b")
_DOWN_RE = re.compile(r"(?i)\bdown\b|barrera\s+(?:inferior|baja)|\bpor\s+debajo\b")
_KNOCK_IN_RE = re.compile(r"(?i)knock[\s-]?in\b|and[\s-]in\b|\bactivante\b|\bse\s+activa\b")
_KNOCK_OUT_RE = re.compile(r"(?i)knock[\s-]?out\b|and[\s-]out\b|\bdesactivante\b|\bse\s+anula\b|\bse\s+desactiva\b")
_STEPS_RE = re.compile(rf"(?i)\b(?:pasos|steps|observaciones|fixings)\s*(?:de|en|a|=|:)?\s*(\d+)\b(?!\s*[.,]\d)|\b(\d+)\s*(?:pasos|steps|observaciones|fixings)\b")
MC_PATHS = 20_000
MC_SEED = 12345
MC_MAX_STEPS = min(MAX_STEPS, MAX_CELLS // MC_PATHS)  # tope real con los caminos fijos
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


_MC_WARNING = (
    "Aviso: valoracion Monte Carlo educativa, no es un precio de mercado ni una recomendacion. Modelo GBM "
    "neutral al riesgo con dividendo continuo; la monitorizacion es discreta, solo en los pasos indicados."
)


def _steps(question: str) -> list[int]:
    return sorted({int(a or b) for a, b in _STEPS_RE.findall(question)})


def _mc_answer(question, style, kinds, spot, strike, years, rate, div, vol) -> ChatResponse:
    steps = _steps(question)
    level: list[float] = []
    direction = knock = None
    barrier_checks: list[tuple[bool, str]] = []
    if style == "barrier":
        level = _find(question, r"barrera|barrier|nivel\s+de\s+barrera")
        up, down = bool(_UP_RE.search(question)), bool(_DOWN_RE.search(question))
        kin, kout = bool(_KNOCK_IN_RE.search(question)), bool(_KNOCK_OUT_RE.search(question))
        direction = "up" if up and not down else "down" if down and not up else None
        knock = "in" if kin and not kout else "out" if kout and not kin else None
        barrier_checks = [
            (len(level) == 1, "nivel de la barrera (precio)"),
            (direction is not None, "direccion de la barrera (up o down)"),
            (knock is not None, "tipo de barrera (knock-in o knock-out)"),
        ]
    checks = [
        (len(kinds) == 1, "tipo de opcion (call o put)"),
        (len(spot) == 1, _FIELDS[0]),
        (len(strike) == 1, _FIELDS[1]),
        (len(years) == 1, _FIELDS[2]),
        (len(rate) == 1, _FIELDS[3]),
        (len(div) == 1, _FIELDS[4]),
        (len(vol) == 1, _FIELDS[5]),
        *barrier_checks,
        (len(steps) == 1, "numero de pasos de monitorizacion (por ejemplo 12 pasos)"),
    ]
    missing = [name for ok, name in checks if not ok]
    if missing:
        return _response(
            ["Para la valoracion Monte Carlo necesito datos explicitos y no voy a suponer ninguno. Faltan o son "
             "ambiguos:\n- " + "\n- ".join(missing), _MC_WARNING],
            "options_mc_inputs_needed",
        )
    kind = next(iter(kinds))
    try:
        if years[0] <= 0:
            raise ValueError("years")
        inputs = OptionInputs(spot[0], strike[0], years[0], rate[0] / 100, div[0] / 100, vol[0] / 100, kind)
        if style == "asian":
            res: MCResult = mc_asian(inputs, steps=steps[0], paths=MC_PATHS, seed=MC_SEED)
            name = "asiatica aritmetica (promedio discreto)"
        else:
            res = mc_barrier(inputs, barrier=level[0], barrier_type=direction, knock=knock,
                             steps=steps[0], paths=MC_PATHS, seed=MC_SEED)
            name = f"con barrera {direction} knock-{knock} a {_es(level[0], 2)}"
    except ValueError:
        return _response(
            [f"Los datos indicados no son validos para esta valoracion (precios positivos, plazo mayor que 0, "
             f"entre 1 y {MC_MAX_STEPS} pasos, la barrera up por encima del spot y la down por debajo).", _MC_WARNING],
            "options_mc_invalid",
        )
    lines = [
        f"{kind.capitalize()} {name}, spot {_es(inputs.spot, 2)}, strike {_es(inputs.strike, 2)}, plazo "
        f"{_es(inputs.years)} años, tipo {_es(rate[0], 2)} %, dividendo {_es(div[0], 2)} %, volatilidad "
        f"{_es(vol[0], 2)} %, {steps[0]} pasos.",
        f"Valor Monte Carlo por accion: {_es(res.price)} (error estandar {_es(res.std_error)}; intervalo de "
        f"confianza al 95 %: {_es(res.ci_low)} a {_es(res.ci_high)}).",
        f"Simulacion: {res.paths:,} caminos con variables antiteticas y semilla {res.seed} (reproducible)."
        .replace(",", "."),
        res.notice,
        _MC_WARNING,
    ]
    return _response(lines, "options_mc")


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
    asian = bool(_ASIAN_RE.search(question))
    barrier_q = bool(_BARRIER_RE.search(question))
    if asian and barrier_q:
        return _response(
            ["Pides una opcion asiatica y con barrera a la vez: no valoro esa combinacion. Dime cual de las dos "
             "quieres valorar.", _MC_WARNING],
            "options_mc_ambiguous",
        )
    if asian or barrier_q:
        return _mc_answer(question, "asian" if asian else "barrier", kinds, spot, strike, years, rate, div, vol)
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
