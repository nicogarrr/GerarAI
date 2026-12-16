"""Sello Lean 4 de una tesis publicada (Fases 1-3, tras flag apagado).

La aprobación compila el fichero de forma síncrona si se activa uno de
los dos flags. El sello solo cubre la aritmética de los escenarios
persistidos: pesos, orden y esperado. Ni el precio de mercado, ni los
supuestos ni el cumplimiento de una regla se validan contra el mundo real.

Fase 2 (flag propio): una version que no compila no se publica.
Fase 3: cada experto puede formalizar su conjunto rival de supuestos; el
disenso queda como hipotesis alternativa compilada, nunca mezclada.

Toolchain: Lean 4.36 via elan, sin Mathlib. Primera instalacion medida
2026-12-12: 11,5 min y ~2,7 GB en ~/.elan bajo carga; compilar una tesis
cuesta ~0,7 s de CPU. En produccion solo si la VM lo aguanta sin degradar
readiness; si el binario no existe, verify devuelve compiled=False con el
motivo y no hay sello (fail-closed, sin inventar verificacion).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

SEAL_LABEL_ES = "Aritmética y lógica verificadas, supuestos a la vista (Lean 4)"
SEAL_LABEL_EN = "Arithmetic and logic verified, assumptions in plain sight (Lean 4)"
# Presupuesto TOTAL (sonda --version + compilación) del sello opcional.
# Antes eran 120 s de compilación más 10 s de sonda en el camino síncrono
# de aprobación: en la VM ARM64 bajo carga eso retenía la publicación
# aunque el sello no bloquea. Medido: la plantilla v2 compila en ~0,4 s;
# 15 s deja margen amplio y el techo duro impide reabrir el bloqueo por env.
LEAN_TIMEOUT_SECONDS = 15.0
LEAN_MAX_TIMEOUT_SECONDS = 30.0
LEAN_PROBE_TIMEOUT_SECONDS = 5.0
PROOF_SCHEMA = 2
# Esquema 3: mismos teoremas que el 2, pero los pesos no salen de
# ``scenario_probabilities`` de la tesis sino de la traza del motor que
# produjo bear/base/bull/esperado. Diagnóstico 2026-12-16 del histórico:
# las 555 tesis formalizables publicadas hasta el 2026-12-09 persistían
# valores y esperado del motor (standard_dcf en 553) con probabilidades
# del modelo a largo plazo, así que Σ p·valor no reproducía el esperado
# (0/555 a medio céntimo; mediana |dif.| 3,7 %). Las probabilidades del
# motor, guardadas en ``valuation_models.calculation_trace``, sí cuadran
# (554/554, dif. máxima 8,1e-5). El fichero v3 lo declara en su cabecera
# y el sello guarda los pesos usados: supuestos a la vista, sin relajar
# ninguna proposición.
RECOVERED_PROOF_SCHEMA = 3
PROBABILITY_SOURCE_THESIS = "thesis"
PROBABILITY_SOURCE_ENGINE_TRACE = "valuation_trace"
_WEIGHT_SCALE = 10**18  # denominador común; no se renormaliza ni se redondea
_MONEY_SCALE = 10_000  # Numeric(20, 4) de ThesisVersion
_FLOAT_SLACK = 1_000  # 10^-15 sobre un peso 1, solo para floats de JSON
_OPERATORS = {">", "<", ">=", "<=", "==", "!="}
_SAFE = re.compile(r"[^A-Za-z0-9_]")


@dataclass(frozen=True)
class LeanScenario:
    name: str
    # Se conserva la API de céntimos/por mil, sin truncar subunidades.
    value_cents: int | Decimal
    prob_permil: int | Decimal


@dataclass(frozen=True)
class LeanInvalidationRule:
    metric: str
    operator: str
    threshold_scaled: int  # umbral x10000, entero exacto
    description: str = ""


@dataclass(frozen=True)
class LeanThesisInput:
    ticker: str
    version: int
    currency: str
    price_cents: int | Decimal | None
    scenarios: tuple[LeanScenario, ...]
    expected_cents: int | Decimal
    invalidation_rules: tuple[LeanInvalidationRule, ...] = ()
    hypothesis: str = ""
    evidence_identity: str = ""
    float_roundoff: bool = False
    probability_source: str = PROBABILITY_SOURCE_THESIS
    valuation_model_id: int | None = None

    def canonical(self) -> dict[str, Any]:
        return {
            **({"float_roundoff": True} if self.float_roundoff else {}),
            # Solo en el esquema recuperado: la identidad v2 no cambia.
            **(
                {
                    "probability_source": self.probability_source,
                    "valuation_model_id": self.valuation_model_id,
                }
                if self.probability_source != PROBABILITY_SOURCE_THESIS
                else {}
            ),
            "ticker": self.ticker,
            "version": self.version,
            "currency": self.currency,
            "price_cents": self.price_cents,
            "scenarios": [
                {"name": s.name, "value_cents": s.value_cents, "prob_permil": s.prob_permil}
                for s in self.scenarios
            ],
            "expected_cents": self.expected_cents,
            "invalidation_rules": [
                {"metric": r.metric, "operator": r.operator, "threshold_scaled": r.threshold_scaled}
                for r in self.invalidation_rules
            ],
        }


@dataclass(frozen=True)
class LeanVerification:
    compiled: bool
    sha256: str
    error: str | None = None
    duration_ms: int = 0
    lean_version: str | None = None


def evidence_identity(inp: LeanThesisInput) -> str:
    """Identidad estable de la evidencia: misma tesis, misma identidad.

    Las cifras y reglas identifican el material formalizado. El hash por sí
    solo no prueba que las hipótesis sean verdaderas ni que una regla se active.
    """
    raw = json.dumps(inp.canonical(), default=str, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _archive_cents(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _archive_permil(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite() or dec < 0:
        return None
    # Acepta fraccion (0.25) o porcentaje (25): >1 se lee como %.
    if dec > 1:
        dec = dec / 100
    return int((dec * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _exact(value: Any, *, places: int, maximum: int) -> Decimal | None:
    """Limita la escala antes de multiplicar. Nunca redondea un valor aceptado."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite() or number.copy_abs() > maximum:
            return None
        fixed = number.quantize(Decimal(1).scaleb(-places))
    except (InvalidOperation, ValueError):
        return None
    return fixed if fixed == number else None


