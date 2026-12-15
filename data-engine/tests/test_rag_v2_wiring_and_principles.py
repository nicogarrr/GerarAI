"""Pruebas de wiring Strategy Lab, Guide Mode, deep-links, sync de tesis y principios/lecciones."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.research_assistant import AssistantRequest, AssistantResponse
from app.core.config import Settings
from app.models.entities import (
    Base,
    Company,
    DecisionLesson,
    InvestmentPrinciple,
    KnowledgeChunk,
    KnowledgeDocument,
    ThesisVersion,
)
from app.models.knowledge_rag import KnowledgeRagSource
from app.services import knowledge_chat, principles_context, research_assistant_service, thesis_knowledge_sync
from app.services.expert_team import RunContext, build_tools
from app.services.strategy_lab_rag_export import export_hook
from app.services.strategy_lab_verdicts import persist_lab_verdict
from app.services.unified_retrieval import RetrievedPassage, UnifiedResult
from app.services.user_context import build_user_context


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


# --- 1. Strategy Lab RAG export wiring & rollback safety --------------------


def test_persist_lab_verdict_commits_and_triggers_export_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db()
    called: list[int] = []
    try:
        monkeypatch.setattr(
            "app.services.strategy_lab_rag_export.export_hook",
            lambda _db, row: called.append(row.id),
        )
        row, created = persist_lab_verdict(
            db,
            1,
            run_key="run-wired-1",
            strategy_key="mom-12-1",
            result={"veredicto": "dudoso", "estado": "ok", "dsr": 0.41, "n_trials": 5, "avisos": []},
            as_of=datetime(2026, 12, 8, tzinfo=UTC),
        )
        assert created is True
        assert called == [row.id]
    finally:
        db.close()


def test_strategy_lab_export_hook_rolls_back_dirty_session_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _db()
    try:
        row, _ = persist_lab_verdict(
            db,
            1,
            run_key="run-dirty-1",
            strategy_key="mom",
            result={"veredicto": "dudoso", "estado": "ok", "avisos": []},
        )
        rollbacks: list[int] = []
        orig_rollback = db.rollback
        monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), orig_rollback()))

        def dirty_fail(_db, _verdict):
            _db.add(
                Company(
                    ticker="DIRTY",
                    name="DIRTY",
                    exchange="X",
                    currency="USD",
                    company_type="operating",
                    valuation_model="unassigned",
                )
            )
            raise RuntimeError("boom")

        monkeypatch.setattr("app.services.strategy_lab_rag_export.export_verdict_summary", dirty_fail)
        export_hook(db, row)
        assert rollbacks
        assert db.query(Company).filter(Company.ticker == "DIRTY").count() == 0
    finally:
        db.close()


# --- 2. Guide Mode hybrid retrieval + fallback ------------------------------


def test_research_assistant_guide_mode_uses_unified_retrieval_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _db()
    try:
        comp = Company(
            ticker="ASTS",
            name="AST SpaceMobile",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
        db.add(comp)
        db.commit()

        def fake_unified(*_a, **_kw):
            return UnifiedResult(
                passages=[
                    RetrievedPassage(
                        origin="knowledge_rag_v2",
                        text="Direct-to-device satellite service cleared FCC testing.",
                        title="ASTS 10-K 2025",
                        source_uri="https://www.sec.gov/Archives/edgar/data/1780312/000178031226000010/asts.htm",
                        label="kr:chunk-9",
                        verified=True,
                        verification="citation_hash",
                        page_number=14,
                        point_id="chunk-9",
                        as_of="2025-12-31",
                    )
                ]
            )

        monkeypatch.setattr("app.services.unified_retrieval.retrieve_unified", fake_unified)
        resp = AssistantResponse.model_validate(
            research_assistant_service.answer(
                db,
                AssistantRequest(
                    mode="guide",
                    ticker="ASTS",
                    question="¿Qué dice la compañía sobre las pruebas de la FCC?",
                ),
            )
        )
        assert resp.status == "answered"
        assert resp.citations[0].id == "kr:chunk-9"
        assert resp.citations[0].url == (
            "https://www.sec.gov/Archives/edgar/data/1780312/000178031226000010/asts.htm#page=14"
        )

        # Fallback limpio cuando RAG esta vacio/apagado
        monkeypatch.setattr(
            "app.services.unified_retrieval.retrieve_unified",
            lambda *_a, **_kw: UnifiedResult(passages=[], notes=["disabled"]),
        )
        missing = AssistantResponse.model_validate(
            research_assistant_service.answer(
                db,
                AssistantRequest(
                    mode="guide",
                    ticker="ASTS",
                    question="¿Qué dice la compañía sobre las pruebas de la FCC?",
                ),
            )
        )
        assert missing.status == "insufficient_data"
    finally:
        db.close()


# --- 3. Deep-link citation builder ------------------------------------------


def test_deep_link_citation_builder_and_citation_contract() -> None:
    db = _db()
    try:
        doc_pdf = KnowledgeDocument(
            tenant_id=1,
            title="Carta 2020",
            author="Buffett",
            document_type="fund_letter",
            status="ready",
            source_url="https://example.org/carta.pdf",
        )
        doc_thesis = KnowledgeDocument(
            tenant_id=1,
            title="Tesis AAPL v3",
            author="GerarAI",
            document_type="own_thesis",
            status="ready",
            ticker="AAPL",
            metadata_={"auto": "thesis", "ticker": "AAPL", "thesis_version": 3},
        )
        doc_sec = KnowledgeDocument(
            tenant_id=1,
            title="10-K AAPL",
            author="Apple Inc.",
            document_type="other",
            status="ready",
            ticker="AAPL",
            metadata_={"cik": "0000320193", "accession": "0000320193-25-000106"},
        )
        db.add_all([doc_pdf, doc_thesis, doc_sec])
        db.flush()
        c_pdf = KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc_pdf.id, chunk_index=0, content="Quote", page_number=8
        )
        c_thesis = KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc_thesis.id, chunk_index=0, content="Quote"
        )
        c_sec = KnowledgeChunk(
            tenant_id=1, knowledge_document_id=doc_sec.id, chunk_index=0, content="Quote"
        )
        db.add_all([c_pdf, c_thesis, c_sec])
        db.commit()

        cit_pdf = knowledge_chat._citation(c_pdf, doc_pdf, "Quote")
        assert cit_pdf["source_url"] == "https://example.org/carta.pdf#page=8"
        assert cit_pdf["chunk_id"] == c_pdf.id

        cit_thesis = knowledge_chat._citation(c_thesis, doc_thesis, "Quote")
        assert cit_thesis["source_url"] == f"/research/AAPL?view=tesis&thesis_version=3#chunk-{c_thesis.id}"

        cit_sec = knowledge_chat._citation(c_sec, doc_sec, "Quote")
        assert cit_sec["source_url"] == (
            "https://www.sec.gov/Archives/edgar/data/320193/"
            f"000032019325000106/0000320193-25-000106-index.htm#chunk-{c_sec.id}"
        )

        # Rechaza esquemas inseguros
        assert knowledge_chat.build_citation_deep_link(source_url="javascript:alert(1)", chunk_id=1) is None
    finally:
        db.close()


# --- 4. Thesis knowledge sync -> knowledge_rag_v2 ---------------------------


def test_thesis_knowledge_sync_enqueues_to_rag_v2_when_enabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db()
    try:
        comp = Company(
            ticker="KKR",
            name="KKR & Co.",
            exchange="NYSE",
            currency="USD",
            company_type="holding",
            valuation_model="unassigned",
        )
        db.add(comp)
        db.flush()
        thesis = ThesisVersion(
            tenant_id=1,
            company_id=comp.id,
            version=4,
            status="published",
            thesis_markdown="# Tesis KKR",
            executive_summary="Compounding AUM.",
            rating="buy",
        )
        db.add(thesis)
        db.commit()

        settings = Settings(
            _env_file=None,
            knowledge_rag_enabled=True,
            knowledge_rag_inbox_dir=tmp_path,
            knowledge_rag_max_file_mb=60,
        )
        sent: list[tuple[int, int | None]] = []
        res = thesis_knowledge_sync._export_thesis_to_rag_v2(
            db,
            comp,
            thesis,
            "# Tesis KKR v4\n\nComisiones recurrentes estables.",
            settings=settings,
            dispatch=lambda sid, *, tenant_id: sent.append((sid, tenant_id)),
        )
        assert res["status"] == "queued" and res["dispatched"] is True
        src = db.get(KnowledgeRagSource, res["source_id"])
        assert src is not None
        assert src.doc_type == "memo" and src.rights == "private_use"
        assert src.source_uri == "app://theses/KKR/v4"
        assert sent == [(src.id, 1)]

        # Fail-safe cuando RAG v2 esta desactivado
        off = thesis_knowledge_sync._export_thesis_to_rag_v2(
            db,
            comp,
            thesis,
            "# Tesis KKR",
            settings=Settings(_env_file=None, knowledge_rag_enabled=False, knowledge_rag_inbox_dir=tmp_path),
        )
        assert off == {"status": "disabled"}
    finally:
        db.close()


# --- 5. InvestmentPrinciple & DecisionLesson memory loop --------------------


def test_principles_context_user_context_and_expert_tool_tenant_isolated() -> None:
    db = _db()
    try:
        aapl = Company(
            ticker="AAPL",
            name="Apple Inc.",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="standard_dcf",
        )
        msft = Company(
            ticker="MSFT",
            name="Microsoft Corp.",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="standard_dcf",
        )
        db.add_all([aapl, msft])
        db.flush()

        # Tenant 1: 1 principio global aprobado, 1 especifico AAPL aprobado,
        # 1 especifico MSFT aprobado, 1 propuesto (excluido), 1 leccion aprobada, 1 propuesta (excluida)
        db.add_all(
            [
                InvestmentPrinciple(
                    tenant_id=1,
                    knowledge_document_id=1,
                    principle="Exigir margen de seguridad minimo del 25%.",
                    principle_fingerprint="fp1",
                    category="valoracion",
                    applies_to_company_ids=[],
                    exact_fragment="frag 1",
                    confidence=Decimal("0.9"),
                    status="approved",
                    approved_at=datetime(2026, 12, 1, tzinfo=UTC),
                ),
                InvestmentPrinciple(
                    tenant_id=1,
                    knowledge_document_id=1,
                    principle="Vigilar retencion de servicios en ecosistema iOS.",
                    principle_fingerprint="fp2",
                    category="foso",
                    applies_to_company_ids=[aapl.id],
                    exact_fragment="frag 2",
                    confidence=Decimal("0.9"),
                    status="approved",
                    approved_at=datetime(2026, 12, 2, tzinfo=UTC),
                ),
                InvestmentPrinciple(
                    tenant_id=1,
                    knowledge_document_id=1,
                    principle="Solo aplica a MSFT Azure margins.",
                    principle_fingerprint="fp3",
                    category="margen",
                    applies_to_company_ids=[msft.id],
                    exact_fragment="frag 3",
                    confidence=Decimal("0.9"),
                    status="approved",
                    approved_at=datetime(2026, 12, 3, tzinfo=UTC),
                ),
                InvestmentPrinciple(
                    tenant_id=1,
                    knowledge_document_id=1,
                    principle="PROPUESTO NO APROBADO.",
                    principle_fingerprint="fp4",
                    category="general",
                    applies_to_company_ids=[],
                    exact_fragment="frag 4",
                    confidence=Decimal("0.5"),
                    status="proposed",
                ),
                DecisionLesson(
                    tenant_id=1,
                    company_id=aapl.id,
                    taxonomy="valuation_anchoring",
                    lesson="No anclarse al maximo historico tras subida de multiplos.",
                    future_application="Recalcular FCF yield antes de ampliar.",
                    status="approved",
                ),
                DecisionLesson(
                    tenant_id=1,
                    company_id=aapl.id,
                    taxonomy="thesis_drift",
                    lesson="LECCION PROPUESTA NO APROBADA.",
                    future_application="Ignorar.",
                    status="proposed",
                ),
            ]
        )
        db.commit()

        # Tenant 2: secreto que nunca debe aparecer en tenant 1
        db.info["tenant_id"] = 2
        db.add_all(
            [
                InvestmentPrinciple(
                    tenant_id=2,
                    knowledge_document_id=2,
                    principle="SECRETO TENANT 2.",
                    principle_fingerprint="fp_t2",
                    category="general",
                    applies_to_company_ids=[],
                    exact_fragment="secret",
                    confidence=Decimal("0.9"),
                    status="approved",
                ),
                DecisionLesson(
                    tenant_id=2,
                    company_id=aapl.id,
                    taxonomy="thesis_drift",
                    lesson="LECCION SECRETA TENANT 2.",
                    future_application="Secreto.",
                    status="approved",
                ),
            ]
        )
        db.commit()
        db.info["tenant_id"] = 1

        # 1) principles_context para AAPL: incluye global + AAPL, excluye MSFT/propuestos/tenant 2
        summary = principles_context.format_principles_and_lessons(
            db, tenant_id=1, company_id=aapl.id, max_chars=600
        )
        assert summary["provenance"] == "OFICIAL"
        assert len(summary["summary"]) <= 600
        assert "[OFICIAL]" in summary["summary"]
        assert "ecosistema iOS" in summary["summary"]
        assert "margen de seguridad" in summary["summary"]
        assert "No anclarse al maximo historico" in summary["summary"]
        assert "MSFT Azure" not in summary["summary"]
        assert "PROPUESTO NO APROBADO" not in summary["summary"]
        assert "LECCION PROPUESTA NO APROBADA" not in summary["summary"]
        assert "SECRETO TENANT 2" not in summary["summary"]
        assert "LECCION SECRETA TENANT 2" not in summary["summary"]

        # 2) user_context incluye secciones principios y lecciones
        ctx = build_user_context(db, today=date(2026, 12, 8))
        assert ctx is not None
        rendered = ctx.render()
        assert "Principios de inversión (/knowledge)" in rendered
        assert "Lecciones aprobadas (/research/TICKER/decision-lessons)" in rendered
        assert "[OFICIAL]" in rendered
        assert "SECRETO TENANT 2" not in rendered

        # 3) expert_team tool investment_principles_and_lessons
        tools = build_tools(db, today=date(2026, 12, 8))
        assert "investment_principles_and_lessons" in tools
        out = tools["investment_principles_and_lessons"].fn(
            RunContext(tenant_id=1, ticker="AAPL")
        )
        assert out is not None
        assert out.source["provenance"] == "OFICIAL"
        assert out.data["provenance"] == "OFICIAL"
        assert "ecosistema iOS" in out.data["summary"]
        assert "MSFT Azure" not in out.data["summary"]
        assert "SECRETO TENANT 2" not in out.data["summary"]

        # Tenant invalido o sesion discordante falla cerrado
        assert (
            tools["investment_principles_and_lessons"].fn(
                RunContext(tenant_id="1", ticker="AAPL")  # type: ignore[arg-type]
            )
            is None
        )
        assert (
            tools["investment_principles_and_lessons"].fn(
                RunContext(tenant_id=2, ticker="AAPL")
            )
            is None
        )
        db.info["tenant_id"] = 2
        out_t2 = tools["investment_principles_and_lessons"].fn(
            RunContext(tenant_id=2, ticker="AAPL")
        )
        assert out_t2 is not None
        assert "SECRETO TENANT 2" in out_t2.data["summary"]
        assert "ecosistema iOS" not in out_t2.data["summary"]
    finally:
        db.close()


def test_thesis_exports_keep_separate_immutable_files(tmp_path: Path) -> None:
    from hashlib import sha256

    from sqlalchemy.orm import sessionmaker

    settings = Settings(
        _env_file=None, knowledge_rag_enabled=True, knowledge_rag_inbox_dir=tmp_path,
    )
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    # Dos sesiones con los mismos datos de empresa y versión que llegan al exportador.
    session_factory = sessionmaker(engine)
    company = Company(ticker="AAPL")
    exported = []
    for tenant_id, text in ((1, "Tesis A"), (2, "Tesis B"), (1, "Tesis A corregida")):
        with session_factory(info={"tenant_id": tenant_id}) as db:
            result = thesis_knowledge_sync._export_thesis_to_rag_v2(
                db, company, ThesisVersion(tenant_id=tenant_id, version=3), text,
                settings=settings, dispatch=lambda *args, **kwargs: None,
            )
            assert result["status"] == "queued", result
            source = db.get(KnowledgeRagSource, result["source_id"])
            assert source is not None
            assert source.tenant_id == tenant_id
            exported.append((source.filename, source.sha256, text))
    assert len({filename for filename, _, _ in exported}) == 3
    for filename, digest, text in exported:
        body = (tmp_path / filename).read_bytes()
        assert body == text.encode()
        assert digest == sha256(body).hexdigest()


def test_thesis_exports_stay_immutable_and_worker_uses_shared_storage(tmp_path: Path) -> None:
    from hashlib import sha256

    from qdrant_client import QdrantClient
    from sqlalchemy.orm import sessionmaker

    from app.services.knowledge_rag.jobs import run_ingest_job
    from app.services.knowledge_rag.store import KnowledgeStore
    from tests.knowledge_rag_helpers import FakeEmbedder, fake_count

    manual_inbox = tmp_path / "manual-unwritable"
    manual_inbox.write_text("El productor no tiene un inbox de operación escribible.")
    shared = tmp_path / "shared-volume"
    settings = Settings(
        _env_file=None, knowledge_rag_enabled=True, knowledge_rag_inbox_dir=manual_inbox,
        knowledge_rag_export_dir=shared, knowledge_rag_min_free_gb=0,
    )
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    company = Company(ticker="AAPL")
    exported = []
    for tenant_id, text in ((1, "Tesis A con margen de seguridad."), (2, "Tesis B con liquidez."),
                            (1, "Tesis A corregida con nuevos datos.")):
        with factory(info={"tenant_id": tenant_id}) as db:
            result = thesis_knowledge_sync._export_thesis_to_rag_v2(
                db, company, ThesisVersion(tenant_id=tenant_id, version=3), text,
                settings=settings, dispatch=lambda *args, **kwargs: None,
            )
            assert result["status"] == "queued", result
            source = db.get(KnowledgeRagSource, result["source_id"])
            assert source is not None and source.tenant_id == tenant_id
            exported.append((source.id, source.filename, source.sha256, text, tenant_id))
    assert len({filename for _, filename, _, _, _ in exported}) == 3
    for _, filename, digest, text, _ in exported:
        body = (shared / filename).read_bytes()
        assert body == text.encode() and digest == sha256(body).hexdigest()
    store = KnowledgeStore(QdrantClient(":memory:"), "internal-export-fixture")
    for source_id, _, _, _, tenant_id in exported:
        with factory(info={"tenant_id": tenant_id}) as db:
            result = run_ingest_job(db, source_id, settings, store=store, embedder=FakeEmbedder(), counter=fake_count)
            assert result["status"] == "ok", result
