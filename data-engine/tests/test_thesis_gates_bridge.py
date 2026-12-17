"""Puente tesis real -> gates offline: la salida del pipeline de verdad,
no un fixture congelado, contra los hard gates de evals/gates.py.

Aislamiento (probado, no declarado): la generación corre SIEMPRE en un
subproceso lanzador (tests/thesis_bridge_launcher.py) dentro de
`unshare -rn` (namespace de red vacío de SO); si el sistema no ofrece
namespace, el módulo entero hace SKIP explícito, nunca verde. Dentro del
hijo, además, un guard de sockets se instala ANTES de cualquier import de
app y registra pruebas de bloqueo TCP y DNS antes de importar y después de
generar. El hijo recibe un entorno MÍNIMO construido de cero (PATH, HOME
temporal, PYTHONPATH y flags de test; HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE),
sin proxies, sin secretos heredados y con cwd temporal (no lee .env). El
proceso pytest padre NO parchea nada global ni importa app: solo consume el
JSON del lanzador. Sin proveedor LLM, sin cuenta, sin escritura fuera del
espacio efímero.

Doble único declarado: retrieve_thesis_context (recuperación RAG/biblioteca,
que pasaría por el embedder y esperaría descarga de modelo) se sustituye en
el lanzador por contexto vacío. Se prueba así todo el pipeline determinista
real (recolección almacenada, modelo, valoración, claims, auditor, memo,
persistencia) y NO el enriquecimiento RAG.

Datos sintéticos: el mundo se siembra desde el fixture público de la
matriz de release ``us_publicable_same_currency.json``, enlazando cada
hecho a su documento fuente para que el auditor real pueda trazar.

Qué prueba:
1. Aislamiento de egress de principio a fin (pruebas registradas por el
   propio lanzador).
2. Precondiciones de no-vacío: el pipeline produjo exactamente los claims
   materiales del fixture, con sus métricas y enlaces de evidencia concretos
   (una lista vacía NUNCA cuenta como verde aquí).
3. Trazabilidad real: auditor sin claims sin soporte, sin fixes, sin
   conflictos; narrativa degradada declara «Sin datos».
4. Los gates estructurales pasan sobre el artefacto real.
5. Negativo estructural: el mismo artefacto manipulado (evidencia sin
   fuente, probabilidades rotas) FALLA los gates correspondientes, sin
   tocar gates ni tolerancias de release.

LIMITACIÓN EXPLÍCITA (fidelidad de prosa): el gate no_invented_numbers no
lee formatos humanos (escalas «mil M», fechas de periodo), así que la
fidelidad numérica de la prosa cruda NO queda validada por los gates de
release y este módulo no la afirma ni la fija en ningún sentido. Cerrarla
sería enseñar formatos al gate o un exportador estructurado oficial:
decisión de diseño aparte que aquí no se toma.

No es el canario LLM (sigue pendiente con sus requisitos): esto mide la
capa determinista del pipeline, no la redacción del modelo.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# El aislamiento vive SOLO en el subproceso hijo: este módulo no parchea
# nada global (un parche de socket al importarse no se restauraría y
# afectaría a la recolección y a tests ajenos) ni importa app.

from evals.gates import GATES  # noqa: E402

DATA_ENGINE_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = Path(__file__).resolve().parent / "thesis_bridge_launcher.py"
FIXTURE = json.loads(
    (DATA_ENGINE_ROOT / "tests" / "release_thesis_matrix" / "fixtures" / "us_publicable_same_currency.json").read_text(encoding="utf-8")
)
TICKER = FIXTURE["company"]["ticker"]
EXPECTED_METRICS = {fact["metric"] for fact in FIXTURE["facts"]}
MATERIAL_METRICS = {"revenue", "free_cash_flow", "net_debt", "shares_diluted"}

STRUCTURAL_GATES = [
    "schema_valid",
    "probabilities_sum_to_one",
    "material_claims_have_evidence",
    "evidence_sourced_and_dated",
    "expected_status",
]

def _child_env(home: Path) -> dict:
    """Entorno MÍNIMO construido de cero: sin proxies, sin credenciales ni
    secretos heredados, HOME temporal, hubs de modelos offline."""
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "PYTHONPATH": str(DATA_ENGINE_ROOT),
        "APP_ENV": "test",
        "WORKERS_ENABLED": "false",
        "YAHOO_BRIDGE_GAPS_ENABLED": "false",
        "NON_SEC_FUNDAMENTALS_FALLBACK_ENABLED": "false",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "MPLBACKEND": "Agg",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run_launcher(work_dir: Path) -> dict:
    # El aislamiento externo es OBLIGATORIO: sin namespace de red no hay
    # ejecución (skip explícito), nunca un verde con guard parcial.
    if not shutil.which("unshare") or subprocess.run(
        ["unshare", "-rn", "true"], capture_output=True
    ).returncode != 0:
        pytest.skip(
            "sin namespace de red (unshare -rn): el puente tesis->gates no se "
            "ejecuta sin aislamiento externo; no hay fallback parcial"
        )
    out_path = work_dir / "payload.json"
    # cwd temporal: app lee .env relativo al cwd (pydantic-settings); aquí no hay.
    cmd = ["unshare", "-rn", sys.executable, str(LAUNCHER), str(out_path)]
    result = subprocess.run(
        cmd, capture_output=True, text=True, cwd=work_dir, env=_child_env(work_dir), timeout=300,
    )
    assert result.returncode == 0, (
        f"lanzador falló ({result.returncode}):\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}"
    )
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    payload["isolation"] = "unshare-netns+socket-guard"
    return payload


@pytest.fixture(scope="module")
def bridge_payload(tmp_path_factory):
    return _run_launcher(tmp_path_factory.mktemp("bridge"))


def test_aislamiento_egress_principio_a_fin(bridge_payload):
    """El guard se instaló antes de los imports y siguió activo tras generar:
    TCP y DNS bloqueados en ambas pruebas registradas por el lanzador."""
    proofs = bridge_payload["egress_proofs"]
    assert [proof["when"] for proof in proofs] == ["antes-de-imports", "tras-generar"]
    for proof in proofs:
        assert proof["tcp"] != "SIN_BLOQUEO", proof
        assert proof["dns"] != "SIN_BLOQUEO", proof
    assert bridge_payload["isolation"] == "unshare-netns+socket-guard"


def test_precondiciones_no_vacias_claims_metricas_y_enlaces(bridge_payload):
    """Sin esto, una salida vacía pasaría los gates por vacío: exige los
    claims materiales del fixture, cada uno con métrica y evidencia concreta."""
    output = bridge_payload["output"]
    assert output["rag_context_double"], "el doble RAG declarado debe viajar con la salida"
    claims = output["claims"]
    assert len(claims) == len(FIXTURE["facts"]), (
        f"esperaba {len(FIXTURE['facts'])} claims materiales (uno por hecho del fixture), "
        f"llegaron {len(claims)}"
    )
    metrics = {claim["metadata"].get("claim_metric") for claim in claims}
    assert metrics == EXPECTED_METRICS == MATERIAL_METRICS
    for claim in claims:
        assert claim["statement"].strip()
        assert claim["evidence"], f"claim sin enlaces de evidencia: {claim['statement'][:60]}"
        for ev in claim["evidence"]:
            assert ev["source_url"] and "sec.gov" in ev["source_url"]
            assert ev["metadata"].get("document_published_at") == "2026-02-15"


def test_pipeline_real_trazabilidad_y_estado(bridge_payload):
    """Borrador con trazabilidad superada del pipeline real sobre datos
    sintéticos: auditor sin claims sin soporte, sin fixes ni conflictos."""
    output = bridge_payload["output"]
    assert output["status"] == "draft"
    assert output["audit"]["unsupported_claims"] == []
    assert output["audit"]["required_fixes"] == []
    assert output["audit"]["data_conflicts"] == []
    narrative = " ".join(
        " ".join(section.get("parrafos") or [])
        for section in output["narrative_sections"]
    )
    assert "Sin datos" in narrative


_PROVENANCE_BY_TIER = {"tier_1_regulatory": "OFICIAL"}


def _artifact(output: dict) -> dict:
    """Artefacto con la forma que esperan los gates, mapeado mecánicamente
    desde las filas persistidas por el pipeline (sin tocar cifras a mano)."""
    claims = []
    evidence = []
    for claim in output["claims"]:
        meta = claim["metadata"]
        evidence_ids = []
        for ev in claim["evidence"]:
            evidence_ids.append(ev["id"])
            evidence.append(
                {
                    "id": ev["id"],
                    "source": ev["source_url"],
                    "provenance": _PROVENANCE_BY_TIER.get(ev["source_tier"], "INFERIDO"),
                    "as_of": ev["metadata"].get("document_published_at"),
                }
            )
        claims.append(
            {
                "text": claim["statement"],
                "material": True,
                "metric": meta.get("claim_metric"),
                "evidence_ids": evidence_ids,
            }
        )
    sections = [
        {
            "key": section.get("titulo") or f"sec-{index}",
            "content": " ".join(section.get("parrafos") or []),
        }
        for index, section in enumerate(output["narrative_sections"])
    ]
    return {
        "ticker": TICKER,
        "status": output["status"],
        "fair_value": output["base_value"],
        "valuation_hash": output["valuation_basis"].get("model_input_fingerprint") or "n/d",
        "scenario_probabilities": output["scenario_probabilities"],
        "sections": sections,
        "claims": claims,
        "evidence": evidence,
        "generated_at": "2026-10-23",
    }


def _case(output: dict) -> dict:
    return {
        "id": "bridge-usm",
        "frozen_facts": {fact["metric"]: float(fact["value"]) for fact in FIXTURE["facts"]},
        "artifact": _artifact(output),
        "expected": {"status": "draft"},
        "applies_to": STRUCTURAL_GATES,
    }


def test_pipeline_real_pasa_los_gates_estructurales(bridge_payload):
    case = _case(bridge_payload["output"])
    failures = {
        name: result["details"]
        for name in STRUCTURAL_GATES
        if not (result := GATES[name](case))["passed"]
    }
    assert not failures, f"gates estructurales fallados: {failures}"


def test_negativo_estructural_los_gates_atrapan_manipulaciones(bridge_payload):
    """Control negativo sobre copias: evidencia sin fuente y probabilidades
    que no suman uno DEBEN fallar sus gates (los gates no están cojos)."""
    case = _case(bridge_payload["output"])

    sin_fuente = json.loads(json.dumps(case))
    sin_fuente["artifact"]["evidence"][0]["source"] = ""
    result = GATES["evidence_sourced_and_dated"](sin_fuente)
    assert not result["passed"], "una evidencia sin fuente debe fallar"

    rotas = json.loads(json.dumps(case))
    rotas["artifact"]["scenario_probabilities"] = {"bear": 0.5, "base": 0.5, "bull": 0.5}
    result = GATES["probabilities_sum_to_one"](rotas)
    assert not result["passed"], "probabilidades que no suman 1 deben fallar"

    sin_evidencia = json.loads(json.dumps(case))
    sin_evidencia["artifact"]["claims"][0]["evidence_ids"] = []
    result = GATES["material_claims_have_evidence"](sin_evidencia)
    assert not result["passed"], "un claim material sin evidencia debe fallar"
