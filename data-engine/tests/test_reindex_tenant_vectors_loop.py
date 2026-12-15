"""Bucle seguro de ``reindex_tenant_vectors.py --missing-only``.

Antes una sola llamada sin topes re-embebia miles de fragmentos en
silencio. El bucle drena por lotes acotados con frenos (lotes, tiempo,
errores, sin progreso) y es reanudable sin estado: cada lote es
idempotente y lo indexado deja de contar como pendiente, asi que
interrumpir y relanzar continua. Sin red ni Qdrant: lotes falsos.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "reindex_tenant_vectors.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("reindex_tenant_vectors_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def batches(results):
    calls = []

    def run(batch_number):
        calls.append(batch_number)
        return results[min(len(calls) - 1, len(results) - 1)]

    return run, calls


def batch(indexed, missing_after, errors=None, documents=1):
    return {
        "chunks_missing_before": missing_after + indexed,
        "chunks_missing_after": missing_after,
        "documents_indexed": documents,
        "chunks_indexed": indexed,
        "batch_documents": documents,
        "errors": errors or [],
    }


def test_drena_varios_lotes_hasta_vaciar_con_progreso(script):
    run, calls = batches([batch(300, 900), batch(300, 600), batch(300, 300), batch(300, 0)])
    progress = []
    summary = script.drain_missing_backfill(
        run, pause_seconds=0, on_batch=progress.append
    )
    assert calls == [1, 2, 3, 4]
    assert summary["stop_reason"] == "done"
    assert summary["chunks_indexed"] == 1200
    assert summary["chunks_missing_before"] == 1200
    assert summary["chunks_missing_after"] == 0
    assert [p["chunks_missing_after"] for p in progress] == [900, 600, 300, 0]


def test_sin_progreso_para_no_reintenta_para_siempre(script):
    run, calls = batches([batch(280, 40), batch(0, 40, documents=0)])
    summary = script.drain_missing_backfill(run, pause_seconds=0)
    assert calls == [1, 2]
    assert summary["stop_reason"] == "no_progress"
    assert summary["chunks_missing_after"] == 40


def test_sin_progreso_en_el_primer_lote(script):
    run, calls = batches([batch(0, 2892, documents=0)])
    summary = script.drain_missing_backfill(run, pause_seconds=0)
    assert calls == [1]
    assert summary["stop_reason"] == "no_progress"


def test_freno_de_errores_acumulados(script):
    run, calls = batches(
        [
            batch(100, 500, errors=[{"knowledge_document_id": 1, "error": "x"}]),
            batch(100, 400, errors=[{"knowledge_document_id": 2, "error": "y"}]),
            batch(100, 300),
        ]
    )
    summary = script.drain_missing_backfill(run, pause_seconds=0, max_errors=2)
    assert calls == [1, 2]
    assert summary["stop_reason"] == "max_errors"
    assert len(summary["errors"]) == 2
    assert summary["chunks_indexed"] == 200


def test_freno_de_lotes_deja_pendientes_reanudables(script):
    run, calls = batches([batch(300, 10_000 - 300 * i) for i in range(1, 10)])
    summary = script.drain_missing_backfill(run, pause_seconds=0, max_batches=3)
    assert calls == [1, 2, 3]
    assert summary["stop_reason"] == "max_batches"
    assert summary["chunks_missing_after"] == 9_100


def test_freno_de_tiempo_antes_de_abrir_otro_lote(script):
    now = [0.0]

    def run(_n):
        now[0] += 100.0
        return batch(300, 900)

    summary = script.drain_missing_backfill(
        run,
        pause_seconds=0,
        max_seconds=150,
        clock=lambda: now[0],
        sleep=lambda _s: None,
    )
    # Lote 1 (t=100) y lote 2 (t=200): el freno salta antes del tercero.
    assert summary["batches"] == 2
    assert summary["stop_reason"] == "max_seconds"


def test_pausa_entre_lotes_no_tras_el_ultimo(script):
    run, _calls = batches([batch(300, 300), batch(300, 0)])
    pauses = []
    script.drain_missing_backfill(run, pause_seconds=2.5, sleep=pauses.append)
    assert pauses == [2.5]


def test_cupo_total_no_cuenta_como_lote(script):
    run, calls = batches(
        [batch(300, 600), {"stop_reason": "limit_documents", "chunks_missing_after": 600}]
    )
    progress = []
    summary = script.drain_missing_backfill(
        run, pause_seconds=0, on_batch=progress.append
    )
    assert calls == [1, 2]
    assert summary["batches"] == 1
    assert summary["stop_reason"] == "limit_documents"
    assert len(progress) == 1


def test_interrupcion_conserva_resumen_parcial_reanudable(script):
    state = {"n": 0}

    def run(_n):
        state["n"] += 1
        if state["n"] == 2:
            raise KeyboardInterrupt
        return batch(300, 600)

    with pytest.raises(KeyboardInterrupt) as excinfo:
        script.drain_missing_backfill(run, pause_seconds=0)
    partial = excinfo.value.args[0]
    assert partial["stop_reason"] == "interrupted"
    assert partial["batches"] == 1
    assert partial["chunks_indexed"] == 300
    assert partial["chunks_missing_after"] == 600


def test_frenos_invalidos_rechazados(script):
    run, _calls = batches([batch(1, 0)])
    with pytest.raises(ValueError):
        script.drain_missing_backfill(run, max_batches=0)
    with pytest.raises(ValueError):
        script.drain_missing_backfill(run, max_seconds=0)
    with pytest.raises(ValueError):
        script.drain_missing_backfill(run, max_errors=0)
    with pytest.raises(ValueError):
        script.drain_missing_backfill(run, pause_seconds=-1)


def test_solo_quedan_los_fallidos_tras_excluirlos(script):
    # Lote 1 indexa y falla uno; lote 2 ya no tiene candidatos (el
    # fallido esta excluido): quedan solo sus fragmentos, no un atasco.
    run, calls = batches([
        batch(300, 40, errors=[{"knowledge_document_id": 7, "error": "x"}]),
        batch(0, 40, documents=0),
    ])
    summary = script.drain_missing_backfill(run, pause_seconds=0)
    assert calls == [1, 2]
    assert summary["stop_reason"] == "only_failed_remaining"
    assert summary["chunks_missing_after"] == 40
    assert len(summary["errors"]) == 1


def test_lote_entero_de_errores_no_es_sin_progreso(script):
    # Los diez primeros fallan; excluidos, el siguiente lote drena el
    # resto hasta cero en vez de parar en el primer lote.
    run, calls = batches([
        batch(0, 300, errors=[{"document_id": i, "error": "x"} for i in range(3)],
              documents=3),
        batch(300, 0),
    ])
    summary = script.drain_missing_backfill(run, pause_seconds=0)
    assert calls == [1, 2]
    assert summary["stop_reason"] == "done"
    assert summary["chunks_missing_after"] == 0
