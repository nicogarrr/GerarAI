"""Huecos de rama de ThesisService._generate_atomic: dedupe por fingerprint,
firma insufficient sin savepoint, mapa de estados y trazas de narrativa.

Todo lo pesado (valoración, auditor, narrativa, grafo, red team) se dobla;
lo que se prueba es la decisión de _generate_atomic, no los colaboradores.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services import thesis_service as module
from app.services.red_team_service import RedTeamService
from app.services.thesis_evidence_service import ThesisEvidenceService
from app.services.thesis_graph_service import ThesisGraphService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str = "POOL") -> Company:
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Distribution", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


VALUATION_OK = {
    "status": "ok",
    "publishable": False,
    "current_price": 80,
    "base_value": 100,
    "expected_value": 110,
    "margin_of_safety": 0.2,
    "trace": {},
}

VALUATION_INSUFFICIENT = {
    "status": "insufficient_data",
    "publishable": False,
    "current_price": 80,
    "missing_inputs": ["revenue"],
    "trace": {},
}


def _service(monkeypatch, valuation: dict, *, audit_passed: bool = True):
    service = module.ThesisService()
    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", lambda *a: {})
    monkeypatch.setattr(module, "_prepare_thesis_experts", lambda *a, **k: None)
    monkeypatch.setattr(module.LongTermModelService, "build", lambda *a, **k: {})
    monkeypatch.setattr(service.valuation_service, "value_company", lambda *a: dict(valuation))
    monkeypatch.setattr(service.valuation_service, "persist_output", lambda *a, **k: None)
    monkeypatch.setattr(module.FinancialSnapshotBuilder, "build", lambda *a: SimpleNamespace(
        facts={}, excluded_present=[]))
    audit = SimpleNamespace(passed=audit_passed, source_coverage_score=100, unsupported_claims=[],
                            weak_claims=[], data_conflicts=[], required_fixes=[], as_dict=lambda: {})
    monkeypatch.setattr(service.auditor, "audit", lambda **k: audit)
    monkeypatch.setattr(service, "_build_claims", lambda *a: [])
    # El render real siempre cierra con la salvedad fija; el doble la imita
    # porque generate() falla ruidosamente si el memo no la trae.
    salvedad = "\n\n" + module.SALVEDAD_MEMO_ES + "\n"
    monkeypatch.setattr(service, "_render_markdown", lambda *a, **k: "# Fixture" + salvedad)
    monkeypatch.setattr(module, "retrieve_thesis_context", lambda *a: [])
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    monkeypatch.setattr(ThesisGraphService, "build", lambda *a, **k: None)
    monkeypatch.setattr(RedTeamService, "run", lambda *a, **k: None)
    return service


def _version_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(ThesisVersion))


def test_same_fingerprint_returns_existing_without_new_version(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert _version_count(db) == 1
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


def test_same_fingerprint_inside_savepoint_rolls_back_and_returns_existing(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    again = service.generate(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


def test_same_insufficient_signature_without_savepoint_returns_existing(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_INSUFFICIENT)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert first.status == "insufficient_data"
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1


@pytest.mark.parametrize(
    ("status", "publishable", "audit_passed", "expected"),
    [
        ("partial", False, True, "draft"),
        ("partial", False, False, "draft_failed_audit"),
        ("ok", False, False, "draft_failed_audit"),
        ("ok", False, True, "draft"),
    ],
)
def test_generation_status_follows_valuation_and_audit(db, monkeypatch, status, publishable, audit_passed, expected):
    _company(db)
    valuation = {**VALUATION_OK, "status": status, "publishable": publishable}
    service = _service(monkeypatch, valuation, audit_passed=audit_passed)
    version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert version.status == expected


def test_deep_narrative_and_expert_inputs_are_persisted_in_basis(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: {
        "sections": [{"titulo": "Narrativa profunda", "parrafos": ["Analisis del modelo."]}],
        "model": "go-x",
        "requested_model": "go-x",
        "fallback_trail": [],
        "provider": "hy4-go-zero",
    })
    monkeypatch.setattr(module, "_expert_inputs_from_pipeline", lambda *a, **k: {"resumen": "x"})
    version = service._generate_atomic(
        db, "POOL", force_new_version=True, stored_evidence_only=True, include_deep_narrative=True,
    )
    assert version.valuation_basis["expert_inputs"] == {"resumen": "x"}
    narrative = version.valuation_basis["narrative_model"]
    assert narrative["model"] == "go-x"
    assert narrative["workflow"] == "thesis_deep_narrative"


def test_same_fingerprint_with_savepoint_rolls_back_explicitly(db, monkeypatch):
    """El atajo por fingerprint debe liberar el savepoint recibido."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    savepoint = MagicMock()
    again = service._generate_atomic(db, "POOL", savepoint=savepoint, stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1
    savepoint.rollback.assert_called_once_with()


def test_same_insufficient_signature_with_savepoint_rolls_back_explicitly(db, monkeypatch):
    """El atajo por firma insufficient tambien debe liberar el savepoint."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_INSUFFICIENT)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert first.status == "insufficient_data"
    savepoint = MagicMock()
    again = service._generate_atomic(db, "POOL", savepoint=savepoint, stored_evidence_only=True)
    assert again.id == first.id
    assert _version_count(db) == 1
    savepoint.rollback.assert_called_once_with()


def test_force_new_version_creates_new_version_even_with_same_fingerprint(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    second = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert second.id != first.id
    assert second.version == first.version + 1
    assert _version_count(db) == 2


# --- _generate_with_scope: guardia del savepoint y fases ---------------------

def test_fallo_de_generacion_revierte_el_savepoint_y_relanza(db, monkeypatch):
    """Con savepoint vivo el fallo lo revierte y el error ORIGINAL es el que sube."""
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("modelo roto")

    monkeypatch.setattr(module.LongTermModelService, "build", boom)
    savepoints = []
    real_begin_nested = db.begin_nested

    def spy():
        sp = real_begin_nested()
        savepoints.append(sp)
        return sp

    monkeypatch.setattr(db, "begin_nested", spy)
    with pytest.raises(RuntimeError, match="modelo roto"):
        service.generate(db, "POOL", stored_evidence_only=True)
    assert savepoints and not savepoints[0].is_active


def test_savepoint_cerrado_no_se_revierte_dos_veces(db, monkeypatch):
    """Si la fase ya confirmó y cerró el savepoint, el fallo no intenta revertirlo
    (antes: ResourceClosedError enmascaraba el fallo real)."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("modelo roto")

    monkeypatch.setattr(module.LongTermModelService, "build", boom)
    savepoint = MagicMock()
    savepoint.is_active = False
    monkeypatch.setattr(db, "begin_nested", lambda: savepoint)
    with pytest.raises(RuntimeError, match="modelo roto"):
        service.generate(db, "POOL", stored_evidence_only=True)
    savepoint.rollback.assert_not_called()


def test_savepoint_rollback_que_falla_no_enmascara_el_error(db, monkeypatch):
    """Un rollback que revienta se registra y el error original sigue subiendo."""
    from unittest.mock import MagicMock

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("modelo roto")

    monkeypatch.setattr(module.LongTermModelService, "build", boom)
    savepoint = MagicMock()
    savepoint.is_active = True
    savepoint.rollback.side_effect = RuntimeError("ResourceClosedError")
    monkeypatch.setattr(db, "begin_nested", lambda: savepoint)
    with pytest.raises(RuntimeError, match="modelo roto"):
        service.generate(db, "POOL", stored_evidence_only=True)
    savepoint.rollback.assert_called_once_with()


def test_phase_callback_recibe_las_fases_reales(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    fases = []
    service._generate_atomic(
        db, "POOL", force_new_version=True, phase_callback=fases.append,
        stored_evidence_only=True,
    )
    assert fases[:3] == ["collect_evidence", "build_fundamental_model", "run_valuation"]


def test_ticker_desconocido_lanza(db, monkeypatch):
    service = _service(monkeypatch, VALUATION_OK)
    with pytest.raises(ValueError, match="Unknown ticker"):
        service._generate_atomic(db, "NOPE", stored_evidence_only=True)


# --- _generate_atomic: evidencia y gates que no rompen la tesis --------------

def test_sin_stored_usa_collect_y_si_falla_sigue_sin_evidencia(db, monkeypatch):
    """No stored: la evidencia viene de collect; si collect cae, la tesis sale igual."""
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    llamadas = []
    monkeypatch.setattr(
        ThesisEvidenceService, "collect",
        lambda self, db, company: llamadas.append(company.ticker) or {"sources": {}},
    )
    service._generate_atomic(db, "POOL", force_new_version=True)
    assert llamadas == ["POOL"]

    def boom(*a, **k):
        raise RuntimeError("red caida")

    monkeypatch.setattr(ThesisEvidenceService, "collect", boom)
    service._generate_atomic(db, "POOL", force_new_version=True)
    assert _version_count(db) == 2


def test_evidencia_guardada_no_pisa_la_del_recibo(db, monkeypatch):
    """Merge por setdefault: lo que ya venía en el recibo SEC manda sobre lo guardado."""
    import app.services.tracked_evidence as tracked_mod

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(
        tracked_mod, "tracked_evidence",
        lambda receipt: {"sources": {"news": {"items": [{"title": "recibo"}]}}},
    )
    monkeypatch.setattr(
        ThesisEvidenceService, "collect_stored",
        lambda *a: {"sources": {"news": {"items": [{"title": "guardado"}]}, "filings": {"items": [{"form": "10-K"}]}}},
    )
    capturado = {}

    def huella(db, company, valuation, model, news_items, *, include_price=True):
        capturado["news_items"] = list(news_items)
        return "huella"

    monkeypatch.setattr(service, "_input_fingerprint", huella)
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert [i["title"] for i in capturado["news_items"]] == ["recibo"]


def test_merge_de_evidencia_guardada_que_falla_no_rompe(db, monkeypatch):
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("lectura rota")

    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", boom)
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert _version_count(db) == 1


def test_control_de_consenso_que_falla_se_registra_en_la_traza(db, monkeypatch):
    import app.services.thesis_consensus_service as consensus_mod
    import app.valuation.engines.base as engines_base

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("fuente caida")

    monkeypatch.setattr(consensus_mod, "apply_consensus_control", boom)
    capturado = {}
    monkeypatch.setattr(engines_base, "apply_publication_blockers",
                        lambda v: capturado.setdefault("v", v))
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert capturado["v"]["consensus_check"] == {"status": "error:RuntimeError"}


def test_puerta_de_impulsores_que_falla_se_registra_en_la_traza(db, monkeypatch):
    import app.services.value_driver_publication_service as drivers_mod
    import app.valuation.engines.base as engines_base

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(*a, **k):
        raise RuntimeError("inventario roto")

    monkeypatch.setattr(drivers_mod, "value_driver_gate", boom)
    capturado = {}
    monkeypatch.setattr(engines_base, "apply_publication_blockers",
                        lambda v: capturado.setdefault("v", v))
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert capturado["v"]["value_drivers"] == {"status": "error:RuntimeError"}


def test_sincronizacion_de_blockers_que_falla_no_rompe_la_tesis(db, monkeypatch):
    import app.valuation.engines.base as engines_base

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def boom(v):
        raise RuntimeError("blockers rotos")

    monkeypatch.setattr(engines_base, "apply_publication_blockers", boom)
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert _version_count(db) == 1


def test_fingerprint_distinto_mismo_contenido_reutiliza_y_estampa(db, monkeypatch):
    """Sin force: huella distinta con contenido visible idéntico no
    versiona (puerta de contenido, ASTS v52-v75); la huella nueva queda
    estampada y solo un contenido distinto crea versión."""
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    huella_inicial = first.input_fingerprint
    monkeypatch.setattr(module.LongTermModelService, "build",
                        lambda *a, **k: {"persistence": {"input_fingerprint": "otra-huella"}})
    second = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert second.id == first.id
    assert _version_count(db) == 1
    assert second.input_fingerprint != huella_inicial
    # Contenido distinto Y huella distinta: la huella sola no ve el
    # valor base, así que sin otra huella el atajo reutilizaría.
    monkeypatch.setattr(module.LongTermModelService, "build",
                        lambda *a, **k: {"persistence": {"input_fingerprint": "tercera-huella"}})
    monkeypatch.setattr(service.valuation_service, "value_company",
                        lambda *a: {**VALUATION_OK, "base_value": 101})
    third = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert third.id != first.id
    assert _version_count(db) == 2


def test_firma_insufficient_distinta_crea_nueva_version(db, monkeypatch):
    """Una insufficient con firma distinta (otros inputs faltantes) no reutiliza la vieja."""
    _company(db)
    service = _service(monkeypatch, VALUATION_INSUFFICIENT)
    first = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert first.status == "insufficient_data"
    cambiada = {**VALUATION_INSUFFICIENT, "missing_inputs": ["wacc"]}
    monkeypatch.setattr(service.valuation_service, "value_company", lambda *a: dict(cambiada))
    second = service._generate_atomic(db, "POOL", stored_evidence_only=True)
    assert second.id != first.id
    assert _version_count(db) == 2


def test_aprobacion_que_falla_no_rompe_la_generacion(db, monkeypatch):
    """El aviso de aprobación (Telegram) es best-effort: si revienta, la tesis sale igual."""
    import app.services.thesis_approval_service as approval_mod

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(ThesisEvidenceService, "collect", lambda *a, **k: {})

    def boom(*a, **k):
        raise RuntimeError("telegram caido")

    monkeypatch.setattr(approval_mod, "maybe_request_thesis_approval", boom)
    service._generate_atomic(db, "POOL", force_new_version=True)
    assert _version_count(db) == 1


def test_stored_evidence_only_no_pide_aprobacion(db, monkeypatch):
    """Las tesis tracked (stored_evidence_only) no disparan la petición de aprobación."""
    import app.services.thesis_approval_service as approval_mod

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    llamadas = []
    monkeypatch.setattr(approval_mod, "maybe_request_thesis_approval",
                        lambda *a, **k: llamadas.append(a))
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert llamadas == []


def test_tesis_normal_si_pide_aprobacion(db, monkeypatch):
    """Camino positivo: una tesis normal (no tracked) sí dispara la petición."""
    import app.services.thesis_approval_service as approval_mod

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(ThesisEvidenceService, "collect", lambda *a, **k: {})
    llamadas = []
    monkeypatch.setattr(approval_mod, "maybe_request_thesis_approval",
                        lambda *a, **k: llamadas.append(a))
    thesis = service._generate_atomic(db, "POOL", force_new_version=True)
    assert len(llamadas) == 1
    assert llamadas[0][1].id == thesis.id
    assert llamadas[0][2] == "POOL"


def test_published_thesis_same_inputs_never_calls_llm_again(db, monkeypatch):
    """Contrato PR5: una tesis ya generada NO se regenera.

    Con el mismo fingerprint la fase LLM ni siquiera se invoca: la narrativa
    publicada queda intacta y no se gasta cuota del modelo.
    """
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    calls = []
    narrative = {
        "sections": [{"titulo": "Narrativa profunda", "parrafos": ["Analisis del modelo."]}],
        "model": "deepseek-v4.1-flash",
        "requested_model": "deepseek-v4.1-flash",
        "fallback_trail": [],
        "provider": "opencode-go",
    }

    def spy(*a, **k):
        calls.append(1)
        return narrative

    monkeypatch.setattr(module, "maybe_deep_narrative", spy)
    first = service._generate_atomic(
        db, "POOL", force_new_version=True, stored_evidence_only=True, include_deep_narrative=True,
    )
    assert len(calls) == 1
    again = service._generate_atomic(db, "POOL", stored_evidence_only=True, include_deep_narrative=True)
    assert again.id == first.id
    assert len(calls) == 1  # sin segunda llamada: ni cuota ni regeneracion
    assert again.narrative_sections == first.narrative_sections
    assert _version_count(db) == 1


def test_deep_narrative_failure_keeps_deterministic_narrative(db, monkeypatch):
    """Sin capa LLM la tesis lleva sintesis determinista estructurada desde
    los datos de la corrida (mode factual, sin modelo), nunca «Sin datos»
    habiendo hechos anclados ni una narrativa LLM a medias."""
    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    assert _version_count(db) == 1
    trace = version.valuation_basis.get("narrative_model") or {}
    assert trace.get("mode") == "factual"
    assert trace.get("model") is None
    assert all(s.get("titulo") != "Narrativa profunda" for s in version.narrative_sections)
    assert any(
        s.get("titulo") == "Síntesis determinista desde datos ingeridos"
        for s in version.narrative_sections
    )


@pytest.mark.parametrize("leg,partial", [
    ("company_documents", True), ("legacy_vector", True),
    ("knowledge_rag_v2_abstained", False), (None, False),
])
def test_evidence_degradation_persists_per_version_without_diagnostic_text(db, monkeypatch, leg, partial):
    from app.api.routes.thesis import thesis_versions

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)

    def retrieve(_session, _company, diagnostics):
        diagnostics.update(degraded=[leg] if leg else [], notes=["private-downstream-detail"])
        return []

    monkeypatch.setattr(module, "retrieve_thesis_context", retrieve)
    v = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    db.expire_all()
    [payload] = thesis_versions("POOL", page=1, page_size=25, db=db)
    assert payload["id"] == v.id
    assert (payload["valuation_basis"].get("evidence_degraded") is True) is partial
    assert ("Evidencia parcial" in payload["thesis_markdown"]) is partial
    assert "private-downstream-detail" not in repr(payload)


def test_thesis_version_keeps_company_and_sql_library_when_library_search_fails(db, monkeypatch):
    from app.api.routes.thesis import thesis_versions
    from app.models import Document, DocumentChunk, KnowledgeChunk, KnowledgeDocument, Tenant
    from app.services.rag import RAGIndex
    from app.services.thesis_context import retrieve_thesis_context

    tenant = Tenant(external_id="thesis-evidence", name="Test")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    company = _company(db)
    filing = Document(company_id=company.id, title="10-K", source_type="sec_filing")
    letter = KnowledgeDocument(title="Carta del fondo", document_type="fund_letter", status="ready")
    db.add_all([filing, letter])
    db.flush()
    chunk = DocumentChunk(document_id=filing.id, chunk_index=0, text="Extracto de empresa")
    doctrine = KnowledgeChunk(
        knowledge_document_id=letter.id, chunk_index=0, content="Capital allocation and business risks.",
    )
    db.add_all([chunk, doctrine])
    db.commit()

    def search(self, query, **kwargs):
        if kwargs.get("ticker") == "POOL":
            return [{"entity_type": "document_chunk", "entity_id": chunk.id}]
        raise RuntimeError("private-downstream-detail")

    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(module, "retrieve_thesis_context", retrieve_thesis_context)
    monkeypatch.setattr(module, "prepare_news_narrative", lambda *a: [])
    monkeypatch.setattr(service, "_stamp_research_cache", lambda *a: None)
    monkeypatch.setattr(RAGIndex, "search", search)
    service.generate(db, "POOL", force_new_version=True, stored_evidence_only=True)
    db.expire_all()
    [payload] = thesis_versions("POOL", page=1, page_size=25, db=db)
    memo = payload["thesis_markdown"]
    assert "Extracto de empresa" in memo
    assert "Doctrina de inversión (no es un dato financiero de esta empresa): Carta del fondo" in memo
    assert "Capital allocation and business risks." in memo
    assert payload["valuation_basis"]["evidence_degraded"] is True
    assert "Evidencia parcial" in memo
    assert "private-downstream-detail" not in repr(payload)
