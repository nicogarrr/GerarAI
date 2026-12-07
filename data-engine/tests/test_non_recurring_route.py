from uuid import uuid4

from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant
from tests.auth_helpers import auth_settings, signed_request

SECRET = "non-recurring-route-test-secret-32-chars!"


def test_route_200_and_404(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext, ticker = f"nr-{uuid4().hex[:8]}", f"ZN{uuid4().hex[:5]}".upper()
    db = SessionLocal()
    db.add(Tenant(external_id=ext, name="nr"))
    db.add(
        Company(
            ticker=ticker,
            name="NR",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    client = TestClient(main.app)
    ok = signed_request(client, SECRET, ext, "u", "GET", f"/api/companies/{ticker}/non-recurring")
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "SIN_DATOS" and ok.json()["items"] == []
    miss = signed_request(client, SECRET, ext, "u", "GET", "/api/companies/NOEXISTE9/non-recurring")
    assert miss.status_code == 404


def test_facts_of_another_tenant_are_not_returned(monkeypatch):
    from datetime import UTC, date, datetime
    from decimal import Decimal

    from app.models import Document, FinancialFact

    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext_a, ext_b = f"nr-{uuid4().hex[:8]}", f"nr-{uuid4().hex[:8]}"
    ticker = f"ZT{uuid4().hex[:5]}".upper()
    db = SessionLocal()
    ta, tb = Tenant(external_id=ext_a, name="a"), Tenant(external_id=ext_b, name="b")
    company = Company(
        ticker=ticker,
        name="NR",
        exchange="NYSE",
        currency="USD",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add_all([ta, tb, company])
    db.flush()
    doc = Document(
        company_id=company.id,
        tenant_id=ta.id,
        title="10-K",
        source_type="SEC",
        source_url="https://www.sec.gov/x",
        published_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    db.add(doc)
    db.flush()
    db.add(
        FinancialFact(
            company_id=company.id,
            tenant_id=ta.id,
            source_id=doc.id,
            source_type="SEC",
            metric="restructuring_charges",
            value=Decimal("5"),
            unit="USD",
            period="2025-12-31:FY",
            fiscal_quarter="FY",
            is_reported=True,
            filed=date(2026, 2, 1),
        )
    )
    db.commit()
    db.close()
    client = TestClient(main.app)
    path = f"/api/companies/{ticker}/non-recurring"
    mine = signed_request(client, SECRET, ext_a, "u", "GET", path).json()
    other = signed_request(client, SECRET, ext_b, "u", "GET", path).json()
    assert [i["amount"] for i in mine["items"]] == [5.0]
    assert other["items"] == [] and other["status"] == "SIN_DATOS"
