"""Guardarraíles de valoración (auditoría 2026-12-14, valoración 5/10).

Tres fallos reales que este módulo cierra en el punto común de salida de
los motores (``apply_publication_blockers``):

1. Probabilidades que al redondear sumaban 101 % (NVDA: 13+64+24). Las
   probabilidades internas suman 1, pero cada una se redondeaba por su
   cuenta al pintarlas. Aquí se normalizan de forma exacta y el reparto
   entero para mostrar usa mayor resto: suma 100 exacto, siempre.
2. Escenario bajista por encima del precio (NVDA bajista +32 %): un
   «bajista» que no cae no es un bajista. No se inventa una caída: se
   declara en ``warnings`` con la cifra, para que quien lee sepa que ni
   el escenario adverso descuenta pérdida frente al precio actual.
3. Valor justo con potencial > +100 % (NVDA 366 $ frente a 125 $,
   +193 %) publicado como cifra firme sin evidencia fuerte que lo
   sostenga. Con evidencia fuerte (confianza alta, ancla trazable del
   motor y sin bloqueos previos) queda como aviso de revisión; sin ella
   bloquea la publicación (``publishable=False``, las cifras siguen
   visibles como orientación, igual que el resto de bloqueos).
   «Ancla trazable» es la entrada que decide el valor en cada motor:
   WACC con fuente calculada (DCF), coste de capital con fuente
   (DDM/FCFE), múltiplo titular con pares declarados (relativos),
   suma de partes con hechos por segmento o NAV publicado (SOTP),
   precio y múltiplo commodity con hecho (commodities), tasa sectorial
   con hecho o coste de equity CAPM calculado desde hechos fechados
   (banco/aseguradora: rf, beta y ERP con su ``fact_id``; REIT: cap
   rate con hecho, nunca el inferido). Antes,
   ``wacc_source=None`` sumaba como fuerte: los motores sin WACC
   (DDM, relativos, SOTP, commodities) pasaban sin ninguna tasa ni
   múltiplo verificable en la traza (re-auditoría 2026-12-14, P0-2).
4. Probabilidades de escenario que no suman ~1 renormalizadas en
   silencio (0,1/0,1/0,1 pasaba a tercios y cambiaba el valor justo
   sin aviso; P0-3). Solo se renormaliza dentro de la tolerancia de
   redondeo; fuera, o con alguna probabilidad fuera de [0, 1], hay
   bloqueo de publicación y aviso con la suma declarada.
5. Valor esperado o escenario base fuera de la banda de revisión
   explícita ⅓x–3x frente al precio (re-auditoría 2026-12-18): una
   plataforma a ~3,1x salía publicable solo con evidencia fuerte, y el
   base extremo quedaba diluido por las probabilidades como simple
   aviso. La evidencia fuerte sostiene el tramo 2x–3x; más allá de 3x
   (o por debajo de ⅓x, simétrico) hace falta una revisión explícita
   registrada para ESA cifra (quién, cuándo y el ratio revisado), y
   sin ella la valoración queda no publicable en el punto común de
   salida, con el mismo bloqueo y motivo para diario, analistas,
   rango, memo y cartera. Fuera de la banda de plausibilidad 0,2x–5x
   también bloquea aquí: antes un publicable a 100x solo llevaba el
   aviso y cada superficie decidía por su cuenta.
6. Margen de seguridad que no sale del valor esperado publicado: el
   margen viajaba calculado por cada motor y nadie lo contrastaba en
   el punto común; un esperado retenido o de otra corrida convivía con
   un margen positivo de la corrida anterior y la tesis enseñaba
   «margen» junto a un esperado que no lo produce. Aquí se recalcula
   ``(esperado - precio) / esperado`` en la misma base comparable y,
   sin esperado publicable, no hay margen.
7. Escenarios que no cuadran entre sí (auditoría 2026-12-16): el
   reparto sumaba 1 pero Σ p·valor no reproducía el esperado
   publicado (probabilidades de otro modelo junto a valores de este,
   el caso UBER 144,16 frente a 160,54 que la tesis ya omitía al
   pintar), o el «bajista» valía más que el base / el «alcista» menos
   que el base. La tesis y la ficha ya escondían esas probabilidades;
   el motor, en cambio, seguía publicando la cifra como firme. Ahora
   el punto común de salida lo bloquea: una sola tabla, cifra a cifra,
   en la base ordinaria y en la cotizada (ADR) si ambas viajan.

Nada de esto cambia el valor calculado: cambia la etiqueta y la
declaración, que es lo que los consumidores (tesis, ficha, snapshot)
tratan como «esto es firme».
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

#: Potencial (valor/precio - 1) por encima del cual la valoración exige
#: revisión: el mercado tendría que estar equivocándose en más de 2x.
EXTREME_UPSIDE_THRESHOLD = 1.0
#: Banda de revisión explícita del ratio valor/precio (esperado y base):
#: dentro, la evidencia fuerte sostiene el tramo extremo 2x–3x como
#: aviso; fuera (más de 3x o menos de ⅓x) ni la evidencia fuerte basta:
#: hace falta una revisión explícita registrada para esa cifra o la
#: valoración queda no publicable. Simétrica en escala logarítmica.
EXPLICIT_REVIEW_RATIO_BAND = (1.0 / 3.0, 3.0)
#: Banda de plausibilidad histórica 0,2x–5x (porcentajes y cuarentena
#: del orientativo): fuera de ella también bloquea, con el mismo código,
#: porque es un subconjunto de «fuera de la banda de revisión».
PLAUSIBILITY_RATIO_BAND = (0.2, 5.0)
#: Bloqueo único de banda: el mismo código y motivo en motor, lectura
#: canónica y superficies (diario/analistas/rango/memo/cartera).
PLAUSIBILITY_REVIEW_BLOCKER = "plausibility_explicit_review_required"
#: Confianza de evidencia mínima para sostener un potencial extremo sin
#: bloquear. La confianza la calcula cada motor desde sus fuentes
#: (``trace.evidence_confidence``); sin ese dato no hay evidencia fuerte.
STRONG_EVIDENCE_CONFIDENCE = 0.75
#: Tolerancia de renormalización de probabilidades: la suma declarada
#: debe estar en [1 - tol, 1 + tol]. 0,05 cubre el redondeo a dos
#: decimales o a porcentajes enteros (error máximo ~0,015) con margen,
#: y aun así rechaza repartos que no son un reparto (0,3 o 1,4): esos
#: no se «arreglan» renormalizando, se bloquean. Es más laxa que el
#: ±0,01 de los escenarios declarados en datos
#: (``scenario_engine.PROBABILITY_TOLERANCE``) porque aquí también
#: llegan pesos derivados y redondeados por otros motores.
PROBABILITY_SUM_TOLERANCE = 0.05

SCENARIO_KEYS = ("bear", "base", "bull")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def ratio_outside_band(ratio: float | None, band: tuple[float, float]) -> bool:
    """Ratio finito positivo fuera de ``band`` (borde incluido = dentro)."""
    if ratio is None or not math.isfinite(ratio) or ratio <= 0:
        return False
    low, high = band
    return ratio < low * (1 - 1e-9) or ratio > high * (1 + 1e-9)


def explicit_review_approved(
    payload: Mapping[str, Any] | None, ratios: Iterable[float | None]
) -> dict[str, Any] | None:
    """Revisión explícita registrada para ESTAS cifras, o ``None``.

    Fail closed, como el ancla CAPM: la etiqueta sola no basta. Exige
    ``explicit_review`` (en el resultado o en su traza) con
    ``status="approved"``, quién revisó, fecha ISO no futura y el
    ``ratio_to_price`` revisado cuadrando (±5 %, el precio se mueve)
    con CADA ratio que dispara la banda: una revisión de otra corrida
    a 3,1x no desbloquea la de hoy a 6x, ni la del esperado desbloquea
    un base distinto también fuera de banda.
    """
    if not isinstance(payload, Mapping):
        return None
    review = payload.get("explicit_review")
    if not isinstance(review, Mapping):
        trace = payload.get("trace")
        review = trace.get("explicit_review") if isinstance(trace, Mapping) else None
    if not isinstance(review, Mapping):
        return None
    if str(review.get("status") or "").strip().lower() not in ("approved", "aprobada"):
        return None
    reviewer = str(review.get("reviewer") or "").strip()
    if not reviewer:
        return None
    reviewed_at = str(review.get("reviewed_at") or "").strip()
    try:
        from datetime import date

        reviewed_date = date.fromisoformat(reviewed_at[:10])
    except ValueError:
        return None
    if reviewed_date > date.today():
        return None
    reviewed_ratio = _finite(review.get("ratio_to_price"))
    if reviewed_ratio is None or reviewed_ratio <= 0:
        return None
    for ratio in ratios:
        if ratio is None:
            continue
        if abs(reviewed_ratio - ratio) > max(abs(ratio) * 0.05, 1e-9):
            return None
    return {
        "reviewer": reviewer,
        "reviewed_at": reviewed_date.isoformat(),
        "ratio_to_price": reviewed_ratio,
    }


def probability_sum_issue(
    values: Iterable[Any],
    *,
    tolerance: float = PROBABILITY_SUM_TOLERANCE,
) -> str | None:
    """Única validación de «las probabilidades suman 1» del motor.

    La usan el ponderado por escenarios, los guardarraíles de publicación
    y la TIR ponderada del accionista: antes cada sitio tenía su criterio
    (la TIR ni siquiera validaba: un reparto que sumaba 0,3 devolvía una
    TIR ponderada escalada en silencio). Cada probabilidad debe ser finita
    y estar en [0, 1]; la suma, en 1 ± ``tolerance`` (solo redondeo).
    Devuelve el motivo o ``None`` si el reparto es utilizable.
    """
    probs = list(values)
    if not probs:
        return "sin probabilidades de escenario"
    for value in probs:
        number = _finite(value)
        if number is None or not 0.0 <= number <= 1.0:
            return f"probabilidades fuera de [0, 1]: {value!r}"
    total = sum(float(value) for value in probs)
    if abs(total - 1.0) > tolerance:
        return (
            f"las probabilidades suman {total:.4g}, no 1 "
            f"(±{tolerance:g} de tolerancia de redondeo)"
        )
    return None


def scenario_probabilities_issue(
    probabilities: Mapping[str, Any] | None,
) -> str | None:
    """Motivo por el que un reparto declarado no es utilizable, o ``None``.

    ``None`` también si no hay reparto declarado (``probabilities`` no es
    un mapping o no trae ninguna clave): no declarar probabilidades no es
    declararlas mal. Si trae alguna, deben estar las tres, cada una en
    [0, 1] y sumando 1 dentro de ``PROBABILITY_SUM_TOLERANCE``.
    """
    if not isinstance(probabilities, Mapping):
        return None
    if not any(key in probabilities for key in SCENARIO_KEYS):
        return None
    raw = {key: _finite(probabilities.get(key)) for key in SCENARIO_KEYS}
    missing = [key for key in SCENARIO_KEYS if raw[key] is None]
    if missing:
        return f"faltan probabilidades de escenario: {', '.join(missing)}"
    out_of_range = [
        key for key in SCENARIO_KEYS if not 0.0 <= (raw[key] or 0.0) <= 1.0
    ]
    if out_of_range:
        detail = ", ".join(f"{key}={raw[key]:.4g}" for key in out_of_range)
        return f"probabilidades fuera de [0, 1]: {detail}"
    return probability_sum_issue(raw[key] for key in SCENARIO_KEYS)


def normalize_probabilities(
    probabilities: Mapping[str, Any] | None,
) -> dict[str, float] | None:
    """Probabilidades bear/base/bull que suman exactamente 1.

    Devuelve ``None`` si el reparto no es utilizable (ver
    ``scenario_probabilities_issue``): incompleto, con alguna fuera de
    [0, 1] o sumando lejos de 1. Renormalizar un 0,1/0,1/0,1 a tercios
    cambiaba el valor justo en silencio; solo se renormaliza el
    redondeo. El ajuste va a la probabilidad mayor, así la suma en coma
    flotante es 1.0 y no 0.9999999999.
    """
    if scenario_probabilities_issue(probabilities) is not None:
        return None
    if not isinstance(probabilities, Mapping):
        return None
    raw = {key: _finite(probabilities.get(key)) for key in SCENARIO_KEYS}
    if any(value is None for value in raw.values()):
        return None
    total = sum(value for value in raw.values() if value is not None)
    if total <= 0:
        return None
    normalized = {key: (raw[key] or 0.0) / total for key in SCENARIO_KEYS}
    largest = max(SCENARIO_KEYS, key=lambda key: normalized[key])
    normalized[largest] = 1.0 - sum(
        normalized[key] for key in SCENARIO_KEYS if key != largest
    )
    return normalized


def display_probabilities_percent(
    probabilities: Mapping[str, Any] | None,
) -> dict[str, int] | None:
    """Enteros de porcentaje para mostrar que suman 100 exacto.

    Mayor resto: suelo de cada porcentaje y los puntos que faltan van a
    los restos más grandes (empate: la probabilidad mayor primero, y en
    último término el orden bear/base/bull). 12,5/63,5/24 se muestra
    12/64/24, nunca 13/64/24.
    """
    normalized = normalize_probabilities(probabilities)
    if normalized is None:
        return None
    exact = {key: normalized[key] * 100.0 for key in SCENARIO_KEYS}
    shown = {key: math.floor(exact[key]) for key in SCENARIO_KEYS}
    missing = 100 - sum(shown.values())
    order = sorted(
        SCENARIO_KEYS,
        key=lambda key: (
            -(exact[key] - shown[key]),
            -normalized[key],
            SCENARIO_KEYS.index(key),
        ),
    )
    for key in order[:missing]:
        shown[key] += 1
    return shown


def _pct_es(value: float) -> str:
    return f"{value * 100:+.0f} %".replace("-", "−")


def _scenario_probabilities(result: Mapping[str, Any]) -> dict[str, Any] | None:
    direct = result.get("scenario_probabilities")
    if isinstance(direct, Mapping) and any(
        _finite(direct.get(key)) is not None for key in SCENARIO_KEYS
    ):
        return dict(direct)
    trace = result.get("trace")
    if isinstance(trace, Mapping):
        reconciliation = trace.get("reconciliation")
        if isinstance(reconciliation, Mapping):
            probs = reconciliation.get("scenario_probabilities")
            if isinstance(probs, Mapping):
                return dict(probs)
        declared = trace.get("probabilities")
        if isinstance(declared, Mapping) and any(
            _finite(declared.get(key)) is not None for key in SCENARIO_KEYS
        ):
            return dict(declared)
        scenarios = trace.get("scenarios")
        if isinstance(scenarios, Mapping):
            probs: dict[str, Any] = {}
            for key in SCENARIO_KEYS:
                entry = scenarios.get(key)
                if isinstance(entry, Mapping):
                    definition = entry.get("definition")
                    if isinstance(definition, Mapping):
                        probs[key] = definition.get("probability")
                    elif _finite(entry.get("probability")) is not None:
                        probs[key] = entry.get("probability")
            if any(_finite(probs.get(key)) is not None for key in SCENARIO_KEYS):
                return probs
    return None


def _price_and_values(
    result: Mapping[str, Any],
) -> tuple[float | None, dict[str, float | None]]:
    """Precio y valores en la MISMA base por acción.

    El precio comparable de la traza (base ordinaria) manda sobre los
    valores ordinarios; sin él, los valores listados contra el precio de
    mercado. Mezclar bases (valor ordinario contra precio ADR) fabricaba
    potenciales falsos, así que nunca se cruzan.
    """
    trace = result.get("trace") if isinstance(result.get("trace"), Mapping) else {}
    comparable = _finite((trace or {}).get("comparable_price"))
    if comparable is not None and comparable > 0:
        return comparable, {
            key: _finite(result.get(f"{key}_value"))
            for key in (*SCENARIO_KEYS, "expected")
        }
    listed = result.get("listed_share_values")
    current = _finite(result.get("current_price"))
    if isinstance(listed, Mapping) and current is not None and current > 0:
        return current, {key: _finite(listed.get(key)) for key in (*SCENARIO_KEYS, "expected")}
    if current is not None and current > 0 and not result.get("adr_ratio"):
        return current, {
            key: _finite(result.get(f"{key}_value"))
            for key in (*SCENARIO_KEYS, "expected")
        }
    return None, dict.fromkeys((*SCENARIO_KEYS, "expected"))


#: Motores cuyo valor lo decide una tasa de descuento WACC.
_WACC_ENGINES = frozenset(
    {"standard_dcf", "pre_revenue", "scenario", "dcf", "fcff", "nd_capital_markets"}
)
#: Motores cuyo valor lo decide el coste de capital (Ke).
_COST_OF_EQUITY_ENGINES = frozenset({"ddm", "fcfe"})
#: Fuentes de Ke que el propio motor DDM/FCFE declara trazables
#: (``ddm_fcfe.SOURCED_COST_OF_EQUITY``).
_SOURCED_COST_OF_EQUITY = frozenset({"financial_facts", "capm_traceable"})


#: Fuentes de WACC que sostienen publicación: métrica calculada fechada,
#: input inferido documentado (base + URLs, validado al guardarse y al
#: leerse) o input declarado por analista con fuente. El supuesto por
#: tags (``tag_default``) no es ninguna de las tres: sin dato real detrás
#: no hay ancla, y el potencial extremo sigue bloqueado.
PUBLISHABLE_WACC_SOURCES = frozenset(
    {"calculated_metric", "inferred_input", "declared_input"}
)


def _wacc_anchor(trace: Mapping[str, Any]) -> str | None:
    wacc = _finite(trace.get("wacc"))
    source = trace.get("wacc_source")
    if wacc is not None and wacc > 0 and source in PUBLISHABLE_WACC_SOURCES:
        return f"wacc_{source}"
    return None


def _cost_of_equity_anchor(trace: Mapping[str, Any]) -> str | None:
    assumptions = trace.get("assumptions")
    assumptions = assumptions if isinstance(assumptions, Mapping) else {}
    ke = _finite(assumptions.get("cost_of_equity"))
    if ke is None:
        ke = _finite(trace.get("cost_of_equity"))
    source = assumptions.get("cost_of_equity_source") or trace.get(
        "cost_of_equity_source"
    )
    if ke is not None and ke > 0 and source in _SOURCED_COST_OF_EQUITY:
        return "cost_of_equity_sourced"
    return None


def _relative_anchor(result: Mapping[str, Any], trace: Mapping[str, Any]) -> str | None:
    """Múltiplo titular + pares con fuente declarada, en la traza."""
    if not str(trace.get("headline_multiple") or "").strip():
        return None
    peer_set = trace.get("peer_set")
    if not isinstance(peer_set, Mapping) or not (
        peer_set.get("basis") or peer_set.get("method")
    ):
        return None
    if trace.get("peers_without_declared_source") != []:
        return None
    minimum = _finite(trace.get("peer_set_minimum")) or 5.0
    size = _finite(trace.get("peer_set_size"))
    if size is None or size < minimum:
        return None
    relative = result.get("relative")
    median = (
        _finite(relative.get("peer_median")) if isinstance(relative, Mapping) else None
    )
    if median is None:
        for block in trace.get("peer_multiples") or []:
            if isinstance(block, Mapping) and block.get("multiple") == trace.get(
                "headline_multiple"
            ):
                stats = block.get("peer_stats")
                if isinstance(stats, Mapping):
                    median = _finite(stats.get("median"))
    if median is None or median <= 0:
        return None
    return "peer_multiple_declared"


def _sotp_anchor(trace: Mapping[str, Any]) -> str | None:
    """Suma de partes con hecho por segmento, o NAV publicado con hecho."""
    discount_source = trace.get("holding_discount_source")
    fact_ids = trace.get("fact_ids")
    fact_ids = fact_ids if isinstance(fact_ids, Mapping) else {}
    segments = trace.get("segments_valued")
    if isinstance(segments, list) and segments:
        if trace.get("missing_optional_segments"):
            return None
        if discount_source not in ("financial_facts", "methodology"):
            return None
        for name in segments:
            if fact_ids.get(f"segment_{name}_operating_metric") is None:
                return None
            if fact_ids.get(f"segment_{name}_valuation_multiple") is None:
                return None
        return "sotp_segments_sourced"
    nav = trace.get("reported_nav")
    if isinstance(nav, Mapping):
        nav_per_share = _finite(nav.get("nav_per_share"))
        if (
            nav_per_share is not None
            and nav_per_share > 0
            and fact_ids.get("total_equity") is not None
            and fact_ids.get("shares_diluted") is not None
            and discount_source
            in ("financial_facts", "methodology", "none_reported_nav_at_par")
        ):
            return "reported_nav_sourced"
    return None


def _commodity_anchor(trace: Mapping[str, Any]) -> str | None:
    """Precio commodity y múltiplo con hecho y periodo en la traza."""
    metrics = trace.get("commodity_input_metrics")
    if not isinstance(metrics, Mapping):
        return None
    fact_ids = trace.get("fact_ids")
    fact_ids = fact_ids if isinstance(fact_ids, Mapping) else {}
    periods = trace.get("periods")
    periods = periods if isinstance(periods, Mapping) else {}
    for role in ("price", "earnings_multiple"):
        metric = metrics.get(role)
        if not metric or fact_ids.get(metric) is None or not periods.get(metric):
            return None
    return "commodity_price_multiple_sourced"


#: Piezas mínimas de un CAPM trazable: sin las tres no hay tasa, hay
#: una etiqueta. La prima país es opcional en el motor sectorial.
_CAPM_REQUIRED_PIECES = ("risk_free_rate", "beta", "equity_risk_premium")


def _capm_anchor(result: Mapping[str, Any], trace: Mapping[str, Any]) -> str | None:
    """Ke calculado por CAPM desde hechos, con las piezas en la traza.

    El motor sectorial no guarda un hecho ``cost_of_equity`` cuando lo
    calcula: viaja como input estimado (``calculated_capm``) cuya ficha
    lista rf/beta/ERP (y prima país si entra) con su ``fact_id``. Exigir
    solo ``fact_ids["cost_of_equity"]`` hacía imposible la evidencia
    fuerte en banco/aseguradora aunque la tasa fuese trazable pieza a
    pieza. Fail closed: etiqueta sin piezas, pieza sin ``fact_id`` o
    valor que no cuadra con el supuesto usado no es ancla.
    """
    assumptions = trace.get("assumptions")
    assumptions = assumptions if isinstance(assumptions, Mapping) else {}
    ke = _finite(assumptions.get("cost_of_equity"))
    if ke is None or ke <= 0:
        return None
    if assumptions.get("cost_of_equity_source") != "calculated_capm":
        return None
    estimated = trace.get("estimated_inputs")
    if not isinstance(estimated, list):
        estimated = result.get("estimated_inputs")
    if not isinstance(estimated, list):
        return None
    for item in estimated:
        if not isinstance(item, Mapping) or item.get("metric") != "cost_of_equity":
            continue
        value = _finite(item.get("value"))
        if value is None or abs(value - ke) > max(1e-12, abs(ke) * 1e-9):
            continue
        sources = item.get("sources")
        if not isinstance(sources, list):
            continue
        pieces: dict[str, Any] = {}
        for source in sources:
            if not isinstance(source, Mapping):
                continue
            label = str(source.get("source") or "")
            for piece in _CAPM_REQUIRED_PIECES:
                if label == piece or label.startswith(f"{piece} ("):
                    pieces[piece] = source.get("fact_id")
        if all(
            isinstance(pieces.get(piece), int)
            and not isinstance(pieces.get(piece), bool)
            for piece in _CAPM_REQUIRED_PIECES
        ):
            return "cost_of_equity_capm_traceable"
    return None


def _sector_anchor(
    engine: str, result: Mapping[str, Any], trace: Mapping[str, Any]
) -> str | None:
    """Bancos/aseguradoras/REIT: la tasa (Ke o cap rate) trazable.

    Ke con hecho o calculado por CAPM desde hechos; cap rate solo con
    hecho (el inferido ya bloquea como ``inferred_sector_input`` y no
    se convierte en ancla por llevar URLs).
    """
    fact_ids = trace.get("fact_ids")
    fact_ids = fact_ids if isinstance(fact_ids, Mapping) else {}
    if engine in ("bank", "insurer"):
        if fact_ids.get("cost_of_equity") is not None:
            return "cost_of_equity_fact"
        return _capm_anchor(result, trace)
    if engine == "reit" and (
        fact_ids.get("cap_rate") is not None
        or fact_ids.get("capitalization_rate") is not None
    ):
        return "cap_rate_fact"
    return None


def _traceable_anchor(
    result: Mapping[str, Any], trace: Mapping[str, Any]
) -> tuple[str, str | None]:
    """(motor, ancla trazable o ``None``) según el motor que valoró.

    Sin ancla no hay evidencia fuerte, sea cual sea la confianza: un
    ``wacc_source=None`` (motor sin WACC, o DCF sin fuente) nunca suma
    como fuerte. Motor desconocido: solo valen las anclas genéricas de
    tasa con fuente (WACC calculado o Ke con fuente).
    """
    engine = str(trace.get("engine") or result.get("engine") or "").strip().lower()
    if engine in _WACC_ENGINES:
        return engine, _wacc_anchor(trace)
    if engine in _COST_OF_EQUITY_ENGINES:
        return engine, _cost_of_equity_anchor(trace)
    if engine == "relative":
        return engine, _relative_anchor(result, trace)
    if engine in ("sotp", "holding_company"):
        return engine, _sotp_anchor(trace)
    if engine == "commodity":
        return engine, _commodity_anchor(trace)
    if engine in ("bank", "insurer", "reit"):
        return engine, _sector_anchor(engine, result, trace)
    return engine, _wacc_anchor(trace) or _cost_of_equity_anchor(trace)


def _strong_evidence(result: Mapping[str, Any]) -> tuple[bool, dict[str, Any]]:
    trace = result.get("trace") if isinstance(result.get("trace"), Mapping) else {}
    trace = trace or {}
    confidence = _finite(trace.get("evidence_confidence"))
    engine, anchor = _traceable_anchor(result, trace)
    blockers = [
        str(item)
        for item in (result.get("publication_blockers") or [])
        if str(item).strip() and str(item) != "extreme_upside_without_strong_evidence"
    ]
    strong = (
        confidence is not None
        and confidence >= STRONG_EVIDENCE_CONFIDENCE
        and not blockers
        and anchor is not None
    )
    return strong, {
        "evidence_confidence": confidence,
        "engine": engine or None,
        "traceable_anchor": anchor,
        "wacc_source": trace.get("wacc_source"),
        "prior_blockers": blockers,
    }


def _expected_withheld(result: Mapping[str, Any]) -> float | None:
    """Valor esperado bruto retenido por no positivo, si consta.

    Auditoría 15-dic-2026: un ponderado negativo se retuvo
    como N/D y aun así el escenario base se usó como valor justo. El
    bruto viaja en ``trace.expected_value_raw`` (o en la nota de
    escenario «expected»); sin ese dato no se infiere retención.
    """
    trace = result.get("trace")
    candidates = [result.get("expected_value_raw")]
    if isinstance(trace, Mapping):
        candidates.append(trace.get("expected_value_raw"))
    for candidate in candidates:
        value = _finite(candidate)
        if value is not None and value <= 0:
            return value
    notes = result.get("scenario_notes")
    if isinstance(trace, Mapping) and not isinstance(notes, Mapping):
        notes = trace.get("scenario_notes")
    if isinstance(notes, Mapping) and notes.get("expected"):
        # Nota sin bruto: retención declarada, magnitud desconocida.
        return 0.0
    return None


def _explicit_growth_vs_wacc(result: Mapping[str, Any]) -> tuple[float, float] | None:
    """(crecimiento explícito, WACC) si el primero supera al segundo.

    Crecer al 33,9 % con un WACC menor no es imposible en la fase
    explícita, pero sin freno declarado el valor lo decide la
    perpetuidad: se declara, no se recorta en silencio.
    """
    trace = result.get("trace")
    growth = _finite(result.get("revenue_growth"))
    wacc = _finite(result.get("wacc"))
    if isinstance(trace, Mapping):
        if growth is None:
            growth = _finite(trace.get("revenue_growth"))
        semantics = trace.get("growth_semantics")
        if growth is None and isinstance(semantics, Mapping):
            growth = _finite(semantics.get("applied_stage1_revenue_growth"))
        if wacc is None:
            wacc = _finite(trace.get("wacc"))
    if growth is None or wacc is None or growth <= wacc:
        return None
    return growth, wacc


#: Tolerancia de cuadre Σ p·valor frente al esperado publicado: la misma
#: del estándar profesional y de ``probabilities_foot_to_expected``
#: (1 % relativo, suelo de 0,05 por acción por redondeo a céntimos).
EXPECTED_FOOTING_TOLERANCE = 0.01


def _scenario_integrity_issue(
    result: Mapping[str, Any],
    probabilities: Mapping[str, float] | None,
) -> dict[str, Any] | None:
    """Escenarios que no cuadran entre sí, o ``None`` si la tabla es firme.

    Dos comprobaciones generales (ningún motor, ningún ticker) sobre cada
    base completa que viaje en el resultado —ordinaria
    (``bear/base/bull/expected_value``) y cotizada
    (``listed_share_values``, el ADR)— porque la ficha pinta la cotizada
    y la tesis persiste la ordinaria: si una cuadra y la otra no, hay dos
    versiones del valor justo conviviendo.

    - Orden: bajista <= base <= alcista. Un «bajista» por encima del base
      es una etiqueta falsa aunque el ponderado cuadre.
    - Cuadre: con probabilidades utilizables, Σ p·valor reproduce el
      esperado publicado dentro de ``EXPECTED_FOOTING_TOLERANCE``. El
      esperado oficial ES el ponderado (regla declarada de la
      reconciliación); si no cuadra, las probabilidades o los valores
      son de otra corrida/modelo y no se publican como una sola tabla.

    El orden se juzga por pares presentes: un N/D retenido no absuelve un
    bajista por encima del base (o un alcista por debajo) que sí se
    publica. El esperado tampoco puede quedar fuera del rango presente:
    un ponderado (o una mediana declarada) de la misma tabla cae entre el
    bajista y el alcista publicados; fuera de ahí es de otra corrida, de
    otra escala de clase/ADR o de otro modelo. Solo se juzga contra los
    extremos presentes (contra el base no: con el bajista retenido en
    negativo el esperado legítimo queda bajo el base). El cuadre sí exige
    las tres cifras. Sin probabilidades
    utilizables solo se juzga el orden: el cuadre ya
    lo bloquea ``scenario_probabilities_invalid`` y un esperado que es
    mediana declarada (respaldo sectorial) no lleva probabilidades.
    """
    bases: list[tuple[str, dict[str, float | None]]] = [
        (
            "ordinaria",
            {
                **{key: _finite(result.get(f"{key}_value")) for key in SCENARIO_KEYS},
                "expected": _finite(result.get("expected_value")),
            },
        )
    ]
    listed = result.get("listed_share_values")
    if isinstance(listed, Mapping):
        bases.append(
            (
                "cotizada",
                {key: _finite(listed.get(key)) for key in (*SCENARIO_KEYS, "expected")},
            )
        )
    for basis, values in bases:
        bear, base, bull = (values[key] for key in SCENARIO_KEYS)
        # Inversión real por pares presentes, no redondeo a céntimos entre
        # bases escaladas. Antes un solo N/D saltaba el juicio entero y un
        # bajista > base (alcista N/D) se publicaba como firme.
        inverted = any(
            low is not None and high is not None
            and low > high + max(0.01, abs(high) * 0.001)
            for low, high in ((bear, base), (base, bull), (bear, bull))
        )
        if inverted:
            return {
                "code": "scenario_order_inverted",
                "basis": basis,
                "bear": bear,
                "base": base,
                "bull": bull,
            }
        expected = values["expected"]
        if expected is not None and (
            (bear is not None and expected < bear - max(0.01, abs(bear) * 0.001))
            or (bull is not None and expected > bull + max(0.01, abs(bull) * 0.001))
        ):
            return {
                "code": "scenario_order_inverted",
                "basis": basis,
                "bear": bear,
                "base": base,
                "bull": bull,
                "expected": expected,
            }
        if probabilities is None or expected is None:
            continue
        if bear is None or base is None or bull is None:
            continue
        weighted = sum(probabilities[key] * (values[key] or 0.0) for key in SCENARIO_KEYS)
        if abs(weighted - expected) > max(
            abs(expected) * EXPECTED_FOOTING_TOLERANCE, 0.05
        ):
            return {
                "code": "scenario_probabilities_do_not_foot",
                "basis": basis,
                "weighted": weighted,
                "expected": expected,
            }
    return None


def valuation_guardrails(result: Mapping[str, Any]) -> dict[str, Any]:
    """Diagnóstico de guardarraíles de un resultado de motor. No muta."""
    price, values = _price_and_values(result)
    expected = values.get("expected")
    bear = values.get("bear")
    upside = (
        expected / price - 1.0
        if price is not None and expected is not None and expected > 0
        else None
    )
    bear_vs_price = (
        bear / price - 1.0 if price is not None and bear is not None and bear > 0 else None
    )
    raw_probabilities = _scenario_probabilities(result)
    probabilities = normalize_probabilities(raw_probabilities)
    probabilities_issue = scenario_probabilities_issue(raw_probabilities)
    strong, evidence = _strong_evidence(result)
    integrity_issue = _scenario_integrity_issue(result, probabilities)
    if integrity_issue:
        # Una tabla que no cuadra consigo misma tampoco sostiene un
        # potencial extremo como evidencia fuerte.
        strong = False
        evidence = {**evidence, "scenario_integrity_issue": integrity_issue}
    if probabilities_issue:
        # Un reparto inválido contamina el ponderado: tampoco sostiene
        # un potencial extremo (y así la segunda pasada es idempotente).
        strong = False
        evidence = {**evidence, "scenario_probabilities_issue": probabilities_issue}
    extreme = upside is not None and upside > EXTREME_UPSIDE_THRESHOLD
    base = values.get("base")
    bull = values.get("bull")
    base_vs_price = (
        base / price - 1.0
        if price is not None and base is not None and base > 0
        else None
    )
    bull_vs_price = (
        bull / price - 1.0
        if price is not None and bull is not None and bull > 0
        else None
    )
    # Banda de revisión explícita sobre las dos cifras centrales que se
    # publican como decisión: el esperado (valor justo oficial) y el
    # base (escenario central). El alcista/bajista pueden salir de la
    # banda: son los extremos declarados, no la cifra de decisión. Un
    # base a 4x diluido por las probabilidades hasta un esperado a 2,5x
    # tampoco publica: esperado y base deben ser coherentes entre sí y
    # con el precio, no uno firme y el otro imposible.
    expected_ratio = (
        expected / price
        if price is not None and expected is not None and expected > 0
        else None
    )
    base_ratio = (
        base / price if price is not None and base is not None and base > 0 else None
    )
    review_figures = [
        (name, ratio)
        for name, ratio in (("esperado", expected_ratio), ("base", base_ratio))
        if ratio_outside_band(ratio, EXPLICIT_REVIEW_RATIO_BAND)
    ]
    approved_review = (
        explicit_review_approved(result, [ratio for _name, ratio in review_figures])
        if review_figures
        else None
    )
    guard: dict[str, Any] = {
        "price_basis_value": price,
        "upside": upside,
        "bear_vs_price": bear_vs_price,
        "bear_above_price": bear_vs_price is not None and bear_vs_price > 0,
        "base_vs_price": base_vs_price,
        "bull_vs_price": bull_vs_price,
        # Base extremo diluido por las probabilidades: el ponderado no
        # dispara el guardarraíl de potencial extremo, pero el escenario
        # central ya implica más del doble del precio.
        "base_extreme_upside_diluted": bool(
            base_vs_price is not None
            and base_vs_price > EXTREME_UPSIDE_THRESHOLD
            and not extreme
        ),
        "extreme_upside": extreme,
        "extreme_upside_threshold": EXTREME_UPSIDE_THRESHOLD,
        "strong_evidence": strong,
        "evidence": evidence,
        "scenario_probabilities": probabilities,
        "scenario_probabilities_issue": probabilities_issue,
        "scenario_probabilities_display_percent": display_probabilities_percent(
            probabilities
        ),
        "expected_withheld_non_positive": _expected_withheld(result),
        "explicit_growth_above_wacc": (
            {"growth": pair[0], "wacc": pair[1]}
            if (pair := _explicit_growth_vs_wacc(result)) is not None
            else None
        ),
    }
    if integrity_issue:
        # Solo cuando dispara: una tabla que cuadra no cambia de forma
        # (los dorados de motor quedan intactos) y el diagnóstico viaja
        # con las cifras que no cuadran, no como un None más.
        guard["scenario_integrity_issue"] = integrity_issue
    # Margen contra el esperado de ESTA tabla: si el almacenado no sale
    # de (esperado-precio)/esperado (o hay margen sin esperado), viaja el
    # recalculado y apply lo sustituye declarando el aviso.
    stored_margin = _finite(result.get("margin_of_safety"))
    if expected is not None and expected > 0 and price is not None and price > 0:
        from app.valuation.margin_convention import guarded_margin_of_safety

        recomputed_margin, _margin_reason = guarded_margin_of_safety(expected, price)
        if stored_margin is not None and (
            recomputed_margin is None
            or abs(stored_margin - recomputed_margin) > 0.005
        ):
            guard["margin_of_safety_issue"] = {
                "stored": stored_margin,
                "recomputed": recomputed_margin,
                "expected_value": expected,
                "price_basis_value": price,
            }
    elif stored_margin is not None and _finite(result.get("expected_value")) is None:
        guard["margin_of_safety_issue"] = {
            "stored": stored_margin,
            "recomputed": None,
            "expected_value": None,
            "price_basis_value": price,
        }
    if review_figures:
        # Solo cuando dispara, por la misma razón de forma/dorados. La
        # banda y los ratios viajan en el diagnóstico para que diario,
        # analistas, rango, memo y cartera lean el mismo motivo sin
        # recalcular cada uno su banda.
        guard["plausibility_review"] = {
            "band": list(EXPLICIT_REVIEW_RATIO_BAND),
            "plausibility_band": list(PLAUSIBILITY_RATIO_BAND),
            "figures": [
                {"figure": name, "ratio_to_price": ratio}
                for name, ratio in review_figures
            ],
            "explicit_review_required": approved_review is None,
            "explicit_review": approved_review,
        }
    return guard


def apply_valuation_guardrails(result: dict[str, Any]) -> dict[str, Any]:
    """Aplica los guardarraíles sobre el resultado (idempotente).

    Deja el diagnóstico en ``result["guardrails"]`` y en la traza, añade
    los avisos declarados a ``warnings`` sin duplicar por código y los
    bloqueos que toquen a ``publication_blockers`` (quien los convierte
    en ``publishable=False`` es ``apply_publication_blockers``, el
    llamador): potencial extremo sin evidencia fuerte
    (``extreme_upside_without_strong_evidence``) y probabilidades de
    escenario no utilizables (``scenario_probabilities_invalid``).
    """
    if not isinstance(result, dict):
        return result
    guard = valuation_guardrails(result)
    # Sin valor esperado no hay valoración que guardar, salvo que el
    # bajista quede por encima del precio: eso se declara aunque el
    # esperado sea N/D, porque el rango sigue sin acotar la pérdida.
    # El resto de resultados insufficient_data no se ensucia.
    if (
        _finite(result.get("expected_value")) is None
        and not guard["bear_above_price"]
        and guard["expected_withheld_non_positive"] is None
        and guard["explicit_growth_above_wacc"] is None
        and not guard.get("scenario_integrity_issue")
        and not guard.get("plausibility_review")
        and not guard.get("margin_of_safety_issue")
    ):
        return result
    result["guardrails"] = guard
    trace = result.get("trace")
    if isinstance(trace, dict):
        trace["guardrails"] = guard
        # Probabilidades normalizadas también donde las lee la
        # reconciliación: la suma que se muestra es la que se pondera.
        reconciliation = trace.get("reconciliation")
        if isinstance(reconciliation, dict) and guard["scenario_probabilities"]:
            reconciliation["scenario_probabilities"] = guard["scenario_probabilities"]
            reconciliation["scenario_probabilities_display_percent"] = guard[
                "scenario_probabilities_display_percent"
            ]
    if guard["scenario_probabilities"]:
        result["scenario_probabilities"] = guard["scenario_probabilities"]
        result["scenario_probabilities_display_percent"] = guard[
            "scenario_probabilities_display_percent"
        ]

    warnings = result.get("warnings")
    if not isinstance(warnings, list):
        warnings = []
        result["warnings"] = warnings
    codes = {
        str(item.get("code"))
        for item in warnings
        if isinstance(item, Mapping) and item.get("code")
    }

    def warn(code: str, detail: str) -> None:
        if code not in codes:
            warnings.append({"code": code, "detail": detail})
            codes.add(code)

    def block(code: str) -> None:
        blockers = result.get("publication_blockers")
        if not isinstance(blockers, list):
            blockers = []
            result["publication_blockers"] = blockers
        if code not in blockers:
            blockers.append(code)

    if guard["scenario_probabilities_issue"]:
        warn(
            "scenario_probabilities_invalid",
            "Las probabilidades de escenario declaradas no son un reparto "
            f"válido ({guard['scenario_probabilities_issue']}): no se "
            "renormalizan en silencio porque eso cambiaría el valor justo "
            "sin declararlo; la valoración se muestra como orientación en "
            "revisión, no como valoración firme.",
        )
        block("scenario_probabilities_invalid")

    integrity_issue = guard.get("scenario_integrity_issue")
    if integrity_issue:
        if integrity_issue["code"] == "scenario_order_inverted":
            def _shown(value: Any) -> str:
                return f"{value:.2f}" if isinstance(value, (int, float)) else "N/D"

            expected_outside = integrity_issue.get("expected")
            if expected_outside is not None:
                detail = (
                    "El valor esperado no cae dentro del rango de escenarios "
                    f"en la base {integrity_issue['basis']}: esperado "
                    f"{_shown(expected_outside)}, bajista "
                    f"{_shown(integrity_issue['bear'])}, base "
                    f"{_shown(integrity_issue['base'])}, alcista "
                    f"{_shown(integrity_issue['bull'])} por acción. Un ponderado "
                    "de la misma tabla cae entre el bajista y el alcista; "
                    "fuera de ahí el esperado es de otra corrida, escala o "
                    "modelo: se muestra como orientación en revisión, no "
                    "como valoración firme, hasta recalcular los escenarios."
                )
            else:
                detail = (
                    "Los escenarios no están ordenados en la base "
                    f"{integrity_issue['basis']}: bajista "
                    f"{_shown(integrity_issue['bear'])}, base "
                    f"{_shown(integrity_issue['base'])}, alcista "
                    f"{_shown(integrity_issue['bull'])} por acción. Un bajista por "
                    "encima del base (o un alcista por debajo) es una etiqueta "
                    "falsa: se muestra como orientación en revisión, no como "
                    "valoración firme, hasta recalcular los escenarios."
                )
            warn("scenario_order_inverted", detail)
            block("scenario_order_inverted")
        else:
            warn(
                "scenario_probabilities_do_not_foot",
                "Las probabilidades de escenario ponderan "
                f"{integrity_issue['weighted']:.2f} por acción en la base "
                f"{integrity_issue['basis']}, pero el valor esperado "
                f"publicado es {integrity_issue['expected']:.2f}: no son la "
                "misma tabla (probabilidades o valores de otra corrida o "
                "modelo). Se muestra como orientación en revisión, no como "
                "valoración firme, hasta que una sola corrida dé "
                "probabilidades, escenarios y esperado que cuadren.",
            )
            block("scenario_probabilities_do_not_foot")

    margin_issue = guard.get("margin_of_safety_issue")
    if margin_issue:
        result["margin_of_safety"] = margin_issue["recomputed"]
        if isinstance(trace, dict):
            trace["margin_of_safety"] = margin_issue["recomputed"]
        stored = margin_issue["stored"]
        recomputed = margin_issue["recomputed"]
        if margin_issue["expected_value"] is None:
            warn(
                "margin_without_expected_value",
                "Había un margen de seguridad sin valor esperado "
                "publicable que lo produzca: se retira, porque un margen "
                "junto a un esperado N/D se lee como señal de compra que "
                "la tabla no sostiene.",
            )
        else:
            warn(
                "margin_of_safety_recomputed",
                "El margen de seguridad almacenado "
                + (f"({_pct_es(stored)}) " if stored is not None else "")
                + "no salía del valor esperado publicado "
                f"({margin_issue['expected_value']:.2f}) y el precio "
                f"comparable ({margin_issue['price_basis_value']:.2f}): se "
                "recalcula como (esperado - precio) / esperado"
                + (f" = {_pct_es(recomputed)}" if recomputed is not None else " y queda N/D fuera de la banda 0,2x-5x")
                + ", la misma cifra en tesis, ficha y cartera.",
            )
    if guard["expected_withheld_non_positive"] is not None:
        raw = guard["expected_withheld_non_positive"]
        warn(
            "expected_value_non_positive",
            "El valor esperado ponderado por escenarios no es positivo"
            + (f" ({raw:.2f} por acción)" if raw < 0 else "")
            + " y se retiene como N/D: el escenario base no lo sustituye "
            "como valor justo, porque ponderar los escenarios es la regla "
            "declarada y cambiarla en silencio invertiría el veredicto.",
        )
        block("expected_value_non_positive")
    if guard["explicit_growth_above_wacc"] is not None:
        pair = guard["explicit_growth_above_wacc"]
        warn(
            "explicit_growth_above_wacc",
            f"El crecimiento explícito supuesto ({_pct_es(pair['growth'])}) "
            f"supera el WACC ({_pct_es(pair['wacc'])}): en la fase explícita "
            "puede ocurrir en una empresa en rampa, pero el valor queda "
            "dominado por cuánto se desvanece ese crecimiento antes del "
            "valor terminal; revisar ese desvanecimiento antes de decidir.",
        )
    if guard["bear_above_price"]:
        warn(
            "bear_scenario_above_price",
            "El escenario bajista también queda por encima del precio "
            f"({_pct_es(guard['bear_vs_price'])}): ni el escenario adverso "
            "descuenta una caída frente al precio actual, así que el rango "
            "de escenarios no acota la pérdida posible.",
        )
    plausibility_review = guard.get("plausibility_review")
    if plausibility_review:
        figures = plausibility_review["figures"]
        detail_figures = " y ".join(
            f"el valor {item['figure']} es {item['ratio_to_price']:.2f}x el precio"
            .replace(".", ",")
            for item in figures
        )
        outside_plausibility = any(
            ratio_outside_band(item["ratio_to_price"], PLAUSIBILITY_RATIO_BAND)
            for item in figures
        )
        band_text = (
            "fuera de la banda de plausibilidad 0,2x–5x y de la banda de "
            "revisión explícita ⅓x–3x"
            if outside_plausibility
            else "fuera de la banda de revisión explícita ⅓x–3x "
            "(dentro de la de plausibilidad 0,2x–5x)"
        )
        # Aviso de banda unificado en el resultado: las superficies que
        # leen el motor directamente (rango, memo) y la lectura canónica
        # enseñan la misma banda, ratio y motivo, sin recalcular.
        result["plausibility_warning"] = {
            "code": (
                PLAUSIBILITY_REVIEW_BLOCKER
                if plausibility_review["explicit_review_required"]
                else "plausibility_explicit_review_approved"
            ),
            "band": list(EXPLICIT_REVIEW_RATIO_BAND),
            "plausibility_band": list(PLAUSIBILITY_RATIO_BAND),
            "ratio_to_price": figures[0]["ratio_to_price"],
            "figures": figures,
            "message_es": (
                f"Valoración {band_text} frente al precio: {detail_figures}."
            ),
        }
        # La traza enseña el mismo aviso unificado que el resultado:
        # el motor dejó en la traza su aviso 0,2x-5x y sin esto la
        # ficha/memo leían dos bandas distintas para la misma cifra.
        trace = result.get("trace")
        if isinstance(trace, dict):
            trace["plausibility_warning"] = result["plausibility_warning"]
        if plausibility_review["explicit_review_required"]:
            warn(
                PLAUSIBILITY_REVIEW_BLOCKER,
                f"La valoración queda {band_text}: {detail_figures}. "
                "Ni la evidencia fuerte basta a esa distancia del precio: "
                "sin una revisión explícita registrada para esta cifra "
                "(quién la revisó, cuándo y el ratio revisado) se muestra "
                "como orientación en revisión, no como valoración firme, "
                "en diario, analistas, rango, memo y cartera.",
            )
            block(PLAUSIBILITY_REVIEW_BLOCKER)
        else:
            review = plausibility_review["explicit_review"] or {}
            warn(
                "plausibility_explicit_review_approved",
                f"La valoración queda {band_text}: {detail_figures}. "
                f"Hay revisión explícita registrada de {review.get('reviewer')} "
                f"el {review.get('reviewed_at')} para un ratio de "
                f"{review.get('ratio_to_price', 0):.2f}x".replace(".", ",")
                + ": se publica con ese aviso, no como cifra ordinaria.",
            )
    if guard["extreme_upside"] and not plausibility_review:
        if guard["strong_evidence"]:
            warn(
                "extreme_upside_review",
                "El valor justo implica un potencial de "
                f"{_pct_es(guard['upside'])} frente al precio: más del doble. "
                "La evidencia que lo sostiene es fuerte, pero un potencial "
                "así exige revisar los supuestos antes de decidir.",
            )
        else:
            warn(
                "extreme_upside_without_strong_evidence",
                "El valor justo implica un potencial de "
                f"{_pct_es(guard['upside'])} frente al precio sin evidencia "
                "fuerte que lo sostenga (confianza de evidencia, tasa o "
                "múltiplo trazable del motor y ausencia de bloqueos): se "
                "muestra como orientación en revisión, no como valoración "
                "firme.",
            )
            block("extreme_upside_without_strong_evidence")
    if guard["base_extreme_upside_diluted"] and not plausibility_review:
        warn(
            "base_scenario_extreme_upside",
            "El escenario base implica un potencial de "
            f"{_pct_es(guard['base_vs_price'])} frente al precio (más del "
            "doble); el valor ponderado no llega a ese nivel porque las "
            "probabilidades lo diluyen, pero el escenario central ya exige "
            "revisar los supuestos antes de decidir.",
        )
    if not warnings:
        result.pop("warnings", None)
    return result
