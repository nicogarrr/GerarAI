"""Frontera unificada: v2 verificado primero, legacy despues, lexico al final.

Dobles hermeticos (sin modelos ni Qdrant): cada pata se inyecta.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, KnowledgeChunk, KnowledgeDocument
from app.services.unified_retrieval import (
    RetrievedPassage,
    UnifiedResult,
    retrieve_unified,
    to_library_row,
)


def _v2(text="El margen de seguridad protege contra el error.", label="kr:abc"):
    return RetrievedPassage(
        origin="knowledge_rag_v2", text=text, title="Carta 1990", author="Buffett",
        label=label, verified=True, verification="citation_hash",
        scores={"rrf": 0.05}, source_id=7, point_id="abc",
    )


def _legacy(text="El margen de seguridad protege contra el error.", entity_id=3):
    return RetrievedPassage(
        origin="legacy_vector", text=text, title="Carta 1990",
        label=f"kc:{entity_id}", verified=False, verification="qdrant_payload",
        entity_id=entity_id, point_id="point-3", knowledge_document_id=9,
        chunk_index=0, page_number=1,
    )


def _lexical(text="Texto lexico sobre el margen de seguridad."):
    return RetrievedPassage(
        origin="lexical", text=text, title="Carta 1990", label="kc:5",
        verified=False, verification="sql_lexical", entity_id=5,
    )


def test_v2_primero_y_dedup_entre_patas():
    """El mismo texto en v2 y legacy se sirve una sola vez, desde v2."""
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [_lexical()],
        include_lexical=True,
    )
    assert not result.abstain
    assert [p.origin for p in result.passages] == ["knowledge_rag_v2", "lexical"]
    assert result.passages[0].verified is True
    assert result.passages[0].verification == "citation_hash"
    assert result.origins == ["knowledge_rag_v2", "lexical"]


def test_sin_pasajes_abstencion_con_nota():
    result = retrieve_unified(
        "pregunta sin respuesta",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([], 0),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: [],
    )
    assert result.abstain
    assert result.passages == []
    assert any("abstenerse" in note for note in result.notes)


def test_abstencion_v2_declarada_cuando_legacy_rellena():
    """A21: v2 corrio y se abstuvo; el relleno legacy no parece verificado."""
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([], 0),
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [],
    )
    assert not result.abstain
    assert result.abstained_legs == ["knowledge_rag_v2"]
    assert result.degraded == ["knowledge_rag_v2_abstained"]
    assert any("se abstuvo" in note for note in result.notes)


def test_v2_con_pasajes_no_es_abstencion():
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: [],
    )
    assert result.abstained_legs == []
    assert result.degraded == []


def test_pata_caida_no_tumba_la_consulta():
    def _boom(q, t, n):
        raise ConnectionError("qdrant caido")

    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=_boom,
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [],
    )
    assert not result.abstain
    assert result.passages[0].origin == "legacy_vector"
    assert any("knowledge_rag_v2 no disponible" in note for note in result.notes)


def test_citas_descartadas_por_no_verificar_se_cuentan():
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 2),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: [],
    )
    assert result.dropped_unverified == 2
    assert len(result.passages) == 1


def test_limite_top_k():
    passages = [
        RetrievedPassage(origin="lexical", text=f"pasaje {i}", label=f"kc:{i}")
        for i in range(10)
    ]
    result = retrieve_unified(
        "pregunta",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([], 0),
        legacy_search=lambda q, t, n: [],
        lexical_search=lambda q, n: passages,
        limit=6,
    )
    assert len(result.passages) == 6


def test_settings_v2_off_callable_por_defecto_omite_la_pata_v2(monkeypatch):
    """KNOWLEDGE_RAG_ENABLED=off: el callable POR DEFECTO de busqueda v2 se
    omite con nota (kill-switch) y las patas legacy/lexica no cambian."""
    from app.core.config import get_settings

    monkeypatch.setenv("KNOWLEDGE_RAG_ENABLED", "false")
    get_settings.cache_clear()
    try:
        result = retrieve_unified(
            "margen de seguridad",
            tenant_id=1,
            db=object(),
            legacy_search=lambda q, t, n: [_legacy()],
            lexical_search=lambda q, n: [_lexical()],
        )
    finally:
        get_settings.cache_clear()
    assert not result.abstain
    assert [p.origin for p in result.passages] == ["legacy_vector", "lexical"]
    assert any("kill-switch" in note for note in result.notes)


def test_la_pata_v2_viene_apagada_por_defecto():
    """El piloto de 2026-12-07 no paso citation_precision ni abstencion:
    la pata v2 se enciende solo tras un piloto aprobado."""
    from app.core.config import Settings

    assert Settings.model_fields["knowledge_rag_enabled"].default is False


def test_umbral_rerank_sin_modelo_se_salta_en_la_pata_v2():
    """Regresion (A12): la guarda de #7887 solo cubre POST /query; la pata
    v2 del cerebro llega a search_knowledge por _default_knowledge_search y
    pasaba el umbral directo, lo que abstendria siempre sin reranker
    (en prod el compose fija MIN_RERANK_SCORE=-0.0 con el modelo vacio)."""
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    skipped, note = effective_min_rerank_score(
        Settings(
            _env_file=None,
            knowledge_rag_min_rerank_score=-0.0,
            knowledge_rag_reranker_model="",
        )
    )
    assert skipped is None
    assert note is not None and "rerank threshold skipped" in note


def test_umbral_rerank_con_modelo_se_respeta():
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    kept, note = effective_min_rerank_score(
        Settings(
            _env_file=None,
            knowledge_rag_min_rerank_score=0.0,
            knowledge_rag_reranker_model="BAAI/bge-reranker-v2-m3-int8",
        )
    )
    assert kept == 0.0
    assert note is None


def test_sin_umbral_rerank_no_hay_nota():
    from app.core.config import Settings
    from app.services.knowledge_rag.runtime import effective_min_rerank_score

    kept, note = effective_min_rerank_score(
        Settings(_env_file=None, knowledge_rag_min_rerank_score=None)
    )
    assert kept is None
    assert note is None


def test_sin_tenant_no_se_recupera_nada():
    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=0,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=lambda q, t, n: [_legacy()],
        lexical_search=lambda q, n: [_lexical()],
    )
    assert result.abstain and result.passages == []


def test_pregunta_vacia_es_error():
    with pytest.raises(ValueError, match="query is empty"):
        retrieve_unified("  ", tenant_id=1)


def test_to_library_row_v2_no_inventa_documento():
    row = to_library_row(_v2())
    assert row["id"] == "kr:abc"
    assert row["knowledge_document_id"] is None
    assert row["retrieval_origin"] == "knowledge_rag_v2"
    assert row["verified"] is True


def test_to_library_row_legacy_conserva_ids_para_hidratar():
    row = to_library_row(_legacy())
    assert row["id"] == "kc:3"
    assert row["chunk_id"] == 3
    assert row["point_id"] == "point-3"
    assert row["knowledge_document_id"] == 9


def _sqlite_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


def test_vector_library_context_usa_pasajes_v2(monkeypatch):
    """La pata v2 llega al chat general como fila, sin pasar por Postgres."""
    from app.services import library_context

    session = _sqlite_session()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_v2()], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert len(rows) == 1
    assert rows[0]["id"] == "kr:abc"
    assert "margen de seguridad" in rows[0]["text"]
    assert rows[0]["evidence_role"] == "investment_doctrine_not_company_fact"


def test_vector_library_context_hidrata_legacy_desde_sql(monkeypatch):
    """La pata legacy sigue exigiendo punto Qdrant == chunk antes de citar."""
    from app.services import library_context

    session = _sqlite_session()
    doc = KnowledgeDocument(
        tenant_id=1, title="Carta 1990", author="Buffett",
        document_type="fund_letter", status="ready",
    )
    session.add(doc)
    session.flush()
    chunk = KnowledgeChunk(
        tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
        content="El margen de seguridad protege contra el error.",
        page_number=1, qdrant_point_id="point-3",
    )
    session.add(chunk)
    session.commit()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_legacy(entity_id=chunk.id)], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert len(rows) == 1
    assert rows[0]["id"] == chunk.id
    assert rows[0]["text"].startswith("El margen de seguridad")


def test_vector_library_context_descarta_punto_que_no_coincide(monkeypatch):
    """Un punto legacy que no es el del chunk no se cita (defensa en profundidad)."""
    from app.services import library_context

    session = _sqlite_session()
    doc = KnowledgeDocument(
        tenant_id=1, title="Carta 1990", author="Buffett",
        document_type="fund_letter", status="ready",
    )
    session.add(doc)
    session.flush()
    chunk = KnowledgeChunk(
        tenant_id=1, knowledge_document_id=doc.id, chunk_index=0,
        content="El margen de seguridad protege contra el error.",
        page_number=1, qdrant_point_id="point-otro",
    )
    session.add(chunk)
    session.commit()
    monkeypatch.setattr(
        "app.services.unified_retrieval.retrieve_unified",
        lambda *a, **k: UnifiedResult(passages=[_legacy(entity_id=chunk.id)], notes=[]),
    )
    try:
        rows = library_context._vector_library_context(
            session, "margen de seguridad", limit=3, tenant_id=1
        )
    finally:
        session.close()
    assert rows == []


def test_deadline_v2_degrada_sin_bloquear():
    """A19: una busqueda v2 lenta no puede comerse el presupuesto del chat.

    Medido en prod: ~60 s/caso a 2 CPU (minutos a 0,5) bloqueando el event
    loop; el deadline de la pata degrada con nota y el legacy responde.
    """
    import time

    from app.services.unified_retrieval import _KnowledgeDegraded, _run_v2_with_deadline

    def lenta():
        time.sleep(0.6)
        return "tarde"

    inicio = time.monotonic()
    with pytest.raises(_KnowledgeDegraded, match="deadline"):
        _run_v2_with_deadline(lenta, timeout_s=0.2)
    assert time.monotonic() - inicio < 0.5
    # El hilo sigue hasta terminar y libera el single-flight: se espera a
    # que lo suelte para no contaminar el test siguiente.
    from app.services import unified_retrieval

    limite = time.monotonic() + 5
    while unified_retrieval._V2_SEARCH_LOCK.locked() and time.monotonic() < limite:
        time.sleep(0.05)
    assert not unified_retrieval._V2_SEARCH_LOCK.locked()


def test_single_flight_v2_no_apila_busquedas():
    """A19: con una busqueda v2 en curso, la segunda degrada al instante."""
    import threading
    import time

    from app.services.unified_retrieval import _KnowledgeDegraded, _run_v2_with_deadline

    en_curso = threading.Event()
    liberar = threading.Event()

    def primera():
        en_curso.set()
        liberar.wait(timeout=5)
        return "ok"

    hilo = threading.Thread(
        target=lambda: _run_v2_with_deadline(primera, timeout_s=5), daemon=True
    )
    hilo.start()
    assert en_curso.wait(timeout=5)
    inicio = time.monotonic()
    with pytest.raises(_KnowledgeDegraded, match="single-flight"):
        _run_v2_with_deadline(lambda: "nunca", timeout_s=5)
    assert time.monotonic() - inicio < 1.0
    liberar.set()
    hilo.join(timeout=5)


def test_guarda_memoria_v2_sin_margen_no_carga_modelos(monkeypatch):
    """A19: sin margen en el cgroup no se cargan e5-large + reranker.

    En prod el backend tiene cap 2,5 GiB y la busqueda medida sube el anon
    ~2,9 GiB: cargarlos ahi es OOM de la API entera. Con margen o sin
    limite conocido, la guarda deja pasar.
    """
    from app.core.config import Settings
    from app.services.knowledge_rag import runtime

    settings = Settings(_env_file=None, knowledge_rag_min_headroom_gb=2.4)
    monkeypatch.setattr(runtime, "_models_warm", False)
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: int(1.8 * (1 << 30)))
    with pytest.raises(runtime.KnowledgeSearchUnavailable, match="sin margen de memoria"):
        runtime.ensure_search_capacity(settings)
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: int(3.9 * (1 << 30)))
    runtime.ensure_search_capacity(settings)
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: None)
    runtime.ensure_search_capacity(settings)
    # Modelos ya calientes: el margen ya lo consumen ellos, no se re-exige.
    monkeypatch.setattr(runtime, "_models_warm", True)
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: 0)
    runtime.ensure_search_capacity(settings)

def test_variantes_una_sola_busqueda_v2_y_legacy_por_variante():
    """A19: la expansion EN viaja como variante, no como segunda frontera.

    Antes library_context invocaba retrieve_unified dos veces y la pata v2
    pagaba dos reranks por pregunta. Ahora v2 se llama una vez (fusiona
    variantes dentro) y el legacy corre por variante intercalado.
    """
    llamadas_legacy = []

    def legacy(q, t, n):
        llamadas_legacy.append(q)
        return [_legacy(text=f"pasaje de {q}", entity_id=len(llamadas_legacy))]

    result = retrieve_unified(
        "margen de seguridad",
        tenant_id=1,
        knowledge_search=lambda q, t, n: ([_v2()], 0),
        legacy_search=legacy,
        lexical_search=lambda q, n: [],
        query_variants=["margin of safety"],
    )
    assert llamadas_legacy == ["margen de seguridad", "margin of safety"]
    assert result.passages[0].origin == "knowledge_rag_v2"
    assert [p.text for p in result.passages[1:]] == [
        "pasaje de margen de seguridad",
        "pasaje de margin of safety",
    ]


def test_single_flight_compartido_chat_y_query(monkeypatch):
    """A20: /query y la pata v2 del chat comparten lock y deadline.

    Antes /query no tenia ni deadline ni single-flight: N consultas
    simultaneas apilaban N reranks en el backend, el OOM que #8161 cerro
    en el chat seguia abierto por esa puerta.
    """
    import threading
    import time

    from app.services.knowledge_rag import runtime
    from app.services.unified_retrieval import _KnowledgeDegraded, _run_v2_with_deadline

    en_curso = threading.Event()
    liberar = threading.Event()

    def primera():
        en_curso.set()
        liberar.wait(timeout=5)
        return "ok"

    hilo = threading.Thread(
        target=lambda: runtime.run_search_bounded(primera, timeout_s=5), daemon=True
    )
    hilo.start()
    assert en_curso.wait(timeout=5)
    inicio = time.monotonic()
    with pytest.raises(_KnowledgeDegraded, match="single-flight"):
        _run_v2_with_deadline(lambda: "nunca", timeout_s=5)
    assert time.monotonic() - inicio < 1.0
    liberar.set()
    hilo.join(timeout=5)


def test_no_marca_caliente_sin_modelos_cargados(monkeypatch):
    """A20: un fallo antes de cargar modelos no desactiva la guarda.

    mark_models_warm en finally tras cualquier intento dejaba la guarda de
    memoria apagada para siempre aunque no se hubiera cargado nada.
    """
    from app.core.config import Settings
    from app.services import hybrid_retrieval
    from app.services.knowledge_rag import runtime

    settings = Settings(_env_file=None, knowledge_rag_reranker_model="")
    monkeypatch.setattr(runtime, "_models_warm", False)
    monkeypatch.setattr(hybrid_retrieval, "_MODEL_CACHE", {})
    assert runtime.mark_models_warm_if_loaded(settings) is False
    assert runtime._models_warm is False
    monkeypatch.setattr(
        hybrid_retrieval,
        "_MODEL_CACHE",
        {("dense", object, settings.knowledge_rag_dense_model): object()},
    )
    assert runtime.mark_models_warm_if_loaded(settings) is True
    assert runtime._models_warm is True


def test_search_capacity_status_dice_la_verdad(monkeypatch):
    """A20: /status expone si la busqueda puede correr en este proceso."""
    from app.core.config import Settings
    from app.services.knowledge_rag import runtime

    settings = Settings(_env_file=None, knowledge_rag_min_headroom_gb=2.4)
    monkeypatch.setattr(runtime, "_models_warm", False)
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: int(1.67 * (1 << 30)))
    status = runtime.search_capacity_status(settings)
    assert status["search_available_in_this_process"] is False
    assert status["headroom_gib"] == pytest.approx(1.67, abs=0.01)
    assert status["search_timeout_s"] == 20.0
    monkeypatch.setattr(runtime, "cgroup_headroom_bytes", lambda: int(3.9 * (1 << 30)))
    assert runtime.search_capacity_status(settings)["search_available_in_this_process"] is True


def test_presupuesto_pata_v2_respeta_plazo_total_del_chat():
    """r18: la pata v2 (20 s fijos) no miraba el plazo total (45 s).

    Con 35 s ya comidos por herramientas, sumaba 20 sincrono y el cliente
    (55 s) abandonaba; ahora recibe restante-reserva de sintesis, y sin
    presupuesto degrada a legacy. Fuera del chat manda el configurado.
    """
    from app.services.unified_retrieval import SYNTHESIS_RESERVE_S, _v2_leg_budget_s

    assert _v2_leg_budget_s(20.0, None) == 20.0
    assert _v2_leg_budget_s(20.0, 45.0) == 20.0
    assert _v2_leg_budget_s(20.0, 25.0) == 25.0 - SYNTHESIS_RESERVE_S
    assert _v2_leg_budget_s(20.0, SYNTHESIS_RESERVE_S) == 0.0
    assert _v2_leg_budget_s(20.0, 3.0) == 0.0
    assert _v2_leg_budget_s(20.0, -5.0) == 0.0


@pytest.mark.parametrize("leg", ["dense", "sparse"])
def test_v2_search_leg_failure_reaches_chat_trace_and_risk(monkeypatch, leg):
    from app.schemas.api import ChatResponse
    from app.services import unified_retrieval as unified
    from app.services.chat_service import _attach_retrieval_diagnostics

    note = f"{leg}_unavailable:TimeoutError"
    monkeypatch.setattr(unified, "_default_knowledge_search", lambda *a, **kw: ([_v2()], 1, [note]))
    got = retrieve_unified(
        "margen de seguridad", tenant_id=1, db=object(), include_lexical=False,
        legacy_search=lambda *args: [],
    )
    assert got.passages[0].verified
    assert got.dropped_unverified == 1
    assert got.notes == [note]
    assert got.degraded == [f"knowledge_rag_v2_{leg}_unavailable"]
    response = ChatResponse(answer="Respuesta", sources=[])
    _attach_retrieval_diagnostics(response, {"notes": got.notes, "degraded": got.degraded})
    assert response.llm_trace["retrieval_notes"] == [note]
    assert response.llm_trace["retrieval_degraded"] == got.degraded
    assert [risk.kind for risk in response.risks] == ["retrieval_degraded"]


def test_skipped_v2_is_degraded_but_off_by_config_is_not():
    from app.services.unified_retrieval import _KnowledgeDisabled, _KnowledgeSkipped

    def run(error):
        def search(*args):
            raise error("expected v2 state")
        return retrieve_unified(
            "margen de seguridad", tenant_id=1, include_lexical=False,
            knowledge_search=search, legacy_search=lambda *args: [_legacy()],
        )

    unavailable = run(_KnowledgeSkipped)
    assert unavailable.degraded == ["knowledge_rag_v2"]
    assert unavailable.abstained_legs == []
    assert unavailable.origins == ["legacy_vector"]
    assert run(_KnowledgeDisabled).degraded == []


def test_chat_attaches_informational_retrieval_notes_without_risk():
    from app.schemas.api import ChatResponse
    from app.services.chat_service import _attach_retrieval_diagnostics

    response = ChatResponse(answer="Respuesta", sources=[], llm_trace={"keep": True})
    _attach_retrieval_diagnostics(response, {"notes": ["disabled by configuration"]})
    assert response.llm_trace["keep"] is True
    assert response.llm_trace["retrieval_notes"] == ["disabled by configuration"]
    assert response.risks == []


@pytest.mark.parametrize("scope, public_only, private_only", [("public", True, False), ("private", False, True)])
def test_explicit_corpus_scope_never_falls_back_to_unscoped_legs(monkeypatch, scope, public_only, private_only):
    from app.services import unified_retrieval as service

    def v2(_question, _tenant, _limit, *, filters, **_kwargs):
        assert filters.corpus == "any"
        assert filters.public_only is public_only
        assert filters.private_only is private_only
        assert not filters.include_public
        return [], 0, []

    monkeypatch.setattr(service, "_default_knowledge_search", v2)
    result = retrieve_unified(
        "margen de seguridad", tenant_id=1, db=object(), corpus_scope=scope,
        legacy_search=lambda *_: [_legacy()], lexical_search=lambda *_: [_lexical()],
    )
    assert result.abstain
    assert not result.passages
    assert not any("TypeError" in note for note in result.notes)
