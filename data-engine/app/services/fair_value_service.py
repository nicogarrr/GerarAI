"""Un solo «valor justo» por ticker, con procedencia explícita.

Antes cada pantalla elegía el suyo: la watchlist comparaba con la última tesis
publicada (``ThesisVersion.expected_value``) y el inicio/screener/ficha pedían
al motor (``/api/valuation/{ticker}``). El mismo ticker podía salir
infravalorado en una página y sobrevalorado en otra.

Este servicio es la única fuente. Reúne los dos candidatos y aplica SIEMPRE la
misma precedencia (``PRECEDENCE``):

1. ``tesis``: tesis PUBLICADA con inputs trazables y de menos de
   ``THESIS_MAX_AGE_DAYS`` días. Es la cifra revisada y con la que se decide.
2. ``motor``: valoración del motor publicable (todos los inputs con fuente).
3. ``tesis`` antigua: tesis publicada de más de ``THESIS_MAX_AGE_DAYS`` días
   (se marca ``stale=True``); sigue siendo una cifra revisada.
4. ``motor_orientativo``: el motor tiene número pero no es publicable.

Sin ninguno: ``value=None`` y ``source=None``. Nunca se inventa una cifra.

Dos cortes adicionales del lado del motor (propuesta (b) del informe de valor
justo, 2026-10-30):

* Si la ULTIMA corrida persistida del motor es ``insufficient_data`` no se
  sirve el numero de una corrida anterior: la ultima dice que con los datos
  actuales no hay valor calculable. La lectura sale «Sin valor justo» con la
  razon (los inputs que faltan, del ``calculation_trace``).
* Un borrador orientativo (``draft``) caduca como una tesis: pasados
  ``THESIS_MAX_AGE_DAYS`` dias sin recalcular no se sirve (un RKLB con
  «VJ -94 % motor orient.» salia de un borrador viejo sin caducidad).
  La lectura sale «Sin valor justo» con la razon. Las valoraciones
  ``final`` (publicables) no caducan por esta regla.
* Cuarentena general de extremos no publicables: un orientativo fuera de
  la banda de plausibilidad 0,2x-5x frente al precio de la misma corrida
  no se sirve como cifra en ninguna superficie, ni etiquetado: sale
  «Sin valor justo» con el motivo de cuarentena y sin rango ni ratio.
  Dentro de banda el orientativo sigue visible etiquetado; el extremo
  publicable/revisado sigue visible con su aviso (sin margen).
* Banda de revisión explícita ⅓x–3x (re-auditoría 2026-12-18): un
  candidato de motor a ~3,1x —o con el base fuera de esa banda aunque
  el esperado quede dentro— no se sirve como firme sin revisión
  explícita registrada para esa cifra, aunque la corrida persistida
  dijera ``publishable`` con las reglas anteriores. Se degrada a
  orientativo con el mismo bloqueo/motivo del motor
  (``plausibility_explicit_review_required``); fuera de 0,2x–5x entra
  además la cuarentena de arriba. Una tesis publicada ES la revisión
  explícita: conserva su cifra con el aviso de banda. Esperado, base
  y rango de la misma corrida deben además cuadrar entre sí en la
  lectura: si el valor no es el esperado o base/esperado caen fuera
  del rango, la lectura sale no publicable con el motivo, no firme
  con el rango borrado en silencio.
* Sin tesis publicada pero con una versión sin publicar (borrador/final
  pendiente de aprobación), la cifra del motor NO se sirve como
  publicable: sale orientativa con el bloqueo ``thesis_not_published``
  y la etiqueta lo dice («sin tesis publicada, vN sin publicar»). Antes
  la ficha enseñaba «valor justo publicable + margen» junto a «tesis
  v78 sin publicar, ninguna publicada» y las dos frases se contradecían;
  Cartera/Watchlist heredan la misma degradación porque leen esta
  lectura (publishable=False => sin margen decisorio en ninguna).
* Un esperado ponderado guardado no positivo (p. ej. -3,81) consta
  retenido aunque no haya nota de escenario ni bruto: el base NO lo
  sustituye como valor justo.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.i18n import current_language
from app.core.local_date import as_date as _as_date
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import Company, FundamentalModelVersion, ThesisVersion, ValuationModel
from app.schemas.api import VALUATION_WITHHELD_REASON, valuation_uses_inferred_inputs
from app.services.date_format import readable_date
from app.services.decision_valuation_units import listed_basis, positive_value, value_currency
from app.services.thesis_publication_gate import thesis_withheld_reasons
from app.valuation.guardrails import (
    EXPLICIT_REVIEW_RATIO_BAND,
    PLAUSIBILITY_REVIEW_BLOCKER,
    explicit_review_approved,
    ratio_outside_band,
)
from app.valuation.margin_convention import FAIR_VALUE_RATIO_BAND, REASON_RATIO_OUT_OF_BAND, guarded_upside

logger = logging.getLogger(__name__)

THESIS_MAX_AGE_DAYS = 180
PRECEDENCE = (
    "tesis_vigente",
    "motor_publicable",
    "tesis_inputs_nuevas",
    "tesis_modelo_anterior",
    "tesis_antigua",
    "motor_orientativo",
)
PRECEDENCE_TEXT = (
    "Tesis publicada (< 180 días, con inputs y motor vigentes) > motor publicable "
    "> tesis desplazada (inputs más nuevos / motor de otra versión, servida marcada) "
    "> tesis publicada antigua > motor orientativo"
)


@dataclass(frozen=True)
class Candidate:
    value: float
    as_of: date | None
    publishable: bool = True
    thesis_version: int | None = None
    # La corrida usó piezas del puente resueltas cruzando fuentes (deuda neta,
    # acciones): la etiqueta lo dice («con inputs estimados»).
    estimated_inputs: tuple[str, ...] = ()
    # Valor con método (capex normalizado / DCF multietapa): la etiqueta del
    # motor viaja con la cifra para que nunca se lea como un dato reportado.
    method_label: str | None = None
    # Avisos del motor (tope P/B, NAV llevado a 0...): el valor se sirve con el
    # aviso visible, nunca con el tope escondido.
    warnings: tuple[str, ...] = ()
    # Aviso de banda de plausibilidad (0,2x-5x el precio) que el motor dejo
    # en su resultado. Viajaba solo en la vista de valoracion: la tarjeta de
    # la ficha, el PDF y el resto de consumidores canonicos mostraban la
    # cifra fuera de banda sin el aviso (A22). Se sirve con la lectura.
    plausibility_warning: dict | None = None
    # Precio comparable DE LA MISMA corrida (misma divisa/base que value),
    # para que choose() calcule la banda 0,2x-5x aunque el motor no emita
    # plausibility_warning (BRM-04: relative_multiples/ddm/sotp/sector/
    # pre_revenue/commodity no lo emitían y un 100x orientativo se servía
    # como normal). None = sin precio comparable: no se inventa la banda.
    comparable_price: float | None = None
    # Vigencia de la tesis frente a sus insumos y al motor (solo candidatos
    # tesis). None = sin evidencia en ningún sentido (no desplaza: la cifra
    # revisada no se esconde por no poder comprobar); False = desactualizada
    # (inputs más nuevos que la tesis / motor de otra versión) y la tesis ya
    # no gana limpia: el motor publicable la desplaza con el motivo visible.
    inputs_fresh: bool | None = None
    model_current: bool | None = None
    currency: str | None = None
    value_per_share_basis: str | None = None
    adr_ratio: float | None = None
    used_listed_value: bool = False
    # Rango de escenarios (bajista-alcista) DE LA MISMA corrida/tesis que da
    # la cifra, en la misma base por accion cotizada. None si la fuente no
    # trae ambos extremos positivos: nunca se reconstruye ni se estima.
    range_low: float | None = None
    range_high: float | None = None
    # Base y esperado DE LA MISMA corrida/tesis que da ``value``, en la misma
    # base por acción cotizada. ``value`` es el esperado si existe y, si no,
    # el base histórico; sin estos dos campos el Resumen enseñaba un base de
    # otro modelo y Valoración otro esperado sin poder reconciliarlos.
    base_value: float | None = None
    expected_value: float | None = None
    # Bloqueos de publicación de la corrida (orientativo): viajan con la
    # cifra para que ninguna superficie diga «no publicable» sin motivos.
    publication_blockers: tuple[str, ...] = ()
    # Revisión explícita registrada para esta cifra (o tesis publicada,
    # que es la revisión): sin ella, fuera de ⅓x–3x no hay firme.
    explicit_review: bool = False
    # Degradado en choose() por la banda de revisión: era una corrida
    # final publicable, no un borrador, así que no caduca como borrador
    # orientativo; se sirve etiquetado con su bloqueo (o en cuarentena
    # si además sale de 0,2x–5x).
    review_downgraded: bool = False



@dataclass(frozen=True)
class EngineBlock:
    """La ultima corrida del motor no sirvio cifra: motivo declarado.

    ``kind``: "insufficient_data" (la corrida no pudo calcular) o
    "draft_stale" (borrador orientativo mas viejo que ``max_age_days``).
    """

    kind: str
    reason: str
    missing_inputs: tuple[str, ...] = ()
    as_of: date | None = None
    blockers: tuple[str, ...] = ()


def _positive(raw: object) -> float | None:
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    # inf ("Infinity" en un payload JSON) tampoco es un valor justo.
    return value if math.isfinite(value) and value > 0 else None


def _review_figures(candidate: Candidate) -> list[dict]:
    """Cifras centrales fuera de la banda de revisión ⅓x–3x.

    Esperado (``value`` es el esperado si existe) y base, contra el
    precio comparable de la misma corrida. Sin precio comparable no se
    inventa la banda. Con revisión explícita no hay figuras que
    bloqueen: la revisión es justamente lo que la banda exige.
    """
    if candidate.explicit_review:
        return []
    price = candidate.comparable_price
    if price is None or isinstance(price, bool) or not math.isfinite(price) or price <= 0:
        return []
    figures = []
    for name, figure in (("esperado", candidate.value), ("base", candidate.base_value)):
        if figure is None or isinstance(figure, bool) or not math.isfinite(figure) or figure <= 0:
            continue
        ratio = figure / price
        if ratio_outside_band(ratio, EXPLICIT_REVIEW_RATIO_BAND):
            figures.append({"figure": name, "ratio_to_price": ratio})
    return figures


def _review_warning(figures: list[dict]) -> dict:
    """Aviso de banda de revisión: misma forma que emite el motor."""
    detail = " y ".join(
        f"el valor {item['figure']} es {item['ratio_to_price']:.2f}x el precio".replace(".", ",")
        for item in figures
    )
    outside = any(
        ratio_outside_band(item["ratio_to_price"], FAIR_VALUE_RATIO_BAND)
        for item in figures
    )
    band_text = (
        "fuera de la banda de plausibilidad 0,2x–5x y de la banda de "
        "revisión explícita ⅓x–3x"
        if outside
        else "fuera de la banda de revisión explícita ⅓x–3x "
        "(dentro de la de plausibilidad 0,2x–5x)"
    )
    return {
        "code": PLAUSIBILITY_REVIEW_BLOCKER,
        "band": list(EXPLICIT_REVIEW_RATIO_BAND),
        "plausibility_band": list(FAIR_VALUE_RATIO_BAND),
        "ratio_to_price": figures[0]["ratio_to_price"],
        "figures": figures,
        "message_es": f"Valoración {band_text} frente al precio: {detail}.",
    }


def _computed_plausibility_warning(candidate: Candidate) -> dict | None:
    """Bandas calculadas en el punto único (BRM-04 + revisión explícita).

    El aviso del motor manda si existe; si el motor no lo emitió pero el
    candidato trae el precio comparable de su corrida, la banda se calcula
    aquí desde value/precio. Sin precio comparable no se inventa nada.
    Sin revisión explícita, fuera de ⅓x–3x el aviso es el de revisión
    (con su banda y figuras); con revisión, solo queda el aviso
    histórico fuera de 0,2x–5x.
    """
    if candidate.plausibility_warning:
        return candidate.plausibility_warning
    figures = _review_figures(candidate)
    if figures:
        return _review_warning(figures)
    price = candidate.comparable_price
    if price is None or isinstance(price, bool) or not math.isfinite(price) or price <= 0:
        return None
    if guarded_upside(candidate.value, price)[1] != REASON_RATIO_OUT_OF_BAND:
        return None
    warning = {
        "code": "fair_value_far_from_price",
        "band": list(FAIR_VALUE_RATIO_BAND),
        "message_es": "El valor del motor está fuera de la banda 0,2x–5x frente al precio.",
    }
    ratio = candidate.value / price
    if math.isfinite(ratio):
        warning["ratio_to_price"] = ratio
    return warning


def _apply_review_band(engine: Candidate | None) -> Candidate | None:
    """Degrada a orientativo el motor fuera de ⅓x–3x sin revisión.

    Defensa en el punto canónico para corridas persistidas con reglas
    anteriores (un 3,1x «publicable» de ayer no amanece firme hoy) y
    para cualquier motor que no pase por los guardarraíles. El bloqueo
    y el motivo son los mismos que emite el motor; si ya era
    orientativo, se le añade el motivo que le faltaba para que diario,
    analistas, rango, memo y cartera digan lo mismo.
    """
    if engine is None:
        return None
    figures = _review_figures(engine)
    if not figures and not engine.explicit_review:
        # El motor ya declaró el bloqueo en su aviso (p. ej. sin precio
        # comparable en el payload persistido): manda su declaración.
        declared = engine.plausibility_warning or {}
        if declared.get("code") == PLAUSIBILITY_REVIEW_BLOCKER:
            raw_figures = declared.get("figures")
            if isinstance(raw_figures, list) and raw_figures:
                figures = [
                    item for item in raw_figures
                    if isinstance(item, dict)
                    and isinstance(item.get("ratio_to_price"), (int, float))
                ]
            elif isinstance(declared.get("ratio_to_price"), (int, float)):
                figures = [{
                    "figure": "esperado",
                    "ratio_to_price": float(declared["ratio_to_price"]),
                }]
    if not figures:
        # Publicable con bloqueos declarados es la misma contradicción:
        # compite y se sirve como orientativo con sus motivos.
        if engine.publishable and engine.publication_blockers:
            return replace(engine, publishable=False, review_downgraded=True)
        return engine
    warning = _review_warning(figures)
    reason = (
        warning["message_es"]
        + " Sin una revisión explícita registrada para esta cifra se "
        "muestra como orientación en revisión, no como valoración firme."
    )
    blockers = engine.publication_blockers
    if PLAUSIBILITY_REVIEW_BLOCKER not in blockers:
        blockers = (*blockers, PLAUSIBILITY_REVIEW_BLOCKER)
    warnings = engine.warnings if reason in engine.warnings else (*engine.warnings, reason)
    return replace(
        engine,
        publishable=False,
        review_downgraded=engine.review_downgraded or engine.publishable,
        publication_blockers=blockers,
        plausibility_warning=warning,
        warnings=warnings,
    )


def _extreme_nonpublishable(candidate: Candidate) -> bool:
    """Orientativo fuera de la banda 0,2x-5x, declarado o calculado.

    Sin ratio en el aviso, el aviso mismo es la declaración de fuera de
    banda (solo se emite fuera); con ratio dentro de banda es un aviso
    heredado y no cuarentena nada. Sin aviso del motor, la banda se
    calcula desde el precio comparable de la corrida (BRM-04).
    """
    if candidate.publishable:
        return False
    warning = _computed_plausibility_warning(candidate)
    if not warning:
        return False
    ratio = warning.get("ratio_to_price")
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)):
        return True
    return not math.isfinite(ratio) or guarded_upside(ratio, 1)[1] == REASON_RATIO_OUT_OF_BAND


def _quarantine_reading(candidate: Candidate) -> dict:
    """Lectura retenida: sin cifra, sin rango y sin ratio, con el motivo."""
    english = current_language() == "en"
    return {
        "value": None,
        "scenario_range": None,
        "source": None,
        "label": "No fair value" if english else "Sin valor justo",
        "publishable": False,
        "as_of": candidate.as_of.isoformat() if candidate.as_of else None,
        "thesis_version": None,
        "stale": False,
        "rule": "motor_orientativo_cuarentena_extremo",
        "reason": (
            "Valuation quarantined: a non-publishable figure outside the 0.2x–5x plausibility band versus price; it is not shown until recalculated from traceable data."
            if english else
            "Valoración en cuarentena: cifra no publicable fuera de la banda de plausibilidad 0,2x–5x frente al precio; no se muestra hasta recalcularla con datos trazables."
        ),
        "missing_inputs": [],
        "base_value": None,
        "expected_value": None,
        "publication_blockers": list(candidate.publication_blockers),
        "quarantined": True,
    }


def choose(
    thesis: Candidate | None,
    engine: Candidate | None,
    *,
    today: date | None = None,
    max_age_days: int = THESIS_MAX_AGE_DAYS,
    engine_block: EngineBlock | None = None,
    absence: str | None = None,
    unpublished_thesis_version: int | None = None,
) -> dict:
    """Aplica la precedencia. Función pura: la usan todos los consumidores.

    Un candidato de motor ORIENTATIVO (``publishable=False``) caduca a los
    ``max_age_days`` como una tesis; sin fecha no se puede afirmar que sea
    reciente y tampoco se sirve. ``engine_block`` documenta por que la
    ultima corrida del motor no sirvio cifra (p. ej. ``insufficient_data``)
    y su razon acompaña al «Sin valor justo».
    """
    today = today or date.today()
    # Sin tesis publicada candidata pero con versión sin publicar: la
    # cifra del motor es la valoración de esa tesis pendiente, no un
    # valor justo publicable. Se degrada a orientativa (sin caducar como
    # borrador: era una corrida final) con bloqueo y motivo únicos.
    thesis_unpublished = thesis is None and unpublished_thesis_version is not None
    if thesis_unpublished and engine is not None and engine.publishable:
        blockers = engine.publication_blockers
        if "thesis_not_published" not in blockers:
            blockers = (*blockers, "thesis_not_published")
        engine = replace(
            engine, publishable=False, review_downgraded=True,
            publication_blockers=blockers,
        )
    # Banda de revisión explícita antes que la precedencia: un motor
    # fuera de ⅓x–3x sin revisión no compite como publicable contra la
    # tesis ni se sirve firme si no hay tesis.
    engine = _apply_review_band(engine)
    thesis_age = (
        (today - thesis.as_of).days if thesis is not None and thesis.as_of is not None else None
    )
    # Sin fecha no se puede afirmar que sea reciente: cuenta como antigua.
    thesis_fresh = thesis is not None and thesis_age is not None and thesis_age <= max_age_days
    engine_age = (
        (today - engine.as_of).days if engine is not None and engine.as_of is not None else None
    )
    engine_orientative_fresh = (
        engine is not None and engine_age is not None and engine_age <= max_age_days
    )

    # Una tesis vigente por antigüedad aún puede estar DESPLAZADA: hay inputs
    # más recientes que ella (``inputs_fresh is False``) o su valoración salió
    # de otra versión del motor (``model_current is False``). Sin evidencia en
    # ningún sentido (None) la tesis no se desplaza: la cifra revisada no se
    # esconde por no poder comprobar. Si la tesis pierde, el motivo viaja en
    # la lectura (``reason`` / ``thesis_displaced``): nunca se oculta por qué.
    thesis_displaced_cause: str | None = None
    if thesis is not None and thesis_fresh:
        if thesis.inputs_fresh is False:
            thesis_displaced_cause = "inputs_nuevos"
        elif thesis.model_current is False:
            thesis_displaced_cause = "modelo_anterior"
    if thesis is not None and thesis_fresh and thesis_displaced_cause is None:
        return _reading("tesis", thesis, stale=False, rule="tesis_vigente")
    if engine is not None and engine.publishable:
        reading = _reading("motor", engine, stale=False, rule="motor_publicable")
        if thesis is not None and thesis_displaced_cause is not None:
            reading["thesis_displaced"] = {
                "version": thesis.thesis_version,
                "cause": thesis_displaced_cause,
            }
            reading["reason"] = _displaced_reason(thesis, thesis_displaced_cause)
        return reading
    if thesis is not None and thesis_displaced_cause is not None:
        rule = (
            "tesis_inputs_nuevas"
            if thesis_displaced_cause == "inputs_nuevos"
            else "tesis_modelo_anterior"
        )
        reading = _reading("tesis", thesis, stale=True, rule=rule)
        reading["reason"] = _displaced_reason(thesis, thesis_displaced_cause)
        return reading
    if thesis is not None:
        return _reading("tesis", thesis, stale=True, rule="tesis_antigua")
    if engine is not None and (engine_orientative_fresh or engine.review_downgraded):
        if _extreme_nonpublishable(engine):
            return _quarantine_reading(engine)
        reading = _reading("motor_orientativo", engine, stale=False, rule="motor_orientativo")
        if thesis_unpublished:
            version = int(unpublished_thesis_version)  # type: ignore[arg-type]
            if current_language() == "en":
                reading["label"] += f" · no published thesis (v{version} unpublished)"
                reading["reason"] = (
                    f"No thesis is published (latest v{version} is unpublished): "
                    "this engine figure is indicative, not a published-thesis "
                    "fair value, and carries no decision margin until the "
                    "thesis is approved and published."
                )
            else:
                reading["label"] += f" · sin tesis publicada (v{version} sin publicar)"
                reading["reason"] = (
                    f"No hay ninguna tesis publicada (la última, v{version}, "
                    "está sin publicar): esta cifra del motor es orientativa, "
                    "no el valor justo de una tesis publicada, y no lleva "
                    "margen decisorio hasta aprobar y publicar la tesis."
                )
            reading["thesis_state"] = {
                "published_version": None,
                "unpublished_version": version,
            }
            if "thesis_not_published" not in reading["publication_blockers"]:
                reading["publication_blockers"] = [
                    *reading["publication_blockers"], "thesis_not_published",
                ]
        return reading
    if engine_block is not None:
        reason = engine_block.reason
        missing_inputs = list(engine_block.missing_inputs)
    elif engine is not None:
        # Borrador orientativo caducado (o sin fecha): no se sirve el numero.
        if current_language() == "en":
            age_text = (
                f" from {engine_age} {'day' if engine_age == 1 else 'days'} ago (> {max_age_days})"
                if engine_age is not None else " with no date"
            )
            reason = (
                f"The latest engine valuation is an indicative draft{age_text}: "
                "it is withheld until recalculated."
            )
        else:
            age_text = (
                f" de hace {engine_age} {'día' if engine_age == 1 else 'días'} (> {max_age_days})"
                if engine_age is not None else " sin fecha"
            )
            reason = (
                f"La última valoración del motor es un borrador orientativo{age_text}: "
                "no se sirve sin recalcular."
            )
        missing_inputs = []
    else:
        # Regla «vj-sin-candidato-v1»: ni tesis ni valoración del motor dan cifra. El «Sin valor justo» nunca
        # sale mudo: ``absence`` es el motivo exacto que arma quien consultó la base (``_no_candidate_reason``);
        # sin él, el motivo general (no hay tesis publicada ni valoración del motor).
        reason = absence or _no_candidate_reason(None, ENGINE_GAP_NO_RUN)
        missing_inputs = []
    return {
        "value": None,
        "scenario_range": None,
        "source": None,
        "label": "No fair value" if current_language() == "en" else "Sin valor justo",
        "publishable": False,
        "as_of": None,
        "thesis_version": None,
        "stale": False,
        "rule": None,
        "reason": reason,
        "missing_inputs": missing_inputs,
        "base_value": None,
        "expected_value": None,
        "publication_blockers": list(engine_block.blockers) if engine_block is not None else [],
    }


# Motivos del lado del motor cuando no hay candidato ni corrida ``insufficient_data`` (regla «vj-sin-candidato-v1»).
ENGINE_GAP_NO_RUN = "no_run"  # ninguna valoración del motor guardada para la empresa
ENGINE_GAP_NO_OUTPUT = "no_output"  # corrida guardada sin resultado
ENGINE_GAP_NON_POSITIVE = "non_positive"  # el resultado no trae un valor por acción positivo
ENGINE_GAP_ADR = "adr_without_listed"  # ADR sin valor por acción cotizada
ENGINE_GAP_FAILED = "failed"  # el cálculo en vivo falló
ENGINE_GAP_NO_VALUE_LIVE = "no_value_live"  # el cálculo en vivo respondió sin valor por acción positivo


@dataclass(frozen=True)
class EngineGap:
    """Por qué el motor no aporta candidato (sin ser ``insufficient_data``)."""

    kind: str
    as_of: date | None = None


def _engine_gap_text(gap: EngineGap | str, english: bool) -> str:
    gap = gap if isinstance(gap, EngineGap) else EngineGap(kind=gap)
    when = (
        (" from " if english else " del ") + readable_date(gap.as_of, "en" if english else "es")
        if gap.as_of else ""
    )
    if english:
        texts = {
            ENGINE_GAP_NO_RUN: "no engine valuation is stored for this company",
            ENGINE_GAP_NO_OUTPUT: f"the latest stored engine valuation{when} has no result",
            ENGINE_GAP_NON_POSITIVE: f"the latest stored engine valuation{when} gives no positive value per share",
            ENGINE_GAP_ADR: f"the latest stored engine valuation{when} has no value per listed share (ADR)",
            ENGINE_GAP_FAILED: "the valuation engine failed while calculating",
            ENGINE_GAP_NO_VALUE_LIVE: "the valuation engine gave no positive value per share",
        }
    else:
        texts = {
            ENGINE_GAP_NO_RUN: "no hay ninguna valoración del motor guardada para esta empresa",
            ENGINE_GAP_NO_OUTPUT: f"la última valoración del motor guardada{when} no tiene resultado",
            ENGINE_GAP_NON_POSITIVE: (
                f"la última valoración del motor guardada{when} no da un valor por acción positivo"
            ),
            ENGINE_GAP_ADR: (
                f"la última valoración del motor guardada{when} no trae valor por acción cotizada (ADR)"
            ),
            ENGINE_GAP_FAILED: "el motor de valoración falló al calcular",
            ENGINE_GAP_NO_VALUE_LIVE: "el motor de valoración no dio un valor por acción positivo",
        }
    return texts.get(gap.kind, texts[ENGINE_GAP_NO_RUN])


def _no_candidate_reason(thesis_gap: str | None, engine_gap: EngineGap | str) -> str:
    """Motivo exacto del «Sin valor justo» cuando ni la tesis ni el motor dan cifra.

    ``thesis_gap``: por qué la última tesis publicada no sirve (``thesis_candidates(gaps=...)``) o None si
    no hay ninguna tesis publicada con valor.
    """
    english = current_language() == "en"
    if thesis_gap:
        thesis_text = thesis_gap
    else:
        thesis_text = "There is no published thesis" if english else "No hay tesis publicada"
    joiner = " and " if english else " y "
    return f"{thesis_text}{joiner}{_engine_gap_text(engine_gap, english)}."


def _thesis_gap_text(row: ThesisVersion, withheld: str | None) -> str:
    english = current_language() == "en"
    if withheld:
        if english:
            from app.services.thesis_publication_gate import withheld_reason_en

            withheld = withheld_reason_en(withheld)
        detail = withheld.strip().rstrip(".")
        detail = detail[:1].lower() + detail[1:]
        if english:
            return f"The latest published thesis (v{int(row.version)}) is withheld ({detail})"
        return f"La última tesis publicada (v{int(row.version)}) está retenida ({detail})"
    if english:
        return f"The latest published thesis (v{int(row.version)}) has no value per listed share"
    return f"La última tesis publicada (v{int(row.version)}) no trae valor por acción cotizada"


def _published_positive(raw: object) -> float | None:
    """Cifra positiva publicable sin que el redondeo la convierta en 0,0.

    ``round(0.00001, 4) == 0.0``: un valor justo diminuto pero positivo
    salía como cero (y un rango 0,00001-0,00003 como 0,0-0,0). Con 4
    decimales basta para cifras normales; por debajo se conservan 4 cifras
    significativas. No positivo/no finito/bool: None, nunca un cero inventado.
    """
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    rounded = round(value, 4)
    return rounded if rounded > 0 else float(f"{value:.4g}")


def _reading(source: str, candidate: Candidate, *, stale: bool, rule: str) -> dict:
    value = _published_positive(candidate.value)
    base_value = _published_positive(candidate.base_value)
    expected_value = _published_positive(candidate.expected_value)
    # Etiqueta canónica esperado/base, la misma en ficha, cartera y memo:
    # dice QUÉ cifra es el valor canónico, salga de la tesis o del motor.
    # Antes la tesis no lo decía y el motor decía siempre «valor esperado»
    # aunque el valor hubiera caído al escenario base por faltar el
    # esperado: la misma cifra se leía como dos cosas según la pantalla.
    # Sin base ni esperado de la misma corrida no se afirma ninguno.
    def _same_figure(figure: float | None) -> bool:
        return (
            value is not None
            and figure is not None
            and abs(value - figure) <= max(0.01, abs(figure) * 0.001)
        )

    if _same_figure(expected_value):
        figure_label = " · valor esperado"
    elif _same_figure(base_value):
        figure_label = " · escenario base"
    else:
        figure_label = ""
    if source == "tesis":
        label = f"Tesis publicada v{candidate.thesis_version}"
        if stale:
            label += " (antigua)"
        label += figure_label
    elif source == "motor":
        label = f"Motor de valoración{figure_label}"
    else:
        label = f"Motor de valoración (orientativo){figure_label}"
    if candidate.estimated_inputs:
        label += " · con inputs estimados"
    if candidate.method_label and source != "tesis":
        label += f" · {candidate.method_label}"
    if candidate.warnings and source != "tesis":
        label += " · con avisos del modelo"
    scenario_range = None
    range_low = _published_positive(candidate.range_low)
    range_high = _published_positive(candidate.range_high)
    # Coherencia esperado/base/rango de la MISMA corrida en la lectura:
    # el valor canónico ES el esperado si existe, y base y esperado caen
    # dentro del rango bajista–alcista. Si no, son cifras de corridas o
    # modelos distintos conviviendo (diario decía una, rango/memo otra):
    # la lectura sale no publicable con el bloqueo y el motivo, y el
    # rango se retiene declarado, no borrado en silencio con la cifra
    # firme al lado.
    coherence_blockers: list[str] = []
    coherence_reasons: list[str] = []
    if (
        value is not None
        and expected_value is not None
        and abs(value - expected_value) > max(0.01, abs(expected_value) * 0.001)
    ):
        coherence_blockers.append("scenario_expected_mismatch")
        coherence_reasons.append(
            f"El valor justo ({value:.2f}) no es el valor esperado de su "
            f"corrida ({expected_value:.2f}): son cifras de corridas o "
            "modelos distintos y no se sirven como valoración firme "
            "hasta recalcular una sola tabla de escenarios."
        )
    if range_low is not None and range_high is not None and range_low < range_high:
        # El rango debe CONTENER las cifras de su misma corrida que se
        # publican junto a él (valor/base/esperado): un rango que deja el
        # base o el esperado fuera es de otra corrida o está roto, y
        # pintarlo junto a la cifra contradice la propia lectura.
        contained = all(
            figure is None
            or range_low * (1 - 1e-9) <= figure <= range_high * (1 + 1e-9)
            for figure in (value, base_value, expected_value)
        )
        if contained:
            scenario_range = {"low": range_low, "high": range_high}
        else:
            coherence_blockers.append("scenario_order_inverted")
            coherence_reasons.append(
                "El escenario base o el valor esperado caen fuera del "
                f"rango de escenarios ({range_low:.2f}–{range_high:.2f}): "
                "la tabla no cuadra consigo misma, así que el rango se "
                "retiene y la cifra se muestra como orientación en "
                "revisión, no como valoración firme."
            )
    plausibility_warning = _computed_plausibility_warning(candidate)
    if plausibility_warning:
        label += (
            " · revisión explícita pendiente"
            if plausibility_warning.get("code") == PLAUSIBILITY_REVIEW_BLOCKER
            else " · fuera de banda de plausibilidad"
        )
    blockers = list(candidate.publication_blockers)
    for code in coherence_blockers:
        if code not in blockers:
            blockers.append(code)
    return {
        "value": value,
        "scenario_range": scenario_range,
        "source": source,
        "label": label,
        **({"estimated_inputs": list(candidate.estimated_inputs)} if candidate.estimated_inputs else {}),
        **({"method_label": candidate.method_label} if candidate.method_label else {}),
        **({"warnings": list(candidate.warnings)} if candidate.warnings and source != "tesis" else {}),
        **({"plausibility_warning": plausibility_warning} if plausibility_warning else {}),
        # Una tesis publicada es una cifra final; el motor solo si es
        # publicable. Con bloqueos de publicación o incoherencia
        # esperado/base/rango ninguna fuente sale firme: el mismo
        # publishable=False y los mismos motivos en todas las superficies.
        "publishable": source != "motor_orientativo" and not blockers,
        "as_of": candidate.as_of.isoformat() if candidate.as_of else None,
        "thesis_version": candidate.thesis_version,
        "stale": stale,
        "rule": rule,
        "reason": " ".join(coherence_reasons) or None,
        "missing_inputs": [],
        "base_value": base_value,
        "expected_value": expected_value,
        "publication_blockers": blockers,
    }


def _displaced_reason(thesis: Candidate, cause: str) -> str:
    """Por que la tesis no se sirve como cifra vigente (visible en la ficha)."""
    if current_language() == "en":
        if cause == "inputs_nuevos":
            return (
                f"Published thesis v{thesis.thesis_version} is still the reviewed figure, "
                "but newer data (filings, news or an official close) arrived after it."
            )
        return (
            f"Published thesis v{thesis.thesis_version} is still the reviewed figure, "
            "but it was valued with a previous version of the valuation engine."
        )
    if cause == "inputs_nuevos":
        return (
            f"La tesis publicada v{thesis.thesis_version} sigue siendo la cifra revisada, "
            "pero hay datos más recientes que ella (filing, noticias o un cierre oficial)."
        )
    return (
        f"La tesis publicada v{thesis.thesis_version} sigue siendo la cifra revisada, "
        "pero se valoró con una versión anterior del motor de valoración."
    )


def _thesis_input_freshness(
    db: Session, rows: list[ThesisVersion]
) -> dict[int, bool]:
    """¿Los inputs de cada tesis son anteriores o iguales a su fecha? (por lotes)

    Misma frontera que ``ThesisService.data_freshness``: hechos, noticias y
    documentos con ``updated_at`` posterior a la versión la desactualizan, y en
    precios solo cuenta una barra de CIERRE oficial posterior a la última
    sesión que la versión pudo conocer (un tick intradía no). True = vigente.
    """
    from app.models import Document, FinancialFact, MarketPrice, NewsEvent
    from app.services.thesis_service import _last_official_close_date

    anchors = {int(row.company_id): row.updated_at for row in rows}
    ids = list(anchors)
    stale: set[int] = set()
    tenant_id = db.info.get("tenant_id")
    for model in (FinancialFact, NewsEvent, Document):
        stmt = (
            select(model.company_id, func.max(model.updated_at))
            .where(model.company_id.in_(ids))
            .group_by(model.company_id)
        )
        if tenant_id is not None:
            stmt = stmt.where(model.tenant_id == tenant_id)
        for company_id, stamp in db.execute(stmt):
            if company_id is None:
                continue
            anchor = anchors.get(int(company_id))
            if stamp is not None and anchor is not None and stamp > anchor:
                stale.add(int(company_id))
    pending = [row for row in rows if int(row.company_id) not in stale]
    if pending:
        price_dates = dict(
            db.execute(
                select(MarketPrice.company_id, func.max(MarketPrice.date))
                .where(
                    MarketPrice.company_id.in_([int(row.company_id) for row in pending]),
                    MarketPrice.source == "yfinance",
                )
                .group_by(MarketPrice.company_id)
            ).all()
        )
        for row in pending:
            anchor = _last_official_close_date(row.updated_at)
            official = price_dates.get(int(row.company_id))
            if anchor is not None and official is not None and official > anchor:
                stale.add(int(row.company_id))
    return {int(row.company_id): int(row.company_id) not in stale for row in rows}


def thesis_candidates(
    db: Session, company_ids: Iterable[int], *, gaps: dict[int, str] | None = None
) -> dict[int, Candidate]:
    """Última tesis publicada con valor y modelo actual publicable (fail-closed).

    ``gaps`` (opcional) recibe, por empresa, por qué su última tesis publicada no es candidata (retenida por la
    puerta de publicación o sin valor por acción cotizada): el motivo del «Sin valor justo».
    """
    ids = list(company_ids)
    if not ids:
        return {}
    own_tenant = session_tenant_id(db)
    if own_tenant is None:
        ranked = select(
            ThesisVersion.id,
            func.row_number().over(
                partition_by=ThesisVersion.company_id, order_by=ThesisVersion.version.desc()
            ).label("rank"),
        ).where(
            ThesisVersion.company_id.in_(ids),
            ThesisVersion.status == "published",
            ThesisVersion.expected_value.isnot(None),
            *tenant_filters(db, ThesisVersion),
        ).subquery()
        own_rows = list(
            db.scalars(
                select(ThesisVersion)
                .join(ranked, ThesisVersion.id == ranked.c.id)
                .where(ranked.c.rank == 1)
            ).all()
        )
        shared_rows: list[ThesisVersion] = []
    else:
        # Consulta unica para propia + fallback compartido publico de solo lectura:
        # conserva 1 round-trip en frio sin tesis visibles y respeta que una
        # tesis publicada propia del tenant siempre prevalece sobre la compartida.
        # A22 rendimiento: solo la ultima publicada POR (empresa, tenant).
        # Antes se hidrataban TODAS las versiones publicadas de TODOS los
        # tenants para las empresas pedidas (la via por lotes del screener
        # pide el universo entero: ~95 s en frio medidos el 5-dic) y el
        # descarte era en Python. La ventana deja como mucho una fila por
        # tenant y empresa; la eleccion propia/compartida no cambia.
        ranked = select(
            ThesisVersion.id,
            func.row_number().over(
                partition_by=(ThesisVersion.company_id, ThesisVersion.tenant_id),
                order_by=(
                    ThesisVersion.version.desc(),
                    ThesisVersion.updated_at.desc(),
                    ThesisVersion.id.desc(),
                ),
            ).label("rank"),
        ).where(
            ThesisVersion.company_id.in_(ids),
            ThesisVersion.status == "published",
            ThesisVersion.expected_value.isnot(None),
        ).subquery()
        all_published = db.scalars(
            select(ThesisVersion)
            .join(ranked, ThesisVersion.id == ranked.c.id)
            .where(ranked.c.rank == 1)
            .order_by(
                ThesisVersion.company_id,
                desc(ThesisVersion.version),
                desc(ThesisVersion.updated_at),
                desc(ThesisVersion.id),
            )
            .execution_options(include_all_tenants=True)
        ).all()
        own_by_company: dict[int, ThesisVersion] = {}
        shared_by_company: dict[int, ThesisVersion] = {}
        for row in all_published:
            cid = int(row.company_id)
            if row.tenant_id == own_tenant:
                own_by_company.setdefault(cid, row)
            else:
                shared_by_company.setdefault(cid, row)
        own_rows = list(own_by_company.values())
        shared_rows = [r for cid, r in shared_by_company.items() if cid not in own_by_company]
    rows = own_rows + shared_rows
    # Empty latest-thesis set needs neither publication checks nor generation
    # dependencies. Keep cold read paths away from thesis_service imports.
    if not rows:
        return {}
    reasons = thesis_withheld_reasons(db, own_rows)
    for row in shared_rows:
        reasons[row.id] = VALUATION_WITHHELD_REASON if valuation_uses_inferred_inputs(row.valuation_basis) else None
    from app.services.thesis_service import engine_stale

    freshness = _thesis_input_freshness(db, list(rows))
    # engine_stale: None = versión no registrada (tesis anterior a la señal):
    # no se afirma vigente ni desactualizado y NO desplaza la cifra revisada.
    model_current: dict[int, bool | None] = {}
    for row in rows:
        basis = row.valuation_basis if isinstance(row.valuation_basis, dict) else None
        stale_flag = engine_stale(basis)
        # None = versión no registrada (tesis anterior a la señal): neutro.
        model_current[int(row.company_id)] = None if stale_flag is None else not stale_flag
    out: dict[int, Candidate] = {}
    for row in rows:
        if reasons[row.id]:
            if gaps is not None:
                gaps[int(row.company_id)] = _thesis_gap_text(row, reasons[row.id])
            continue  # el archivo no es evidencia de una valoración publicable actual
        basis = row.valuation_basis if isinstance(row.valuation_basis, dict) else {}
        value = listed_value(basis, fallback={"expected_value": row.expected_value})
        if value is None:
            if gaps is not None:
                gaps[int(row.company_id)] = _thesis_gap_text(row, None)
            continue
        out[int(row.company_id)] = Candidate(
            value=value,
            as_of=_as_date(row.updated_at) or _as_date(row.created_at),
            publishable=True,
            # Tesis publicada = revisión explícita de esa cifra.
            explicit_review=True,
            thesis_version=int(row.version),
            inputs_fresh=freshness.get(int(row.company_id)),
            model_current=model_current.get(int(row.company_id)),
            plausibility_warning=_plausibility_warning(basis),
            comparable_price=_comparable_price(basis),
            **_candidate_units(basis),
            **_scenario_range(basis, row.bear_value, row.bull_value),
            **_base_expected(basis, row.base_value, row.expected_value),
        )
    return out


def latest_unpublished_thesis_versions(
    db: Session, company_ids: Iterable[int]
) -> dict[int, int]:
    """Última versión de tesis SIN publicar por empresa (tenant propio).

    Solo alimenta el estado único de la lectura: con una versión sin
    publicar y ninguna publicada candidata, el motor sale orientativo
    (ver ``choose``). Una tesis compartida ajena publicada ya entra como
    candidata y no necesita este dato.
    """
    ids = list(company_ids)
    if not ids:
        return {}
    ranked = select(
        ThesisVersion.company_id,
        ThesisVersion.version,
        func.row_number().over(
            partition_by=ThesisVersion.company_id,
            order_by=ThesisVersion.version.desc(),
        ).label("rank"),
    ).where(
        ThesisVersion.company_id.in_(ids),
        ThesisVersion.status != "published",
        *tenant_filters(db, ThesisVersion),
    ).subquery()
    rows = db.execute(
        select(ranked.c.company_id, ranked.c.version).where(ranked.c.rank == 1)
    ).all()
    return {int(company_id): int(version) for company_id, version in rows}


def _candidate_units(payload: dict) -> dict:
    listed = payload.get('listed_share_values')
    basis = payload.get('value_per_share_basis')
    return {
        'currency': value_currency(payload.get('value_currency')),
        'value_per_share_basis': basis if isinstance(basis, str) else None,
        'adr_ratio': positive_value(payload.get('adr_ratio')),
        'used_listed_value': isinstance(listed, dict) and any(
            _positive(listed.get(key)) is not None for key in ('expected', 'base')
        ),
    }


def _canonical_projection(reading: dict, company: Company, thesis: Candidate | None, engine: Candidate | None) -> dict:
    """La ÚNICA proyección del valor justo canónico (A21, cifra a cifra).

    Antes había dos lecturas del mismo «valor justo»: la legacy (Vistazo,
    Cartera/Inicio por lotes, screener) servía el número con la divisa del
    listado asumida, y la de decisión (tarjeta de tesis) exigía divisa y
    base por acción verificadas y anulaba el valor sin ellas. En la misma
    ficha, Vistazo podía pintar un valor justo que la tarjeta de decisión
    declaraba N/D, y para un ADR sin ratio el valor por ordinaria se
    servía como si fuera por ADR. Ahora TODOS los consumidores reciben la
    misma lectura: valor solo con divisa y base verificadas; sin ellas,
    ``value=None`` con el motivo, nunca una unidad asumida.
    """
    candidate = thesis if reading['source'] == 'tesis' else engine if reading['source'] else None
    if candidate is None:
        return {**reading, 'currency': None, 'share_basis': None}
    share_basis = listed_basis(
        company, candidate.value_per_share_basis, candidate.adr_ratio,
        used_listed_value=candidate.used_listed_value,
    ) if candidate.currency is not None else None
    if share_basis is None:
        reason = (
            "Fair value withheld: its currency/share basis is not verified, "
            "so it cannot be compared with the listed price."
            if current_language() == "en" else
            "Valor justo retenido: su divisa/base por acción no está verificada "
            "y no se puede comparar con el precio cotizado."
        )
        return {**reading, 'value': None, 'scenario_range': None,
                'base_value': None, 'expected_value': None,
                'currency': None, 'share_basis': None,
                'publishable': False, 'reason': reason}
    return {**reading, 'currency': candidate.currency, 'share_basis': share_basis}


def _expected_withheld(source: dict, fallback: dict | None) -> bool:
    """El ponderado consta retenido por no positivo.

    Se lee de la nota de escenario «expected» o del bruto
    ``expected_value_raw`` (en el payload o en su traza). Sin esa
    constancia, un esperado ausente con base válido sigue siendo el
    respaldo histórico de los motores que solo dan escenario base.
    """
    for payload in (source, fallback):
        if not isinstance(payload, dict):
            continue
        # El esperado YA guardado no positivo (columna/payload) es la
        # misma constancia: sin nota ni bruto, el base sustituía a un
        # esperado de -3,81 y salía como valor justo.
        stored = payload.get("expected_value")
        if isinstance(stored, (int, float)) and not isinstance(stored, bool) and stored <= 0:
            return True
        listed = payload.get("listed_share_values")
        if isinstance(listed, dict):
            listed_expected = listed.get("expected")
            if (
                isinstance(listed_expected, (int, float))
                and not isinstance(listed_expected, bool)
                and listed_expected <= 0
            ):
                return True
        notes = payload.get("scenario_notes")
        if isinstance(notes, dict) and notes.get("expected"):
            return True
        trace = payload.get("trace")
        raws = [payload.get("expected_value_raw")]
        if isinstance(trace, dict):
            raws.append(trace.get("expected_value_raw"))
            trace_notes = trace.get("scenario_notes")
            if isinstance(trace_notes, dict) and trace_notes.get("expected"):
                return True
        for raw in raws:
            if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw <= 0:
                return True
    return False


def listed_value(source: object, *, fallback: dict | None) -> float | None:
    """Valor por acción COTIZADA (lo que se compara con el precio del ticker).

    Los motores calculan por acción ORDINARIA del filing; para un ADR
    (``adr_ratio``) el valor comparable con su precio es ``listed_share_values``
    (ordinaria x N). Antes se publicaba el valor por ordinaria como valor
    justo del ADR y el margen de seguridad salía con error xN (BABA: 1/8).
    Un ADR sin valores por ADR no tiene valor comparable: None (N/D).

    Si el esperado ponderado consta retenido por no positivo, el base
    NO lo sustituye: ponderar es la regla declarada y usar el base
    invertiría el veredicto en silencio (auditoría 15-dic-2026).
    """
    if not isinstance(source, dict):
        return None
    withheld = _expected_withheld(source, fallback)
    listed = source.get("listed_share_values")
    if isinstance(listed, dict):
        for key in ("expected",) if withheld else ("expected", "base"):
            value = _positive(listed.get(key))
            if value is not None:
                return value
        if withheld:
            return None
    if source.get("adr_ratio"):
        return None
    if fallback is None:
        return None
    for key in ("expected_value",) if withheld else ("expected_value", "base_value"):
        value = _positive(fallback.get(key))
        if value is not None:
            return value
    return None


def listed_scenario_value(
    source: object, scenario: str, fallback_value: object
) -> float | None:
    """Valor por acción COTIZADA para un escenario concreto (bear/base/bull/expected)."""
    if scenario == "expected":
        return listed_value(
            source,
            fallback={"expected_value": fallback_value} if fallback_value is not None else None,
        )
    if isinstance(source, dict):
        listed = source.get("listed_share_values")
        if isinstance(listed, dict) and listed.get(scenario) is not None:
            return _positive(listed.get(scenario))
        if source.get("adr_ratio"):
            return None
    return _positive(fallback_value)


def _scenario_range(
    payload: object, bear_fallback: object, bull_fallback: object
) -> dict:
    """Extremos bajista/alcista comparables con el precio cotizado.

    Misma regla ADR que el valor: con ``adr_ratio`` solo cuentan los
    ``listed_share_values`` ya convertidos; sin ellos no hay rango (nunca
    el rango por ordinaria junto a un precio de ADR).
    """
    low = listed_scenario_value(payload, "bear", bear_fallback)
    high = listed_scenario_value(payload, "bull", bull_fallback)
    if low is None or high is None or not low < high:
        return {"range_low": None, "range_high": None}
    return {"range_low": low, "range_high": high}


def _base_expected(payload: object, base_fallback: object, expected_fallback: object) -> dict:
    """Base y esperado comparables con el precio cotizado, de la misma corrida.

    Misma regla ADR que el valor y el rango: con ``adr_ratio`` solo cuentan
    los ``listed_share_values``. Un esperado retenido (nota/bruto no
    positivo) sale None aunque el base exista: el base no se disfraza de
    esperado en ninguna superficie.
    """
    fallback = {"base_value": base_fallback, "expected_value": expected_fallback}
    withheld = isinstance(payload, dict) and _expected_withheld(payload, fallback)
    base = listed_scenario_value(payload, "base", base_fallback)
    expected = None if withheld else listed_scenario_value(payload, "expected", expected_fallback)
    return {"base_value": base, "expected_value": expected}


def _blockers_of(*sources: object) -> tuple[str, ...]:
    """Bloqueos de publicación declarados en el resultado o en su traza.

    Los motores los dejan en el nivel superior y ``apply_publication_blockers``
    los copia a la traza, pero las corridas persistidas antiguas y algunos
    respaldos solo traen una de las dos copias: leer solo una producía el
    «bloqueada sin razones» habiendo motivos registrados.
    """
    out: list[str] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        for container in (source, source.get("trace")):
            if not isinstance(container, dict):
                continue
            for item in container.get("publication_blockers") or []:
                text = str(item).strip()
                if text and text not in out:
                    out.append(text)
    return tuple(out)


def _block_detail(*sources: object) -> str:
    """Motivo legible de una corrida sin cifra: razón, nota o aviso declarados."""
    for source in sources:
        if not isinstance(source, dict):
            continue
        for container in (source, source.get("trace")):
            if not isinstance(container, dict):
                continue
            for key in ("reason", "notice"):
                value = container.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            notes = container.get("scenario_notes")
            if isinstance(notes, dict):
                expected_note = notes.get("expected")
                if isinstance(expected_note, str) and expected_note.strip():
                    return expected_note.strip()
    return ""


def _estimated_inputs(payload: object) -> tuple[str, ...]:
    """Metricas del puente que la corrida tomó por cruce de fuentes."""
    if not isinstance(payload, dict):
        return ()
    items = payload.get("estimated_inputs") or []
    return tuple(str(i.get("metric")) for i in items if isinstance(i, dict) and i.get("metric"))


WARNING_MAX_ITEMS = 6
WARNING_MAX_CHARS = 240


def _engine_warnings(payload: object) -> tuple[str, ...]:
    """Detalles de los avisos que el motor dejó en su resultado (texto ya en español).

    Solo cuentan los ``detail`` de tipo texto no vacío; se deduplican (orden de
    aparición), se recortan a ``WARNING_MAX_CHARS`` y se limitan a ``WARNING_MAX_ITEMS``.
    """
    if not isinstance(payload, dict):
        return ()
    items = payload.get("warnings") or []
    if not isinstance(items, list):
        return ()
    out: list[str] = []
    for item in items:
        detail = item.get("detail") if isinstance(item, dict) else None
        if not isinstance(detail, str):
            continue
        text = detail.strip()[:WARNING_MAX_CHARS].rstrip()
        if text and text not in out:
            out.append(text)
        if len(out) >= WARNING_MAX_ITEMS:
            break
    return tuple(out)


def _plausibility_warning(payload: object) -> dict | None:
    """Aviso de banda del resultado del motor, saneado (nunca inventado)."""
    if not isinstance(payload, dict):
        return None
    warning = payload.get("plausibility_warning")
    if not isinstance(warning, dict):
        return None
    message = warning.get("message_es")
    ratio = warning.get("ratio_to_price")
    if not isinstance(message, str) or not message.strip():
        return None
    code = warning.get("code")
    out: dict = {
        "code": code if code in (
            "fair_value_far_from_price", PLAUSIBILITY_REVIEW_BLOCKER,
            "plausibility_explicit_review_approved",
        ) else "fair_value_far_from_price",
        "message_es": message.strip()[:400],
    }
    if isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and math.isfinite(ratio):
        out["ratio_to_price"] = float(ratio)
    for key in ("band", "plausibility_band"):
        band = warning.get(key)
        if (isinstance(band, (list, tuple)) and len(band) == 2
                and all(isinstance(x, (int, float)) and math.isfinite(x) for x in band)):
            out[key] = [float(band[0]), float(band[1])]
    figures = warning.get("figures")
    if isinstance(figures, list):
        clean = [
            {"figure": str(item["figure"]), "ratio_to_price": float(item["ratio_to_price"])}
            for item in figures
            if isinstance(item, dict)
            and item.get("figure") in ("esperado", "base")
            and isinstance(item.get("ratio_to_price"), (int, float))
            and math.isfinite(item["ratio_to_price"])
        ]
        if clean:
            out["figures"] = clean
    return out


def _comparable_price(payload: object) -> float | None:
    """Precio comparable de la corrida, saneado (nunca un sustituto nuevo).

    ValuationService limpia current_price cuando no puede comparar divisa/
    base; en ese caso la banda no se calcula (BRM-04 sin inventar precio).
    """
    if not isinstance(payload, dict):
        return None
    raw = payload.get("current_price")
    return None if isinstance(raw, bool) else _positive(raw)


def _engine_plausibility_warning(payload: dict, listed_value: float) -> dict | None:
    """Compare the canonical listed value to its own run's comparable price.

    ValuationService converts comparable amounts to listing currency and
    clears current_price when it cannot compare them. Never substitute a newer
    quote or use the raw ordinary-share value for an ADR.
    """
    legacy = _plausibility_warning(payload)
    raw_price = payload.get("current_price")
    price = None if isinstance(raw_price, bool) else _positive(raw_price)
    if price is None:
        return legacy
    if legacy and legacy.get("code") in (
        PLAUSIBILITY_REVIEW_BLOCKER, "plausibility_explicit_review_approved"
    ):
        # Dentro de 0,2x–5x pero fuera de ⅓x–3x: el aviso de revisión
        # del motor es el motivo que viaja, no se descarta por plausible.
        return legacy
    if guarded_upside(listed_value, price)[1] != REASON_RATIO_OUT_OF_BAND:
        return None
    ratio = listed_value / price
    warning = {
        "code": "fair_value_far_from_price",
        "band": list(FAIR_VALUE_RATIO_BAND),
        "message_es": "El valor del motor está fuera de la banda 0,2x–5x frente al precio.",
    }
    if math.isfinite(ratio):
        warning["ratio_to_price"] = ratio
    return warning


def _explicit_review_of(payload: object, value: float) -> bool:
    """Revisión explícita registrada y válida para valor y base.

    Misma validación fail-closed del motor (quién, cuándo, ratio que
    cuadra con cada cifra fuera de banda); una etiqueta sin piezas en
    el payload persistido no desbloquea nada en la lectura canónica.
    """
    if not isinstance(payload, dict):
        return False
    price = _comparable_price(payload)
    if price is None:
        return False
    base = _base_expected(payload, payload.get("base_value"), payload.get("expected_value"))["base_value"]
    ratios = [
        figure / price
        for figure in (value, base)
        if figure is not None and figure > 0
        and ratio_outside_band(figure / price, EXPLICIT_REVIEW_RATIO_BAND)
    ]
    if not ratios:
        return False
    return explicit_review_approved(payload, ratios) is not None


def _method_label(payload: object) -> str | None:
    """Etiqueta del método con que el motor estimó la cifra (si la hay)."""
    if not isinstance(payload, dict):
        return None
    label = payload.get("valuation_label")
    return str(label) if isinstance(label, str) and label else None


def _engine_value(payload: object) -> float | None:
    if not isinstance(payload, dict):
        return None
    return listed_value(payload, fallback=payload)


def _insufficient_reason(detail: str, missing: tuple[str, ...], *, as_of: date | None = None, blockers: tuple[str, ...] = ()) -> str:
    """Localize the wrapper, keeping a persisted free-text reason verbatim."""
    english = current_language() == "en"
    parts = [detail] if detail else []
    if missing:
        parts.append(("missing " if english else "faltan ") + ", ".join(missing))
    if blockers:
        parts.append(("publication blockers: " if english else "bloqueos de publicación: ") + ", ".join(blockers))
    detail = "; ".join(parts)
    if not detail:
        detail = (
            "the engine could not calculate a value with the available data"
            if english else "el motor no pudo calcular un valor con los datos disponibles"
        )
    when = (
        (" from " if english else " del ") + readable_date(as_of, "en" if english else "es")
        if as_of else ""
    )
    prefix = (
        f"The latest engine valuation{when} produced no value"
        if english else f"La última valoración del motor{when} no dio cifra"
    )
    return f"{prefix}: {detail}."


def _engine_block(model: ValuationModel) -> EngineBlock:
    """Por que la ultima corrida ``insufficient_data`` no sirvio cifra.

    Los inputs que faltan y el motivo los escribio el motor en el
    ``calculation_trace`` al persistir (``insufficient_result``); se leen tal
    cual, nunca se reconstruyen aqui.
    """
    trace = model.calculation_trace if isinstance(model.calculation_trace, dict) else {}
    missing = tuple(str(item) for item in trace.get("missing_inputs") or [] if item)
    blockers = _blockers_of(trace)
    detail = _block_detail(trace)
    as_of = _as_date(model.created_at)
    # En quema_de_caja el veredicto del motor (dato reportado) es el motivo;
    # no se sustituye por la lista de inputs que faltan.
    is_quema = str(model.status) == "quema_de_caja"
    return EngineBlock(
        # quema_de_caja viaja con su nombre: es un veredicto con dato, no un hueco.
        kind=str(model.status),
        reason=_insufficient_reason(detail, () if is_quema else missing, as_of=as_of, blockers=blockers),
        missing_inputs=missing,
        as_of=as_of,
        blockers=blockers,
    )


def shared_final_valuation_models(
    db: Session, company_ids: Iterable[int]
) -> dict[int, ValuationModel]:
    """Último ``ValuationModel`` en estado ``final`` de cualquier tenant (solo lectura)."""
    ids = list(company_ids)
    if not ids or session_tenant_id(db) is None:
        return {}
    # Solo modelos ``final`` publicados por el motor son compartibles entre
    # tenants; nunca borradores (``draft``) ni ``insufficient_data`` ajenos.
    # A22 rendimiento: solo el ultimo final por empresa (ventana), no
    # todos los finales de todos los tenants hidratados para descartar
    # en Python en cada lectura por lotes.
    ranked = select(
        ValuationModel.id,
        func.row_number().over(
            partition_by=ValuationModel.company_id,
            order_by=(ValuationModel.created_at.desc(), ValuationModel.id.desc()),
        ).label("rank"),
    ).where(
        ValuationModel.company_id.in_(ids),
        ValuationModel.status == "final",
    ).subquery()
    shared_candidates = db.scalars(
        select(ValuationModel)
        .join(ranked, ValuationModel.id == ranked.c.id)
        .where(ranked.c.rank == 1)
        .execution_options(include_all_tenants=True)
    ).all()
    shared_by_company: dict[int, ValuationModel] = {}
    for model in shared_candidates:
        shared_by_company.setdefault(int(model.company_id), model)
    return shared_by_company


def published_theses_with_shared_fallback(
    db: Session, company_ids: Iterable[int]
) -> tuple[dict[int, ThesisVersion], set[int]]:
    """Tesis vigente = última PUBLICADA propia, o compartida en solo lectura si falta.

    Devuelve ``(publicadas_por_empresa, empresas_solo_borrador_propio)``.
    Una tesis publicada propia siempre prevalece sobre una compartida de otro
    tenant; los borradores ajenos nunca se comparten.
    """
    ids = list(company_ids)
    if not ids:
        return {}, set()
    rows = db.scalars(
        select(ThesisVersion)
        .where(
            ThesisVersion.company_id.in_(ids),
            *tenant_filters(db, ThesisVersion),
        )
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
    ).all()
    published: dict[int, ThesisVersion] = {}
    draft_only: set[int] = set()
    for row in rows:
        cid = int(row.company_id)
        if row.status == "published":
            published.setdefault(cid, row)
        elif cid not in published:
            draft_only.add(cid)
    missing_ids = [cid for cid in ids if cid not in published]
    if missing_ids and session_tenant_id(db) is not None:
        shared_rows = db.scalars(
            select(ThesisVersion)
            .where(
                ThesisVersion.company_id.in_(missing_ids),
                ThesisVersion.status == "published",
            )
            .order_by(
                ThesisVersion.company_id,
                desc(ThesisVersion.version),
                desc(ThesisVersion.updated_at),
                desc(ThesisVersion.id),
            )
            .execution_options(include_all_tenants=True)
        ).all()
        for row in shared_rows:
            if valuation_uses_inferred_inputs(row.valuation_basis):
                continue
            cid = int(row.company_id)
            if cid not in published:
                published[cid] = row
                draft_only.discard(cid)
    return published, draft_only


def publishable_models_with_shared_fallback(
    db: Session, company_ids: Iterable[int]
) -> dict[int, FundamentalModelVersion]:
    """Modelo vigente = última versión publicable propia o compartida en solo lectura."""
    ids = list(company_ids)
    if not ids:
        return {}
    rows = db.scalars(
        select(FundamentalModelVersion)
        .where(
            FundamentalModelVersion.company_id.in_(ids),
            *tenant_filters(db, FundamentalModelVersion),
        )
        .order_by(FundamentalModelVersion.company_id, FundamentalModelVersion.version.desc())
    ).all()
    publishable: dict[int, FundamentalModelVersion] = {}
    for row in rows:
        if row.publishable:
            publishable.setdefault(int(row.company_id), row)
    missing_ids = [cid for cid in ids if cid not in publishable]
    if missing_ids and session_tenant_id(db) is not None:
        shared_rows = db.scalars(
            select(FundamentalModelVersion)
            .where(
                FundamentalModelVersion.company_id.in_(missing_ids),
                FundamentalModelVersion.publishable.is_(True),
            )
            .order_by(
                FundamentalModelVersion.company_id,
                desc(FundamentalModelVersion.version),
                desc(FundamentalModelVersion.created_at),
                desc(FundamentalModelVersion.id),
            )
            .execution_options(include_all_tenants=True)
        ).all()
        for row in shared_rows:
            publishable.setdefault(int(row.company_id), row)
    return publishable


def persisted_engine_readings(
    db: Session, company_ids: Iterable[int], *, gaps: dict[int, EngineGap] | None = None
) -> tuple[dict[int, Candidate], dict[int, EngineBlock]]:
    """Última corrida PERSISTIDA del motor por empresa (lectura barata, por lotes).

    No recalcula: la watchlist pide hasta 60 tickers y el motor completo por
    ticker es caro. Para un solo ticker, ``resolve_fair_value(live=True)``.

    La ultima corrida manda SEA CUAL SEA SU ESTADO: si es
    ``insufficient_data`` no se resucita el numero de una corrida anterior
    (un borrador viejo seguia sirviendose como «motor orientativo»); la
    empresa queda sin candidato y con su :class:`EngineBlock`. La caducidad
    de los borradores orientativos se aplica en ``choose`` (misma regla para
    la via por lotes y la individual).

    ``gaps`` (opcional) recibe, por empresa sin candidato ni bloqueo, por qué el motor no aporta cifra
    (:class:`EngineGap`: sin corrida guardada, corrida sin resultado, valor no positivo o ADR sin valor cotizado).
    """
    ids = list(company_ids)
    if not ids:
        return {}, {}
    ranked = select(
        ValuationModel.id,
        func.row_number().over(
            partition_by=ValuationModel.company_id, order_by=ValuationModel.version.desc()
        ).label("rank"),
    ).where(
        ValuationModel.company_id.in_(ids),
        ValuationModel.status.in_(("final", "draft", "insufficient_data", "quema_de_caja")),
        *tenant_filters(db, ValuationModel),
    ).subquery()
    own_models = list(
        db.scalars(
            select(ValuationModel)
            .join(ranked, ValuationModel.id == ranked.c.id)
            .where(ranked.c.rank == 1)
        ).all()
    )
    own_cids = {int(model.company_id) for model in own_models}
    missing_cids = [cid for cid in ids if cid not in own_cids]
    shared_models = list(shared_final_valuation_models(db, missing_cids).values())
    models = own_models + shared_models
    if not models:
        if gaps is not None:
            gaps.update({int(company_id): EngineGap(kind=ENGINE_GAP_NO_RUN) for company_id in ids})
        return {}, {}
    # quema_de_caja es un veredicto con valores None: bloquea como el N/D y
    # NUNCA entra en own_by_model (sus outputs nulos no son cifras).
    blocks = {
        int(model.company_id): _engine_block(model)
        for model in own_models
        if model.status in ("insufficient_data", "quema_de_caja")
    }
    own_by_model = {
        model.id: model
        for model in own_models
        if model.status not in ("insufficient_data", "quema_de_caja")
    }
    shared_by_model = {model.id: model for model in shared_models}
    by_model = {**own_by_model, **shared_by_model}
    from app.services.fair_value_projection import output_reading_statement, reading_payload

    outputs = []
    if own_by_model:
        outputs.extend(db.execute(output_reading_statement(db, list(own_by_model))).all())
    if shared_by_model:
        outputs.extend(
            db.execute(
                output_reading_statement(db, list(shared_by_model)).execution_options(
                    include_all_tenants=True
                )
            ).all()
        )
    out: dict[int, Candidate] = {}
    payload_gaps: dict[int, str] = {}
    for output in outputs:
        model = by_model[output[0]]
        company_id = int(model.company_id)
        if company_id in out:
            continue
        payload = reading_payload(output)
        value = _engine_value(payload)
        if value is None:
            adr = bool(payload.get("adr_ratio")) and not isinstance(payload.get("listed_share_values"), dict)
            payload_gaps.setdefault(company_id, ENGINE_GAP_ADR if adr else ENGINE_GAP_NON_POSITIVE)
            continue
        out[company_id] = Candidate(
            value=value,
            as_of=_as_date(model.created_at),
            publishable=model.status == "final",
            estimated_inputs=_estimated_inputs(payload),
            method_label=_method_label(payload),
            warnings=_engine_warnings(payload),
            plausibility_warning=_engine_plausibility_warning(payload, value),
            comparable_price=_comparable_price(payload),
            **_candidate_units(payload),
            **_scenario_range(payload, payload.get("bear_value"), payload.get("bull_value")),
            **_base_expected(payload, payload.get("base_value"), payload.get("expected_value")),
            publication_blockers=_blockers_of(payload),
            explicit_review=_explicit_review_of(payload, value),
        )
    if gaps is not None:
        models_by_company = {int(model.company_id): model for model in models}
        for company_id in ids:
            if company_id in out or company_id in blocks:
                continue
            model = models_by_company.get(company_id)
            if model is None:
                gaps[company_id] = EngineGap(kind=ENGINE_GAP_NO_RUN)
            else:
                gaps[company_id] = EngineGap(
                    kind=payload_gaps.get(company_id, ENGINE_GAP_NO_OUTPUT), as_of=_as_date(model.created_at)
                )
    return out, blocks


def persisted_engine_candidates(db: Session, company_ids: Iterable[int]) -> dict[int, Candidate]:
    """Solo los candidatos de :func:`persisted_engine_readings` (contrato previo)."""
    candidates, _blocks = persisted_engine_readings(db, company_ids)
    return candidates


def resolve_fair_values(
    db: Session, companies: Iterable[Company], *, today: date | None = None,
    live_missing_limit: int = 0,
) -> dict[int, dict]:
    """Valor justo por empresa (por lotes).

    Por defecto no recalcula el motor: sirve lo persistido. Con
    ``live_missing_limit > 0`` (cartera: las posiciones del propio usuario,
    1 de 7 con valor justo en la auditoría) deriva en vivo —desde los
    fundamentales reales ya ingeridos, con la caché Redis del
    single-ticker— hasta ese número de empresas SIN lectura persistida
    utilizable. La cifra derivada conserva su etiqueta y su
    ``publishable``: un orientativo sigue siendo orientativo, nunca se
    promociona por venir de la cartera. Sin fundamentales suficientes el
    motor responde sin valor y la ausencia queda declarada con su motivo.
    """
    companies = list(companies)
    # La ruta declara el límite con Query(0): vía HTTP FastAPI entrega
    # un int, pero una llamada directa (tests, otros servicios) recibe
    # el objeto Query y comparar con 0 explotaba. Se normaliza aquí,
    # en el servicio, con el mismo rango que declara la ruta (0..12).
    if isinstance(live_missing_limit, bool) or not isinstance(live_missing_limit, int):
        live_missing_limit = getattr(live_missing_limit, "default", 0)
    try:
        live_missing_limit = int(live_missing_limit)
    except (TypeError, ValueError):
        live_missing_limit = 0
    live_missing_limit = max(0, min(12, live_missing_limit))
    # Misma cifra que la ficha: si el single-ticker ya calculó la lectura en
    # vivo (cache Redis 15 min), el lote la sirve tal cual en vez de la
    # persistida orientativa de otra fecha (UBER 160,54 «sin publicar» en
    # Cartera frente a 160,13 canónico en ficha, A22). Sin cache no se
    # recalcula por lotes (coste): queda la persistida, fechada en la UI.
    cached_live: dict[int, dict] = {}
    try:
        import json as _json

        from app.core.cache import _redis_client

        client = _redis_client()
        if client is not None:
            for company in companies:
                raw = client.get(_live_cache_key(db, company) + ":canonical-v5")
                if raw is not None:
                    cached_live[int(company.id)] = _json.loads(raw)
    except Exception:  # noqa: BLE001 - cache best-effort, fail-open
        cached_live = {}
    ids = [int(company.id) for company in companies]
    thesis_gaps: dict[int, str] = {}
    engine_gaps: dict[int, EngineGap] = {}
    theses = thesis_candidates(db, ids, gaps=thesis_gaps)
    unpublished = latest_unpublished_thesis_versions(db, ids)
    engines, blocks = persisted_engine_readings(db, ids, gaps=engine_gaps)
    out: dict[int, dict] = {}
    for company in companies:
        company_id = int(company.id)
        reading = choose(
            theses.get(company_id),
            engines.get(company_id),
            today=today,
            engine_block=blocks.get(company_id),
            absence=_no_candidate_reason(
                thesis_gaps.get(company_id), engine_gaps.get(company_id, EngineGap(kind=ENGINE_GAP_NO_RUN))
            ),
            unpublished_thesis_version=unpublished.get(company_id),
        )
        reading["ticker"] = str(company.ticker).upper()
        out[company_id] = cached_live.get(company_id) or _canonical_projection(
            reading, company, theses.get(company_id), engines.get(company_id))
    if live_missing_limit > 0:
        derived = 0
        for company in companies:
            if derived >= live_missing_limit:
                break
            company_id = int(company.id)
            current = out[company_id]
            # Misma regla que el single-ticker: una lectura publicable y
            # vigente ya es la canónica; derivar solo rellena ausencias o
            # mejora orientativas/caducadas, nunca crea una cifra rival.
            if current.get("value") is not None and current.get("publishable") and not current.get("stale"):
                continue
            derived += 1
            try:
                live = resolve_fair_value_cached(db, company, live=True)
            except Exception:  # noqa: BLE001 - derivar nunca rompe el lote
                logger.warning(
                    "fair value: derivación en vivo falló para %s",
                    company.ticker, exc_info=True,
                )
                continue
            # La lectura en vivo ES la de la ficha (misma precedencia en
            # resolve_fair_value, con su fallback a lo persistido si el
            # recálculo no da cifra): si trae cifra manda sobre cualquier
            # lectura no publicable vigente, también orientativa contra
            # orientativa. Antes solo sustituía ausencias o si era
            # publicable, y Cartera servía el orientativo persistido de
            # otra corrida mientras la ficha enseñaba el orientativo
            # recién calculado: misma etiqueta, cifra distinta. Si ambas
            # son ausencia, manda el motivo en vivo (el más fresco: p. ej.
            # inputs que faltan hoy, no el hueco de la corrida guardada);
            # si la en vivo no da cifra y la persistida sí, se conserva la
            # persistida, como hace el fallback del single-ticker.
            if live.get("value") is not None or current.get("value") is None:
                out[company_id] = live
    return out


# TTL de la cache Redis del recalculo "live" por ticker. 15 min: la ventana
# mas corta que colapsa las cargas repetidas de Inicio (el sondeo de
# oportunidades reprobando la MISMA lista de candidatas estables intradia,
# medido 31-oct: POST del bundle de 6.959 ms en Vercel) sin cambiar la
# semantica del dato: el recalculo lee fundamentales/KPIs persistidos
# (ingesta diaria) y la ultima cotizacion en BD; la lectura por lotes
# (/fair-value) ya sirve SOLO lo persistido, asi que 15 min de margen sobre
# el single-ticker queda dentro de lo que la UI ya muestra en otras pantallas.
# Una tesis publicada dentro de la ventana puede tardar <=15 min en verse;
# la ingesta nueva idem. Sin invalidacion explicita: el TTL se autocorrige.
FAIR_VALUE_LIVE_CACHE_TTL_SECONDS = 15 * 60


def _live_cache_key(db: Session, company: Company) -> str:
    tenant = db.info.get("tenant_id")
    return f"fair_value_live:{tenant}:{int(company.id)}:{current_language()}:{date.today().isoformat()}"


def resolve_fair_value_cached(
    db: Session, company: Company, *, live: bool = True, ttl: int = FAIR_VALUE_LIVE_CACHE_TTL_SECONDS,
    decision_units: bool = False,
) -> dict:
    """resolve_fair_value con cache Redis por (tenant, empresa, dia).

    El camino live recalcula el motor cuando no hay tesis fresca
    (ValuationService().value_company, el coste real); la cache evita
    recalcular lo mismo en cada carga de Inicio/watchlist. Fail-open: con
    Redis caido se calcula igual y no se propaga la excepcion. La respuesta
    cacheada y la recien calculada pasan por el mismo ciclo JSON.
    """
    import json as _json

    from app.core.cache import _redis_client  # precedente: connectors/alpha_vantage

    client = None
    key = None
    try:
        client = _redis_client()
        if client is not None:
            key = _live_cache_key(db, company) + ":canonical-v5"
            raw = client.get(key)
            if raw is not None:
                return _json.loads(raw)
    except Exception:  # noqa: BLE001 - cache best-effort, fail-open
        client, key = None, None
    reading = (resolve_fair_value(db, company, live=live, decision_units=True) if decision_units
               else resolve_fair_value(db, company, live=live))
    if client is not None and key is not None:
        try:
            client.set(key, _json.dumps(reading, default=str), ex=max(int(ttl), 1))
        except Exception:  # noqa: BLE001 - no cachear nunca rompe la lectura
            logger.warning("fair value: escritura cache Redis fallo; se devuelve el calculo", exc_info=True)
    return reading


def _live_engine_as_of(result: dict, today: date) -> date:
    """Fecha de frescura de una corrida live del motor.

    Recalcular hoy no convierte en «de hoy» un precio guardado de hace
    semanas: si la traza declara ``price_as_of`` anterior a hoy (MSFT:
    precio del 20-nov servido el 14-dic), la lectura se fecha con ese
    precio y la ficha pinta «hace N días», nunca «de hoy». Sin fecha de
    precio declarada, la corrida es de hoy.
    """
    trace = result.get("trace") if isinstance(result, dict) else None
    raw = trace.get("price_as_of") if isinstance(trace, dict) else None
    if isinstance(raw, str):
        try:
            price_date = date.fromisoformat(raw[:10])
        except ValueError:
            price_date = None
        if price_date is not None and price_date < today:
            return price_date
    return today


def resolve_fair_value(
    db: Session, company: Company, *, live: bool = True, today: date | None = None, decision_units: bool = False
) -> dict:
    """Valor justo de un ticker. Con ``live`` recalcula el motor si hace falta.

    El motor solo se calcula cuando la tesis no basta por sí sola (no hay tesis
    vigente), para no pagar el cálculo completo cuando no va a ganar.
    """
    today = today or date.today()
    thesis_gaps: dict[int, str] = {}
    thesis = thesis_candidates(db, [int(company.id)], gaps=thesis_gaps).get(int(company.id))
    unpublished_version = latest_unpublished_thesis_versions(
        db, [int(company.id)]
    ).get(int(company.id))
    engine: Candidate | None = None
    block: EngineBlock | None = None
    engine_gap: EngineGap = EngineGap(kind=ENGINE_GAP_NO_RUN)
    thesis_fresh = (
        thesis is not None
        and thesis.as_of is not None
        and (today - thesis.as_of).days <= THESIS_MAX_AGE_DAYS
    )
    # Tesis vigente por antigüedad pero desplazada (inputs más nuevos o motor
    # de otra versión): el motor se recalcula en vivo para disputarle la cifra.
    thesis_displaced = thesis is not None and thesis_fresh and (
        thesis.inputs_fresh is False or thesis.model_current is False
    )
    # Una sola cifra canónica: si la lectura PERSISTIDA (la que sirven el
    # lote de cartera/watchlist/screener y el resumen) ya es publicable y
    # vigente, el single-ticker sirve ESA, no un recálculo en vivo rival
    # (UBER 188 en una pantalla frente a 160 en otra: dos corridas del
    # motor con la misma etiqueta «valor justo»). El recálculo en vivo
    # solo rellena o mejora una lectura ausente, orientativa o caducada,
    # y esa lectura derivada queda en la caché compartida que el lote ya
    # lee (``cached_live`` en ``resolve_fair_values``).
    persisted_engine: Candidate | None = None
    persisted_block: EngineBlock | None = None
    if live and (not thesis_fresh or thesis_displaced):
        persisted_gaps: dict[int, EngineGap] = {}
        persisted_engines, persisted_blocks = persisted_engine_readings(
            db, [int(company.id)], gaps=persisted_gaps
        )
        persisted_engine = persisted_engines.get(int(company.id))
        persisted_block = persisted_blocks.get(int(company.id))
        persisted_reading = choose(
            thesis,
            persisted_engine,
            today=today,
            engine_block=persisted_block,
            absence=_no_candidate_reason(
                thesis_gaps.get(int(company.id)),
                persisted_gaps.get(int(company.id), EngineGap(kind=ENGINE_GAP_NO_RUN)),
            ),
            unpublished_thesis_version=unpublished_version,
        )
        if persisted_reading.get("value") is not None and persisted_reading.get("publishable") and not persisted_reading.get("stale"):
            persisted_reading["ticker"] = str(company.ticker).upper()
            return _canonical_projection(persisted_reading, company, thesis, persisted_engine)
    if not thesis_fresh or thesis_displaced:
        if live:
            from app.services.valuation_service import ValuationService

            try:
                result = ValuationService().value_company(db, company)
            except Exception:  # noqa: BLE001 - un motor caído degrada a «sin valor»
                logger.warning("fair value: el motor falló al calcular %s", company.ticker, exc_info=True)
                result = {}
                engine_gap = EngineGap(kind=ENGINE_GAP_FAILED)
            else:
                engine_gap = EngineGap(
                    kind=ENGINE_GAP_ADR
                    if isinstance(result, dict) and result.get("adr_ratio")
                    and not isinstance(result.get("listed_share_values"), dict)
                    else ENGINE_GAP_NO_VALUE_LIVE
                )
            value = _engine_value(result)
            if value is not None:
                engine = Candidate(
                    value=value,
                    as_of=_live_engine_as_of(result, today),
                    publishable=bool(result.get("publishable")),
                    warnings=_engine_warnings(result),
                    plausibility_warning=_engine_plausibility_warning(result, value),
                    comparable_price=_comparable_price(result),
                    **_candidate_units(result),
                    **_scenario_range(result, result.get("bear_value"), result.get("bull_value")),
                    **_base_expected(result, result.get("base_value"), result.get("expected_value")),
                    publication_blockers=_blockers_of(result),
                    explicit_review=_explicit_review_of(result, value),
                )
            elif result.get("status") in ("insufficient_data", "quema_de_caja"):
                # El motor respondio: con los datos actuales no hay cifra (o hay
                # veredicto de quema de caja). La razon viaja con el «Sin valor justo».
                raw_trace = result.get("trace")
                trace = raw_trace if isinstance(raw_trace, dict) else {}
                missing = tuple(
                    str(item)
                    for item in result.get("missing_inputs") or trace.get("missing_inputs") or []
                    if item
                )
                detail = _block_detail(result)
                blockers = _blockers_of(result)
                is_quema = result.get("status") == "quema_de_caja"
                block = EngineBlock(
                    # quema_de_caja viaja con su nombre: veredicto, no hueco.
                    kind=str(result.get("status")),
                    reason=_insufficient_reason(detail, () if is_quema else missing, blockers=blockers),
                    missing_inputs=missing,
                    as_of=today,
                    blockers=blockers,
                )
        else:
            engine_gaps: dict[int, EngineGap] = {}
            engines, blocks = persisted_engine_readings(db, [int(company.id)], gaps=engine_gaps)
            engine = engines.get(int(company.id))
            block = blocks.get(int(company.id))
            engine_gap = engine_gaps.get(int(company.id), engine_gap)
    reading = choose(
        thesis,
        engine,
        today=today,
        engine_block=block,
        absence=_no_candidate_reason(thesis_gaps.get(int(company.id)), engine_gap),
        unpublished_thesis_version=unpublished_version,
    )
    if reading.get("value") is None and persisted_engine is not None:
        # El recálculo no dio cifra utilizable: no se esconde la lectura
        # persistida que el lote sigue sirviendo (misma cifra en todas).
        fallback = choose(
            thesis, persisted_engine, today=today, engine_block=persisted_block,
            absence=_no_candidate_reason(thesis_gaps.get(int(company.id)), engine_gap),
            unpublished_thesis_version=unpublished_version,
        )
        if fallback.get("value") is not None:
            reading = fallback
            engine = persisted_engine
    reading["ticker"] = str(company.ticker).upper()
    # ``decision_units`` se conserva por compatibilidad de la API, pero ya
    # no cambia la lectura: hay UNA sola proyección canónica (A21).
    _ = decision_units
    return _canonical_projection(reading, company, thesis, engine)