def _compact(value: Decimal) -> int | Decimal:
    return int(value) if value == int(value) else value.normalize()


def _cents(value: Any) -> int | Decimal | None:
    number = _exact(value, places=4, maximum=10**16)
    return _compact(number * 100) if number is not None else None


def _weights(probs: dict) -> tuple[dict[str, int | Decimal], bool] | None:
    """Una unidad para los tres pesos. Un 1 junto a 49 y 50 significa 1 %."""
    parsed: dict[str, Decimal] = {}
    for key in ("bear", "base", "bull"):
        value = _exact(probs.get(key), places=18, maximum=100)
        if value is None or value < 0:
            return None
        parsed[key] = value
    percent = any(value > 1 for value in parsed.values())
    weights: dict[str, int | Decimal] = {}
    for key, value in parsed.items():
        units = value * (_WEIGHT_SCALE // 100 if percent else _WEIGHT_SCALE)
        if units != int(units):
            return None
        weights[key] = _compact(value * (10 if percent else 1000))
    # No aplicamos tolerancia a decimales aportados como texto. Para los
    # modelos que calculan con float, la cota también se prueba en Lean.
    roundoff = (
        all(isinstance(probs[key], (int, float)) for key in weights)
        and any(isinstance(probs[key], float) for key in weights)
        and sum(weights.values()) != 1000
    )
    return weights, roundoff


def from_thesis_version(
    thesis: Any,
    ticker: str,
    *,
    probabilities: dict | None = None,
    probability_source: str = PROBABILITY_SOURCE_THESIS,
    valuation_model_id: int | None = None,
    float_roundoff: bool | None = None,
) -> LeanThesisInput | None:
    """Solo acepta las cifras persistidas que la plantilla puede representar.

    ``probabilities`` sustituye a ``thesis.scenario_probabilities`` solo
    cuando el llamador aporta los pesos del motor que produjo el esperado
    (esquema 3, ver ``RECOVERED_PROOF_SCHEMA``); la procedencia viaja en
    el input, en la identidad de la evidencia y en la cabecera del fichero.
    """
    return _read_input(
        thesis, ticker, archive=False, probabilities=probabilities,
        probability_source=probability_source,
        valuation_model_id=valuation_model_id, float_roundoff=float_roundoff,
    )


def expected_foots(inp: LeanThesisInput) -> bool:
    """Réplica exacta en Python de los teoremas aritméticos de la plantilla.

    Orden, suma de pesos y esperado ponderado a medio céntimo, con la
    misma cota de coma flotante que se prueba en Lean. Sirve para decidir
    sin compilar si unos pesos cuadran con el esperado persistido; el
    sello sigue exigiendo que Lean compile el fichero.
    """
    try:
        values = [Decimal(str(s.value_cents)) for s in inp.scenarios]
        weights = [Decimal(str(s.prob_permil)) for s in inp.scenarios]
        expected = Decimal(str(inp.expected_cents))
    except (InvalidOperation, ValueError):
        return False
    if len(values) == 3 and not values[0] <= values[1] <= values[2]:
        return False
    weight_sum = sum(weights)
    if inp.float_roundoff:
        # _FLOAT_SLACK sobre escalaPeso, en por mil: 1000 / 10^15.
        if abs(weight_sum - 1000) > Decimal(_FLOAT_SLACK) / Decimal(10**15):
            return False
    elif weight_sum != 1000:
        return False
    weighted_cents = sum(w * v for w, v in zip(weights, values, strict=True)) / 1000
    return abs(weighted_cents - expected) <= Decimal("0.5")


def _read_input(
    thesis: Any,
    ticker: str,
    *,
    archive: bool,
    probabilities: dict | None = None,
    probability_source: str = PROBABILITY_SOURCE_THESIS,
    valuation_model_id: int | None = None,
    float_roundoff: bool | None = None,
) -> LeanThesisInput | None:
    raw_probs = probabilities if probabilities is not None else thesis.scenario_probabilities
    probs = raw_probs if isinstance(raw_probs, dict) else {}
    parsed = None if archive else _weights(probs)
    if not archive and parsed is None:
        return None
    cents_of = _archive_cents if archive else _cents
    scenarios = []
    for name, value in (("bear", thesis.bear_value), ("base", thesis.base_value), ("bull", thesis.bull_value)):
        cents = cents_of(value)
        permil = _archive_permil(probs.get(name)) if parsed is None else parsed[0][name]
        if cents is None or permil is None:
            return None
        scenarios.append(LeanScenario(name, cents, permil))
    expected = cents_of(thesis.expected_value)
    if expected is None:
        return None
    rules = []
    for raw in thesis.invalidation_rules or []:
        if not isinstance(raw, dict):
            continue
        metric, operator = str(raw.get("metric") or ""), str(raw.get("operator") or "")
        if not metric or operator not in _OPERATORS:
            continue
        try:
            threshold = Decimal(str(raw.get("threshold")).replace(",", "."))
        except (InvalidOperation, ValueError):
            continue
        if not threshold.is_finite():
            continue
        if not archive and _exact(threshold, places=4, maximum=10**16) is None:
            continue
        rules.append(LeanInvalidationRule(
            metric, operator,
            int((threshold * 10000).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
            str(raw.get("description") or ""),
        ))
    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    inp = LeanThesisInput(
        ticker=ticker,
        version=int(thesis.version or 1),
        currency=str(basis.get("currency") or ("EUR" if archive else "")),
        price_cents=cents_of(thesis.current_price),
        float_roundoff=(
            float_roundoff if float_roundoff is not None
            else parsed[1] if parsed is not None else False
        ),
        probability_source=probability_source,
        valuation_model_id=valuation_model_id,
        scenarios=tuple(scenarios),
        expected_cents=expected,
        invalidation_rules=tuple(rules),
        hypothesis=str(thesis.hypothesis or ""),
    )
    return LeanThesisInput(**{**inp.__dict__, "evidence_identity": evidence_identity(inp)})


def _lean_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _lean_comment(text: str) -> str:
    """Texto persistido dentro de un comentario Lean sin poder cerrarlo.

    Sin esto, una descripcion con «-/» saldria del comentario y el resto
    se compilaria como codigo Lean (inyeccion en el job de verificacion).
    """
    return " ".join(str(text).replace("-/", "- /").replace("/-", "/ -").split())


def _namespace(ticker: str, version: int, suffix: str = "") -> str:
    base = _SAFE.sub("_", ticker).strip("_") or "Tesis"
    return f"GerarAI.{base}.v{version}{suffix}"


def _archived_lines(inp: LeanThesisInput) -> list[str]:
    """Plantilla v1 congelada. Solo para descargar pruebas históricas ya selladas."""
    ident = inp.evidence_identity or evidence_identity(inp)
    lines = [
        "/-",
        f"  Tesis {_lean_comment(inp.ticker)} v{inp.version} formalizada en Lean 4 (sin Mathlib).",
        "  Generado por GerarAI desde la estructura de tesis persistida.",
        "  Prueba coherencia interna; NO prueba que los supuestos sean verdaderos.",
        f"  Identidad de evidencia: {ident}",
        "-/",
        f"namespace {_namespace(inp.ticker, inp.version)}",
        "",
        "structure Escenario where",
        "  valorCent : Int",
        "  probPermil : Nat",
        "deriving Repr",
        "",
        "def contribucion (e : Escenario) : Int := (e.probPermil : Int) * e.valorCent",
        "def esperadoMilicent (es : List Escenario) : Int :=",
        "  es.foldr (fun e acc => contribucion e + acc) 0",
        "def sumaProb (es : List Escenario) : Nat :=",
        "  es.foldr (fun e acc => e.probPermil + acc) 0",
        "",
    ]
    for s in inp.scenarios:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s.name):
            raise ValueError(f"nombre de escenario no valido para Lean: {s.name!r}")
        lines.append(f"def {s.name} : Escenario := ⟨{s.value_cents}, {s.prob_permil}⟩")
    names = ", ".join(s.name for s in inp.scenarios)
    lines += [
        f"def escenarios : List Escenario := [{names}]",
        f"def esperadoPersistidoCent : Int := {inp.expected_cents}",
        f"def identidadEvidencia : String := {_lean_string(ident)}",
        "",
        "/-- Las probabilidades suman el 100 % (1000 por mil). -/",
        "theorem probabilidades_suman : sumaProb escenarios = 1000 := by decide",
        "",
        "/-- El esperado calculado cuadra con el persistido al medio centimo. -/",
        "theorem esperado_cuadra :",
        "    (esperadoMilicent escenarios - 1000 * esperadoPersistidoCent).natAbs ≤ 500 := by decide",
        "",
        "/-- Las contribuciones suman el esperado (atribucion que suma). -/",
        "theorem contribuciones_suman :",
        "    " + " + ".join(f"contribucion {s.name}" for s in inp.scenarios)
        + " = esperadoMilicent escenarios := by decide",
    ]
    if len(inp.scenarios) == 3:
        lines += [
            "",
            "/-- Escenarios ordenados: bajista ≤ central ≤ alcista. -/",
            "theorem escenarios_ordenados :",
            "    bear.valorCent ≤ base.valorCent ∧ base.valorCent ≤ bull.valorCent := by decide",
        ]
    if inp.price_cents is not None:
        lines += [
            "",
            f"def precioCent : Int := {inp.price_cents}",
            "",
            "/-- Break-even derivado: a precio ≤ esperado no hay sobreprecio. -/",
            "theorem breakeven (p : Int) (h : p ≤ esperadoPersistidoCent) :",
            "    ¬ (esperadoPersistidoCent < p) := by omega",
        ]
    return lines


def _units(value: int | Decimal, scale: int) -> int:
    result = Decimal(value) * scale
    if not result.is_finite() or result != int(result):
        raise ValueError("precisión no representable en Lean")
    return int(result)


def _scenario_lines(inp: LeanThesisInput) -> list[str]:
    """Plantilla v2: enteros de punto fijo para los importes y pesos reales."""
    ident = inp.evidence_identity or evidence_identity(inp)
    lines = [
        "/-",
        f"  Tesis {_lean_comment(inp.ticker)} v{inp.version}. Aritmética de escenarios "
        f"(v{RECOVERED_PROOF_SCHEMA if inp.probability_source != PROBABILITY_SOURCE_THESIS else PROOF_SCHEMA}).",
        "  No acredita hipótesis, cotizaciones ni eventos de invalidación.",
        *(
            [
                "  Pesos recuperados de la traza del motor que produjo los valores y el",
                f"  esperado (valuation_models id={inp.valuation_model_id}); las probabilidades",
                "  persistidas en la tesis eran de otro modelo y NO son los pesos probados aquí.",
            ]
            if inp.probability_source != PROBABILITY_SOURCE_THESIS
            else []
        ),
        f"  Identidad de evidencia: {ident}",
        "-/",
        f"namespace {_namespace(inp.ticker, inp.version)}",
        "",
        "structure Escenario where",
        "  valorDiezMilesimas : Int",
        "  peso : Nat",
        "deriving Repr",
        "",
        f"def escalaPeso : Int := {_WEIGHT_SCALE}",
        "def contribucion (e : Escenario) : Int := (e.peso : Int) * e.valorDiezMilesimas",
        "def ponderado (es : List Escenario) : Int :=",
        "  es.foldr (fun e acc => contribucion e + acc) 0",
        "def sumaProb (es : List Escenario) : Int :=",
        "  es.foldr (fun e acc => (e.peso : Int) + acc) 0",
        "",
    ]
    for scenario in inp.scenarios:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", scenario.name):
            raise ValueError("nombre de escenario no válido para Lean")
        amount = _units(scenario.value_cents, _MONEY_SCALE // 100)
        weight = _units(scenario.prob_permil, _WEIGHT_SCALE // 1000)
        lines.append(f"def {scenario.name} : Escenario := ⟨{amount}, {weight}⟩")
    names = ", ".join(s.name for s in inp.scenarios)
    expected = _units(inp.expected_cents, _MONEY_SCALE // 100)
    prob_check = (
        f"(sumaProb escenarios - escalaPeso).natAbs ≤ {_FLOAT_SLACK}"
        if inp.float_roundoff else "sumaProb escenarios = escalaPeso"
    )
    lines += [
        f"def escenarios : List Escenario := [{names}]",
        f"def esperadoPersistido : Int := {expected}",
        f"def identidadEvidencia : String := {_lean_string(ident)}",
        "",
        f"theorem probabilidades_suman : {prob_check} := by decide",
        "",
        "/-- Tolerancia: medio céntimo, sin redondear cada escenario. -/",
        "theorem esperado_cuadra :",
        "    (ponderado escenarios - escalaPeso * esperadoPersistido).natAbs",
        f"      ≤ {(_MONEY_SCALE // 200) * _WEIGHT_SCALE} := by decide",
        "",
        "theorem contribuciones_suman :",
        "    " + " + ".join(f"contribucion {s.name}" for s in inp.scenarios)
        + " = ponderado escenarios := by decide",
    ]
    if len(inp.scenarios) == 3:
        lines += [
            "",
            "theorem escenarios_ordenados :",
            "    bear.valorDiezMilesimas ≤ base.valorDiezMilesimas ∧",
            "    base.valorDiezMilesimas ≤ bull.valorDiezMilesimas := by decide",
        ]
    if inp.price_cents is not None:
        price = _units(inp.price_cents, _MONEY_SCALE // 100)
        lines += [
            "",
            f"def precioPersistido : Int := {price}",
            "/-- Diferencia aritmética, no una cotización en tiempo real. -/",
            f"theorem diferencia_precio : esperadoPersistido - precioPersistido = {expected - price} := by decide",
        ]
    return lines


def generate_lean_source(inp: LeanThesisInput) -> str:
    return _render(inp, archive=False)


def regenerate_sealed_source(thesis: Any, ticker: str, seal: dict) -> str | None:
    """Solo para descarga: la ruta además comprueba los bytes contra el SHA."""
    schema = seal.get("proof_schema", 1)
    if schema not in (1, PROOF_SCHEMA, RECOVERED_PROOF_SCHEMA):
        return None
    if schema == RECOVERED_PROOF_SCHEMA:
        probabilities = seal.get("probabilities")
        if not isinstance(probabilities, dict):
            return None
        inp = _read_input(
            thesis, ticker, archive=False, probabilities=probabilities,
            probability_source=str(seal.get("probability_source") or PROBABILITY_SOURCE_ENGINE_TRACE),
            valuation_model_id=seal.get("valuation_model_id"),
            float_roundoff=seal.get("probability_tolerance") == "1e-15",
        )
    else:
        inp = _read_input(thesis, ticker, archive=schema == 1)
    return _render(inp, archive=schema == 1) if inp is not None else None


def _render(inp: LeanThesisInput, *, archive: bool) -> str:
    lines = _archived_lines(inp) if archive else _scenario_lines(inp)
    for i, rule in enumerate(inp.invalidation_rules):
        # En Lean «!=» es Bool, no Prop: la desigualdad es negacion de la igualdad.
        if rule.operator == "!=":
            prop = f"¬ (observado = {rule.threshold_scaled})"
        elif rule.operator == "==":
            prop = f"observado = {rule.threshold_scaled}"
        else:
            prop = f"observado {rule.operator} {rule.threshold_scaled}"
        lines += [
            "",
            f"/-- Invalidacion {i}: {_lean_comment(rule.metric)} {rule.operator} umbral"
            + (f" — {_lean_comment(rule.description)}" if rule.description else "") + ". -/",
            f"def regla{i} (observado : Int) : Prop := {prop}",
        ]
        # V2 conserva la definición, sin fingir que hay una observación.
        if archive:
            lines += [
                f"theorem invalidacion_{i} (observado : Int) (h : regla{i} observado) :",
                f"    {prop} := h",
            ]
    lines += ["", f"end {_namespace(inp.ticker, inp.version)}", ""]
    return "\n".join(lines)


def generate_rival_source(inp: LeanThesisInput, expert: str,
                          rival_scenarios: tuple[LeanScenario, ...]) -> str:
    """Fase 3: supuestos rivales de un experto, compilados aparte.

    El disenso es una hipotesis alternativa con su propio esperado; nunca
    se mezcla en silencio con los escenarios de la tesis publicada.
    """
    rival = LeanThesisInput(
        ticker=inp.ticker, version=inp.version, currency=inp.currency,
        price_cents=inp.price_cents, scenarios=rival_scenarios,
        expected_cents=round(
            sum(s.prob_permil * s.value_cents for s in rival_scenarios) / 1000
        ),
        invalidation_rules=inp.invalidation_rules,
        hypothesis=f"Supuestos rivales de {expert}",
    )
    rival = LeanThesisInput(**{**rival.__dict__, "evidence_identity": evidence_identity(rival)})
    suffix = "." + (_SAFE.sub("_", expert).strip("_") or "Experto")
    source = generate_lean_source(rival)
    return source.replace(
        _namespace(inp.ticker, inp.version), _namespace(inp.ticker, inp.version, suffix)
    )


def lean_binary() -> str | None:
    env = os.environ.get("THESIS_LEAN_BIN")
    if env:
        configured = Path(env).absolute()
        return str(configured) if configured.is_file() and os.access(configured, os.X_OK) else None
    found = shutil.which("lean")
    if found:
        return found
    elan = Path.home() / ".elan" / "bin" / "lean"
    return str(elan) if elan.exists() else None


def bounded_timeout(timeout: object) -> float:
    """Presupuesto total saneado: nunca 0/negativo/NaN ni por encima del techo."""
    try:
        value = float(timeout)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return LEAN_TIMEOUT_SECONDS
    if value != value or value in (float("inf"), float("-inf")) or value <= 0:
        return LEAN_TIMEOUT_SECONDS
    return min(value, LEAN_MAX_TIMEOUT_SECONDS)


def _lean_env(tmp: str) -> dict[str, str]:
    """Entorno mínimo para el subproceso: sin claves ni secretos del proceso.

    El fichero .lean se genera desde cifras persistidas, pero heredar todo
    el entorno (tokens LLM, BD) no aporta nada a compilar aritmética.
    Lean localiza sus librerías junto al binario; solo se conservan las
    variables de ruta que una instalación no estándar puede necesitar.
    """
    env = {
        "PATH": os.environ.get("PATH") or "/usr/local/bin:/usr/bin:/bin",
        "HOME": tmp,
        "TMPDIR": tmp,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    for key in ("LEAN_PATH", "LEAN_SRC_PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


# Versión ya identificada por binario (ruta+mtime+tamaño): la sonda
# --version no se repite en cada aprobación. Solo se cachea un éxito
# Lean 4; un binario sustituido cambia la clave y se vuelve a sondear.
_VERSION_CACHE: dict[tuple[str, int, int], str] = {}


def _lean_version(binary: str, deadline: float, env: dict[str, str]) -> str:
    try:
        stat = Path(binary).stat()
        key = (binary, stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    if key is not None and key in _VERSION_CACHE:
        return _VERSION_CACHE[key]
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return ""
    try:
        probe = subprocess.run(
            [binary, "--version"], capture_output=True, text=True,
            timeout=min(LEAN_PROBE_TIMEOUT_SECONDS, remaining),
            check=False, env=env,
        )
        version = probe.stdout.strip().splitlines()[0] if probe.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired, IndexError):
        version = ""
    if key is not None and version.startswith("Lean (version 4."):
        _VERSION_CACHE.clear()
        _VERSION_CACHE[key] = version
    return version


def verify_lean_source(
    source: str, timeout: float = LEAN_TIMEOUT_SECONDS
) -> LeanVerification:
    """Compila con el nucleo de Lean; sin binario, fail-closed sin sello.

    ``timeout`` es el presupuesto total (sonda + compilación), acotado por
    ``bounded_timeout``: al vencer se devuelve compiled=False con el motivo
    y quien publica sin puerta sigue sin sello, sin esperar más.
    """
    budget = bounded_timeout(timeout)
    digest = hashlib.sha256(source.encode()).hexdigest()
    binary = lean_binary()
    if binary is None:
        return LeanVerification(False, digest, "Lean no instalado en este entorno (sin sello).")
    start = time.monotonic()
    deadline = start + budget
    with tempfile.TemporaryDirectory(prefix="gerarai-lean-") as tmp:
        env = _lean_env(tmp)
        version = _lean_version(binary, deadline, env)
        if not version.startswith("Lean (version 4."):
            return LeanVerification(
                False, digest, "No se pudo identificar el compilador Lean 4.",
                int((time.monotonic() - start) * 1000),
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return LeanVerification(
                False, digest, f"Lean supero {budget:g} s (sin sello).",
                int((time.monotonic() - start) * 1000), version,
            )
        path = Path(tmp) / "Tesis.lean"
        path.write_text(source, encoding="utf-8")
        try:
            proc = subprocess.run(
                [binary, str(path)], capture_output=True, text=True,
                timeout=remaining, check=False, cwd=tmp, env=env,
            )
        except subprocess.TimeoutExpired:
            return LeanVerification(False, digest, f"Lean supero {budget:g} s (sin sello).",
                                    int((time.monotonic() - start) * 1000), version)
        except OSError as exc:
            return LeanVerification(False, digest, f"No se pudo ejecutar Lean: {exc}",
                                    int((time.monotonic() - start) * 1000), version)
    duration = int((time.monotonic() - start) * 1000)
    if proc.returncode == 0:
        return LeanVerification(True, digest, None, duration, version)
    error = (proc.stderr or proc.stdout).strip()[:2000] or f"lean exit {proc.returncode}"
    return LeanVerification(False, digest, error, duration, version)


def seal_payload(inp: LeanThesisInput, verification: LeanVerification) -> dict[str, Any] | None:
    """Sello solo si compilo; si no, None y el motivo queda interno."""
    if not verification.compiled:
        return None
    if inp.evidence_identity and inp.evidence_identity != evidence_identity(inp):
        raise ValueError("la identidad no corresponde a esta tesis")
    if verification.sha256 != hashlib.sha256(generate_lean_source(inp).encode()).hexdigest():
        raise ValueError("la prueba compilada no corresponde a esta tesis")
    recovered = inp.probability_source != PROBABILITY_SOURCE_THESIS
    return {
        "proof_schema": RECOVERED_PROOF_SCHEMA if recovered else PROOF_SCHEMA,
        **(
            {
                "probability_source": inp.probability_source,
                "valuation_model_id": inp.valuation_model_id,
                # Fracciones exactas (por mil / 1000) como texto: regenerar
                # el fichero desde el sello reproduce los mismos bytes.
                "probabilities": {
                    s.name: str(Decimal(str(s.prob_permil)) / 1000)
                    for s in inp.scenarios
                },
            }
            if recovered
            else {}
        ),
        "proof_url": f"/api/thesis/{quote(inp.ticker, safe='')}/lean?sha256={verification.sha256}",
        "probability_tolerance": "1e-15" if inp.float_roundoff else "0",
        "label_es": SEAL_LABEL_ES,
        "label_en": SEAL_LABEL_EN,
        "sha256": verification.sha256,
        "lean_version": verification.lean_version,
        "verified_at": datetime.now(UTC).isoformat(),
        "evidence_identity": inp.evidence_identity or evidence_identity(inp),
        "ticker": inp.ticker,
        "version": inp.version,
    }


def publication_gate_decision(
    verification: LeanVerification | None, gate_enabled: bool,
) -> tuple[bool, str | None]:
    """Fase 2: con la puerta encendida, lo que no compila no se publica."""
    if not gate_enabled:
        return True, None
    if verification is not None and verification.compiled:
        return True, None
    reason = verification.error if verification else "sin verificacion Lean"
    return False, (
        "La tesis no supera la verificacion Lean de escenarios y la "
        f"puerta de publicacion esta activa: {reason}"
    )


@dataclass
class RivalSeal:
    expert: str
    compiled: bool
    sha256: str
    label_es: str = field(default=SEAL_LABEL_ES)
    label_en: str = field(default=SEAL_LABEL_EN)
