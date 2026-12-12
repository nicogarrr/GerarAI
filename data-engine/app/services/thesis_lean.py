"""Sello Lean 4 de una tesis publicada (Fases 1-3, tras flag apagado).

Genera un fichero Lean 4 (sin Mathlib, solo nucleo) desde la estructura de
tesis ya persistida (escenarios, probabilidades, esperado, reglas de
invalidacion medibles, version) y lo compila como job al publicar, nunca en
el camino del usuario. Si compila, la tesis puede llevar el sello
«aritmetica y logica verificadas, supuestos a la vista»: Lean prueba la
coherencia interna (probabilidades suman 100 %, esperado cuadra al medio
centimo, invalidacion se deriva), NO que los supuestos sean verdaderos.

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

SEAL_LABEL_ES = "Aritmética y lógica verificadas, supuestos a la vista"
SEAL_LABEL_EN = "Arithmetic and logic verified, assumptions in plain sight"
LEAN_TIMEOUT_SECONDS = 120  # job al publicar; ~0,7 s CPU, pared mayor bajo carga
_OPERATORS = {">", "<", ">=", "<=", "==", "!="}
_SAFE = re.compile(r"[^A-Za-z0-9_]")


@dataclass(frozen=True)
class LeanScenario:
    name: str
    value_cents: int
    prob_permil: int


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
    price_cents: int | None
    scenarios: tuple[LeanScenario, ...]
    expected_cents: int
    invalidation_rules: tuple[LeanInvalidationRule, ...] = ()
    hypothesis: str = ""
    evidence_identity: str = ""

    def canonical(self) -> dict[str, Any]:
        return {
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

    El aviso cerrado no reaparece con la misma evidencia por construccion:
    la refutacion depende solo de estos campos y su hash.
    """
    raw = json.dumps(inp.canonical(), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _cents(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not dec.is_finite():
        return None
    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _permil(value: Any) -> int | None:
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


def from_thesis_version(thesis: Any, ticker: str) -> LeanThesisInput | None:
    """Entrada Lean desde la tesis persistida; None si falta lo minimo.

    Sin escenarios completos, probabilidades o esperado no hay sello:
    nunca se inventa una cifra para que compile.
    """
    probs = thesis.scenario_probabilities if isinstance(thesis.scenario_probabilities, dict) else {}
    scenarios = []
    for name, value in (("bear", thesis.bear_value), ("base", thesis.base_value), ("bull", thesis.bull_value)):
        cents, permil = _cents(value), _permil(probs.get(name))
        if cents is None or permil is None:
            return None
        scenarios.append(LeanScenario(name, cents, permil))
    expected = _cents(thesis.expected_value)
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
        rules.append(LeanInvalidationRule(
            metric, operator,
            int((threshold * 10000).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
            str(raw.get("description") or ""),
        ))
    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    inp = LeanThesisInput(
        ticker=ticker,
        version=int(thesis.version or 1),
        currency=str(basis.get("currency") or "EUR"),
        price_cents=_cents(thesis.current_price),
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


def generate_lean_source(inp: LeanThesisInput) -> str:
    """Fichero Lean 4 generado: plantilla fija, solo cambian los numeros."""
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
    if env and Path(env).exists():
        return env
    found = shutil.which("lean")
    if found:
        return found
    elan = Path.home() / ".elan" / "bin" / "lean"
    return str(elan) if elan.exists() else None


def verify_lean_source(source: str, timeout: int = LEAN_TIMEOUT_SECONDS) -> LeanVerification:
    """Compila con el nucleo de Lean; sin binario, fail-closed sin sello."""
    digest = hashlib.sha256(source.encode()).hexdigest()
    binary = lean_binary()
    if binary is None:
        return LeanVerification(False, digest, "Lean no instalado en este entorno (sin sello).")
    start = time.monotonic()
    version = None
    try:
        version = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=10, check=False,
        ).stdout.strip().splitlines()[0]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        version = None
    with tempfile.TemporaryDirectory(prefix="gerarai-lean-") as tmp:
        path = Path(tmp) / "Tesis.lean"
        path.write_text(source, encoding="utf-8")
        try:
            proc = subprocess.run(
                [binary, str(path)], capture_output=True, text=True,
                timeout=timeout, check=False, cwd=tmp,
            )
        except subprocess.TimeoutExpired:
            return LeanVerification(False, digest, f"Lean supero {timeout} s.",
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
    return {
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
        "La tesis no supera la verificacion Lean (aritmetica/logica) y la "
        f"puerta de publicacion esta activa: {reason}"
    )


@dataclass
class RivalSeal:
    expert: str
    compiled: bool
    sha256: str
    label_es: str = field(default=SEAL_LABEL_ES)
    label_en: str = field(default=SEAL_LABEL_EN)
