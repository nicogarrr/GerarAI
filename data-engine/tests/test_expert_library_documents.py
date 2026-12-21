"""The Cerebro library specialist's evidence comes from scoped SQL, not the model."""

import asyncio
import json

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, KnowledgeChunk, KnowledgeDocument
from app.services.expert_team.chat import render
from app.services.expert_team.coordinator import ExpertTeam
from app.services.expert_team.models import RunContext
from app.services.expert_team.roster import default_experts
from app.services.expert_team.tools import build_tools

QUESTION = "¿Qué dicen mis notas de la Biblioteca sobre dilución de ASTS?"


def test_library_reads_only_current_tenant_documents_and_cites_the_exact_source():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Company(ticker="ASTS", name="AST SpaceMobile", exchange="NASDAQ", currency="USD",
                       company_type="operating", valuation_model="dcf"))
        for owner, chunk_owner, ticker, status, marker in (
            (1, 1, "ASTS", "ready", "original privado"),
            (2, 2, "ASTS", "ready", "otra cuenta"),
            (1, 2, "ASTS", "ready", "fragmento cruzado"),
            (1, 1, "MSFT", "ready", "otra empresa"),
            (1, 1, "ASTS", "pending", "no preparado"),
        ):
            doc = KnowledgeDocument(tenant_id=owner, ticker=ticker, status=status,
                                    title=marker, document_type="personal_note")
            db.add(doc)
            db.flush()
            if marker == "original privado":
                doc_id = doc.id
            db.add(KnowledgeChunk(tenant_id=chunk_owner, knowledge_document_id=doc.id, chunk_index=0,
                                  content=f"La dilución afecta a los accionistas: {marker}.", page_number=1))
        db.commit()
        db.info["tenant_id"] = 1

        captured = []

        async def fake_reasoner(_system, user, _tokens, _task):
            rows = json.loads(user)["evidence"]
            captured.extend(rows)
            evidence_id = next(row["id"] for row in rows if row["tool"] == "library_document_excerpts")
            return json.dumps({"summary": "", "stance": "neutral", "claims": [{
                "text": "La nota trata la dilución de los accionistas.", "citations": [evidence_id],
            }]})

        role = next(spec for spec in default_experts() if spec.name == "library_rag")
        tools = build_tools(db)
        team = ExpertTeam([role], tools, fake_reasoner)
        turn = RunContext(tenant_id=1, ticker="ASTS", question=QUESTION, mode="chat")
        result = asyncio.run(team.run(turn))

        assert result.plan == ["library_rag"]
        assert result.reports[0].status == "ok"
        excerpts = [row for row in captured if row["tool"] == "library_document_excerpts"]
        assert len(excerpts) == 1
        assert excerpts[0]["data"]["evidence_role"] == "user_document_about_company_not_official"
        assert "original privado" in excerpts[0]["data"]["excerpt"]
        assert result.sources[0]["url"] == f"/knowledge?document={doc_id}"
        assert result.sources[0]["source"] == "original privado"
        citation = render(result, "es").model_dump(mode="json")["sources"][0]
        assert citation["id"].startswith("ev-")
        assert citation["library_document_id"] == str(doc_id)
        assert citation["row_id"] == citation["library_chunk_id"]
        assert citation["library_chunk_index"] == "0"


        lookup = tools["library_document_excerpts"].fn
        assert not lookup(RunContext(tenant_id=2, ticker="ASTS", question=QUESTION, mode="chat"))
        assert not lookup(RunContext(tenant_id=1, ticker="ASTS", question=QUESTION, mode="thesis"))
