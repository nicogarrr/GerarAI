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
