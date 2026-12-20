"""Rich, tenant-scoped MCP output fixtures exercising all extended contracts."""

import json
from datetime import UTC, date, datetime

from jsonschema import Draft202012Validator
from sqlalchemy import select

from app.models import (
    AlertRule,
    Catalyst,
    Company,
    DividendRecord,
    EarningsDate,
    FinancialFact,
    InsiderFiling,
    InsiderTransaction,
    KnowledgeChunk,
    KnowledgeDocument,
    ManagementPromise,
    PeerRelationship,
    ProPickCandidate,
    ProPickRun,
    ResearchAlert,
    ThesisVersion,
    ThesisWatchItem,
)
from app.models.community_thesis import CommunityThesisCorrection, CommunityThesisPublication
from tests.test_mcp_readonly import _user_key, call, client, db, seed, seed_cuenta  # noqa: F401


def test_extended_contracts_validate_populated_and_empty_http_payloads(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.company_id == company.id))
    assert thesis is not None
    t = date.today()
    other = Company(ticker="PEER", name="Peer", exchange="NYSE", company_type="stock", valuation_model="dcf")
    filing = InsiderFiling(tenant_id=1, accession_number="mock-filing", form="4", issuer_cik="123", parser_version="mock")
    knowledge = KnowledgeDocument(tenant_id=1, title="Example community thesis", document_type="own_thesis")
    run = ProPickRun(tenant_id=1, as_of=datetime.now(UTC), funnel_version="test", passed_count=1)
    db.add_all([other, filing, knowledge, run])
    db.flush()
    pub = CommunityThesisPublication(
        tenant_id=1, user_id="owner", document_id=knowledge.id,
        title="Example community thesis", visibility="public", ticker="SAN",
    )
    db.add(pub)
    db.flush()
    db.add_all([
        EarningsDate(ticker="SAN", event_date=t, source="fixture", source_label="Fixture"),
        ResearchAlert(tenant_id=1, company_id=company.id, alert_type="test", title="Example alert", message="Synthetic", fingerprint="alert"),
        AlertRule(tenant_id=1, company_id=company.id, name="Example rule", rule_type="price"),
        FinancialFact(tenant_id=1, company_id=company.id, metric="earnings", value=2, unit="EUR", period="FY2025"),
        DividendRecord(tenant_id=1, company_id=company.id, ex_date=t, amount=1, currency="EUR", source="fixture"),
        Catalyst(tenant_id=1, company_id=company.id, title="Catalyst", catalyst_type="earnings"),
        ManagementPromise(tenant_id=1, company_id=company.id, promise="Promise", promise_date=t, expected_period="FY2027"),
        ThesisWatchItem(tenant_id=1, company_id=company.id, thesis_version_id=thesis.id, watch_key="k", label="Milestone"),
        PeerRelationship(tenant_id=1, company_id=company.id, peer_company_id=other.id, score=1),
        InsiderTransaction(tenant_id=1, filing_id=filing.id, fingerprint="tx", accession_number="mock-filing",
                           form="4", issuer_ticker="SAN", code="S", shares=1),
        ProPickCandidate(tenant_id=1, company_id=company.id, run_id=run.id, passed=True, rank=1),
        KnowledgeChunk(tenant_id=1, knowledge_document_id=knowledge.id, chunk_index=0, content="Sample content"),
        CommunityThesisCorrection(
            tenant_id=1, publication_id=pub.id, fingerprint="correction", kind="per_mismatch",
            citation={"source": "fixture", "evidence_scope": "community_public_v1"},
        ),
    ])
    db.commit()

    conn = client(db, monkeypatch)
    token = _user_key(db, ["research:read", "watchlist:read", "thesis:read", "community:read"])
    tools = call(conn, "tools/list", token=token).json()["result"]["tools"]
    schemas = {entry["name"]: entry["outputSchema"] for entry in tools}

    def invoke(tool_name, **arguments):
        reply = call(conn, "tools/call", {"name": tool_name, "arguments": arguments}, token=token).json()
        assert "result" in reply, (tool_name, reply)
        result = reply["result"]
        data = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == data
        schema = schemas[tool_name]
        assert schema.get("properties"), tool_name
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(data)
        return data

    cases = (
        ("consultar_sectores", "sectors", {}),
        ("consultar_bolsas", "exchanges", {}),
        ("consultar_resultados_proximos", "earnings", {"ticker": "SAN"}),
        ("consultar_moat", "moat", {"ticker": "SAN"}),
        ("consultar_alertas", "alerts", {}),
        ("consultar_reglas_alerta", "rules", {}),
        ("consultar_metricas_empresa", "metrics", {"ticker": "SAN"}),
        ("consultar_metrica", "values", {"ticker": "SAN", "metric": "roic"}),
        ("consultar_financieros", "facts", {"ticker": "SAN"}),
        ("consultar_dividendos", "dividends", {"ticker": "SAN"}),
        ("consultar_catalizadores", "catalysts", {"ticker": "SAN"}),
        ("consultar_promesas_directivos", "promises", {"ticker": "SAN"}),
        ("consultar_seguimiento_tesis", "watch_items", {"ticker": "SAN"}),
        ("consultar_pares", "peers", {"ticker": "SAN"}),
        ("consultar_insiders", "insider_transactions", {"ticker": "SAN"}),
        ("consultar_propicks", "picks", {}),
        ("consultar_comunidad", "items", {}),
    )
    for name, field, args in cases:
        assert invoke(name, **args)[field], name

    assert invoke("consultar_financieros", ticker="PEER")["facts"] == []
    assert invoke("consultar_propicks", offset=1)["picks"] == []
    assert invoke("consultar_comunidad", offset=1)["items"] == []
    assert invoke("consultar_tesis_comunidad", publication_id=pub.id)["content"] is None
    detail = invoke("consultar_tesis_comunidad", publication_id=pub.id, include_content=True)
    assert detail["content"] == "Sample content"
    assert detail["corrections"][0]["citation"]["source"] == "fixture"
    assert "chunks" not in detail


def test_every_authorized_mcp_tool_has_a_specific_output_contract(db, monkeypatch):
    from app.services.mcp_account_output import ACCOUNT_OUTPUT_SCHEMAS
    from app.services.mcp_output_schemas import OUTPUT_SCHEMAS
    from app.services.mcp_readonly import TOOL_SCOPES

    seed(db)
    token = _user_key(db, sorted(set(TOOL_SCOPES.values()) | {"research:read"}))
    conn = client(db, monkeypatch)
    tools = call(conn, "tools/list", token=token).json()["result"]["tools"]
    assert OUTPUT_SCHEMAS.keys().isdisjoint(ACCOUNT_OUTPUT_SCHEMAS)
    assert {tool["name"] for tool in tools} == OUTPUT_SCHEMAS.keys() | ACCOUNT_OUTPUT_SCHEMAS.keys()
    for tool in tools:
        schema = tool["outputSchema"]
        assert schema.get("properties") or schema.get("oneOf"), tool["name"]
        Draft202012Validator.check_schema(schema)
