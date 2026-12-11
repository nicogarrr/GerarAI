#!/usr/bin/env bash
# Puerta de deploy rapida del backend (~9 min en la VM con host compartido,
# frente a los 60-80 min de la suite completa. Medida del piloto: 11 min 28 s
# sobre a6752f18, 3240 passed; se excluyeron despues los 3 tests lentos de
# ingest_evals_gates, ~141 s, ya cubiertos por la fase 4/4 de evals).
# Solo corre los tests con mordida demostrada:
#
#   1. RAG activation contra Qdrant vivo (fail-closed, como ci.yml).
#   2. Contratos de cuota con Redis real (fail-closed, como ci.yml).
#   3. Subconjunto pytest "core que muerde":
#      - tests de los modulos medidos con mutacion (TARGETS de
#        scripts/mutation/run_mutmut.py: divisas, unidades, DCA, fiscalidad,
#        puerta de tesis, FX, snapshot de cartera...),
#      - todos los tests/test_mutation_gaps_*.py,
#      - migraciones (tests/test_0*.py + cadena alembic),
#      - smoke de rutas (multiuser_route_sweep, flow_end_to_end, auth).
#   4. Evals deterministas (scripts/run_*_evals.py), fail-closed como ci.yml.
#
# El resto de la suite (contratos de escaneo de fuente, thin_routes_batchN,
# rutas finas con todo mockeado, etc.) queda para la suite completa pre-deploy
# cuando haya tiempo y, en cuanto aterrice, para un job nightly en schedule
# (PENDIENTE: .github/workflows/backend-nightly.yml necesita un PAT con scope
# workflow; contenido ya preparado). Un archivo de test nuevo que ejerza un modulo mutado se
# suma a la puerta anadiendolo a TARGETS en run_mutmut.py.
#
# Uso (desde data-engine/, con el venv del proyecto y los servicios vivos:
# Qdrant en localhost:6333 y redis-server, igual que el job backend de ci.yml):
#
#   bash scripts/deploy_gate.sh              # puerta completa (pytest + evals)
#   bash scripts/deploy_gate.sh --skip-evals # solo el subconjunto pytest
#
# Sale con codigo != 0 si cualquier fase falla o un eval obligatorio falta.
set -euo pipefail
cd "$(dirname "$0")/.."

export APP_ENV=test
export TEST_REDIS_EPHEMERAL=1
export DATABASE_URL=${DATABASE_URL:-sqlite:///./cavaai_gate.db}
export CAVAAI_ENABLE_VECTOR_INGEST=1
export CAVAAI_ENABLE_VECTOR_SEARCH=1
export CAVAAI_ENABLE_VECTOR_CHAT=1

SKIP_EVALS=0
[ "${1:-}" = "--skip-evals" ] && SKIP_EVALS=1

t0=$(date +%s)
phase() { echo; echo "=== $1 ($(date +%H:%M:%S)) ==="; }

# --- Lista de tests de la puerta (derivada, fuente unica: TARGETS) ----------
GATE_FILES=$(python - <<'PY'
import glob, importlib.util, os
spec = importlib.util.spec_from_file_location("run_mutmut", "scripts/mutation/run_mutmut.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
files = {t for _, (_, tests) in m.TARGETS.items() for t in tests}
files |= {"tests/" + os.path.basename(p) for p in glob.glob("tests/test_mutation_gaps_*.py")}
files |= {"tests/" + os.path.basename(p) for p in glob.glob("tests/test_0*.py")}
files |= {
    "tests/test_alembic_chain.py",
    "tests/test_migrations.py",
    "tests/test_migration_contracts.py",
    "tests/test_multiuser_route_sweep.py",
    "tests/test_flow_end_to_end.py",
    "tests/test_auth_required_everywhere.py",
    "tests/test_redis_auth_clients.py",
    "tests/test_offline_eval_gates.py",
    "tests/test_ingest_evals_gates.py",
}
# Los globs no fallan por si mismos si desaparece un fichero: minimo absoluto
# por patron para que una poda o un rename no adelgace la puerta en silencio.
mg_count = len(glob.glob("tests/test_mutation_gaps_*.py"))
mig_count = len(glob.glob("tests/test_0*.py"))
if mg_count < 23 or mig_count < 39:
    raise SystemExit(
        f"GATE FAIL-CLOSED: globs adelgazados (mutation_gaps={mg_count} < 23, "
        f"migraciones={mig_count} < 39)"
    )
missing = [f for f in sorted(files) if not os.path.exists(f.split("::")[0])]
if missing:
    # Un test renombrado o borrado no puede adelgazar la puerta en silencio.
    raise SystemExit("GATE FAIL-CLOSED: faltan ficheros de la puerta: " + ", ".join(missing))
print(" ".join(sorted(files)))
PY
) || exit 1

phase "1/4 RAG activation contra Qdrant real (fail-closed)"
set -o pipefail
python -m pytest tests/test_rag_activation.py -v -rs | tee /tmp/gate_rag_activation.log
if grep -Eq "[0-9]+ skipped" /tmp/gate_rag_activation.log; then
    echo "GATE ROJO: RAG activation se salto: Qdrant no alcanzable" >&2
    exit 1
fi

phase "2/4 Contratos de cuota con Redis real (fail-closed)"
python -m pytest tests/test_second_order_quota_redis.py -v -rs | tee /tmp/gate_quota_redis.log
if grep -Eq "[0-9]+ skipped" /tmp/gate_quota_redis.log; then
    echo "GATE ROJO: tests de cuota Redis saltados: falta redis-server" >&2
    exit 1
fi

phase "3/4 Subconjunto core que muerde (pytest -n 2 --dist worksteal)"
# Los 3 tests lentos de ingest_evals_gates (70,5 + 36,4 + 34,4 s en la VM con
# host compartido, durations del piloto) los cubre la fase 4/4 (run_ingest_evals):
# fuera del subconjunto. Se queda test_corpus_is_declared_synthetic (rapido).
# shellcheck disable=SC2086
python -m pytest -n 2 --dist worksteal $GATE_FILES \
    --deselect tests/test_ingest_evals_gates.py::test_metrics_measure_something \
    --deselect tests/test_ingest_evals_gates.py::test_runner_is_deterministic \
    --deselect tests/test_ingest_evals_gates.py::test_runner_fails_when_a_threshold_is_unreachable \
    --durations=20

if [ "$SKIP_EVALS" = "0" ]; then
    phase "4/4 Evals deterministas (fail-closed)"
    required="run_rag_evals run_valuation_evals run_llm_evals run_ingest_evals run_evidence_evals run_offline_evals"
    for r in $required; do
        if [ ! -f "scripts/$r.py" ]; then
            echo "GATE ROJO: eval obligatorio ausente: scripts/$r.py" >&2
            exit 1
        fi
    done
    rc=0
    for s in $required run_financial_evals; do
        [ -f "scripts/$s.py" ] || continue
        echo "--- $s ($(date +%H:%M:%S)) ---"
        python "scripts/$s.py" || rc=1
    done
    [ "$rc" = "0" ] || { echo "GATE ROJO: algun eval fallo" >&2; exit 1; }
else
    echo; echo "=== 4/4 Evals OMITIDOS (--skip-evals) ==="
fi

echo
echo "GATE VERDE en $(( $(date +%s) - t0 )) s"
