"""Published thesis exposes only the provenance pinned to its version."""

from datetime import date

from jsonschema import Draft202012Validator
from sqlalchemy import select

from app.models import FinancialFact, ThesisOfficialFactSnapshot, ThesisVersion
from tests.test_mcp_readonly import _user_key, call, client, db, seed, seed_cuenta  # noqa: F401


def test_published_thesis_uses_pinned_evidence_never_live_or_other_tenant(db, monkeypatch):
    company = seed(db)
    seed_cuenta(db, company)
    thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.version == 2))
    other = db.scalar(select(ThesisVersion).where(ThesisVersion.version == 9).execution_options(include_all_tenants=True))
    assert thesis is not None and other is not None
    conn = client(db, monkeypatch)
    token = _user_key(db, ["thesis:read"])
    tools = call(conn, "tools/list", token=token).json()["result"]["tools"]
    schema = next(x["outputSchema"] for x in tools if x["name"] == "consultar_tesis")
    Draft202012Validator.check_schema(schema)

    def invoke():
        response = call(conn, "tools/call", {
            "name": "consultar_tesis", "arguments": {"ticker": "SAN"},
        }, token=token)
        assert response.status_code == 200
        payload = response.json()["result"]["structuredContent"]
        Draft202012Validator(schema).validate(payload)
        assert payload["version"] == 2
        return payload["official_evidence"]

    db.add(FinancialFact(tenant_id=1, company_id=company.id, metric="revenue", period="FY2026",
                         unit="EUR", value=120, source_type="CNMV", is_reported=True))
    db.commit()
    assert invoke() == {"baseline": "not_recorded", "sources": []}
    db.info.pop("tenant_id", None)
    db.add_all([
        ThesisOfficialFactSnapshot(
            tenant_id=1, company_id=company.id, thesis_version_id=thesis.id, metric="revenue",
            period="FY2025", unit="EUR", value=100, source_type="SEC", filed=date(2026, 2, 1),
        ),
        ThesisOfficialFactSnapshot(
            tenant_id=1, company_id=company.id, thesis_version_id=thesis.id, metric="net_income",
            period="FY2025", unit="EUR", value=10, source_type="SEC",
        ),
        ThesisOfficialFactSnapshot(
            tenant_id=99, company_id=company.id, thesis_version_id=other.id, metric="revenue",
            period="FY2026", unit="EUR", value=120, source_type="ESEF", filed=date(2026, 4, 1),
        ),
    ])
    db.commit()
    assert invoke() == {
        "baseline": "recorded",
        "sources": [{"source_type": "SEC", "fact_count": 2, "latest_filed": "2026-02-01"}],
    }
