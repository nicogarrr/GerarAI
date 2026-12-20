"""Argumentos bull/bear con prueba, estado fechado y proxima revision."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, Tenant
from app.services import thesis_argument_service as svc
from app.services.thesis_argument_service import ArgumentValidationError
from tests.auth_helpers import auth_settings, signed_request

SECRET = "thesis-arguments-test-secret-32-chars!!"
TODAY = date(2026, 12, 7)
URL = "https://www.sec.gov/Archives/edgar/data/1/10k.htm"


def _ok(**kw):
    base = {
        "side": "bull",
        "argument": "Margen estable",
        "test_metric": "Margen operativo >= 20%",
        "status": "holding",
        "source_url": URL,
        "source_date": TODAY - timedelta(days=10),
        "next_check_date": TODAY + timedelta(days=90),
    }
    base.update(kw)
    return base


def test_tracked_status_kept_with_full_evidence():
    out = svc.normalize(_ok(), TODAY)
    assert out["status"] == "holding"
    assert out["source_url"] == URL


@pytest.mark.parametrize(
    "missing",
    [
        {"test_metric": None},
        {"test_metric": "  "},
        {"source_url": None},
        {"source_url": "http://insecure.example/x"},
        {"source_url": "no-url"},
        {"source_date": None},
    ],
)
def test_tracked_status_degrades_without_evidence(missing):
    assert svc.normalize(_ok(**missing), TODAY)["status"] == "no_evaluable"


def test_default_status_is_not_evaluable():
    payload = _ok()
    del payload["status"]
    assert svc.normalize(payload, TODAY)["status"] == "no_evaluable"


@pytest.mark.parametrize(
    "bad",
    [
        {"side": "x"},
        {"argument": "  "},
        {"argument": None},
        {"status": "great"},
        {"source_date": TODAY + timedelta(days=1)},
        {"next_check_date": TODAY - timedelta(days=60)},
    ],
)
def test_validation_errors(bad):
    with pytest.raises(ArgumentValidationError):
        svc.normalize(_ok(**bad), TODAY)


def test_source_date_today_allowed_and_next_check_equal_allowed():
    out = svc.normalize(_ok(source_date=TODAY, next_check_date=TODAY), TODAY)
    assert out["status"] == "holding"


def test_review_state_all_arms():
    class R:
        next_check_date = None

    assert svc.review_state(R, TODAY) == "sin_fecha"
    R.next_check_date = TODAY - timedelta(days=1)
    assert svc.review_state(R, TODAY) == "vencida"
    R.next_check_date = TODAY
    assert svc.review_state(R, TODAY) == "al_dia"


def _client(monkeypatch):
    monkeypatch.setattr(auth_module, "get_settings", lambda: auth_settings(strict=True, secret=SECRET))
    init_db()
    ext = f"args-{uuid4().hex[:8]}"
    db = SessionLocal()
    db.add(Tenant(external_id=ext, name="args"))
    ticker = f"ZA{uuid4().hex[:5]}".upper()
    db.add(
        Company(
            ticker=ticker,
            name="Args Co",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    return TestClient(main.app), ext, ticker


def _req(client, ext, method, path, body=None):
    return signed_request(client, SECRET, ext, "u", method, path, json_body=body)


def _body(**kw):
    out = {
        "side": "bear",
        "argument": "Deuda alta",
        "test_metric": "Deuda/EBITDA < 3",
        "status": "weakening",
        "source_url": URL,
        "source_date": "2026-11-01",
        "what_to_watch": "Refinanciacion 2027",
        "next_check_date": "2026-11-02",
    }
    out.update(kw)
    return out


def test_route_crud_roundtrip(monkeypatch):
    client, ext, t = _client(monkeypatch)
    base = f"/api/companies/{t}/thesis-arguments"
    assert _req(client, ext, "GET", base).json()["arguments"] == []
    created = _req(client, ext, "POST", base, _body())
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["status"] == "weakening" and item["review"] == "vencida"
    listed = _req(client, ext, "GET", base).json()["arguments"]
    assert [a["id"] for a in listed] == [item["id"]]
    upd = _req(client, ext, "PUT", f"{base}/{item['id']}", _body(status="faded", source_url=None))
    assert upd.status_code == 200 and upd.json()["status"] == "no_evaluable"
    assert _req(client, ext, "DELETE", f"{base}/{item['id']}").status_code == 204
    assert _req(client, ext, "GET", base).json()["arguments"] == []


def test_route_errors(monkeypatch):
    client, ext, t = _client(monkeypatch)
    base = f"/api/companies/{t}/thesis-arguments"
    assert _req(client, ext, "GET", "/api/companies/NOEXISTE9/thesis-arguments").status_code == 404
    assert _req(client, ext, "POST", base, _body(source_date="2999-01-01")).status_code == 422
    made = _req(client, ext, "POST", base, _body()).json()
    assert (
        _req(client, ext, "PUT", f"{base}/{made['id']}", _body(source_date="2999-01-01")).status_code == 422
    )
    assert _req(client, ext, "PUT", f"{base}/999999", _body()).status_code == 404
    assert _req(client, ext, "DELETE", f"{base}/999999").status_code == 404
    assert _req(client, ext, "POST", base, {"side": "bull"}).status_code == 422


def test_limit_per_company(monkeypatch):
    client, ext, t = _client(monkeypatch)
    base = f"/api/companies/{t}/thesis-arguments"
    for i in range(svc.MAX_ARGUMENTS_PER_COMPANY):
        assert (
            _req(client, ext, "POST", base, _body(argument=f"a{i}", status="no_evaluable")).status_code == 201
        )
    assert _req(client, ext, "POST", base, _body()).status_code == 422


def test_tenant_isolation(monkeypatch):
    client, ext, t = _client(monkeypatch)
    base = f"/api/companies/{t}/thesis-arguments"
    _req(client, ext, "POST", base, _body())
    db = SessionLocal()
    other = f"args-{uuid4().hex[:8]}"
    db.add(Tenant(external_id=other, name="o"))
    db.commit()
    db.close()
    assert _req(client, other, "GET", base).json()["arguments"] == []


def _second_company(ext_unused=None) -> str:
    db = SessionLocal()
    ticker = f"ZB{uuid4().hex[:5]}".upper()
    db.add(
        Company(
            ticker=ticker,
            name="Otra",
            exchange="NYSE",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    db.close()
    return ticker


def test_other_company_same_tenant_is_not_listed_updated_or_deleted(monkeypatch):
    client, ext, t = _client(monkeypatch)
    other = _second_company()
    base_a = f"/api/companies/{t}/thesis-arguments"
    base_b = f"/api/companies/{other}/thesis-arguments"
    mine = _req(client, ext, "POST", base_a, _body(argument="de A")).json()
    theirs = _req(client, ext, "POST", base_b, _body(argument="de B")).json()
    assert [a["argument"] for a in _req(client, ext, "GET", base_a).json()["arguments"]] == ["de A"]
    assert [a["argument"] for a in _req(client, ext, "GET", base_b).json()["arguments"]] == ["de B"]
    assert _req(client, ext, "PUT", f"{base_a}/{theirs['id']}", _body(argument="hack")).status_code == 404
    assert _req(client, ext, "DELETE", f"{base_a}/{theirs['id']}").status_code == 404
    assert _req(client, ext, "PUT", f"{base_b}/{mine['id']}", _body(argument="hack")).status_code == 404
    assert [a["argument"] for a in _req(client, ext, "GET", base_b).json()["arguments"]] == ["de B"]


def test_limit_counts_only_the_same_company(monkeypatch):
    client, ext, t = _client(monkeypatch)
    other = _second_company()
    for i in range(svc.MAX_ARGUMENTS_PER_COMPANY):
        _req(client, ext, "POST", f"/api/companies/{other}/thesis-arguments", _body(argument=f"b{i}"))
    assert _req(client, ext, "POST", f"/api/companies/{t}/thesis-arguments", _body()).status_code == 201


def test_cross_tenant_put_and_delete_get_404(monkeypatch):
    client, ext, t = _client(monkeypatch)
    base = f"/api/companies/{t}/thesis-arguments"
    made = _req(client, ext, "POST", base, _body()).json()
    db = SessionLocal()
    other = f"args-{uuid4().hex[:8]}"
    db.add(Tenant(external_id=other, name="o"))
    db.commit()
    db.close()
    assert _req(client, other, "PUT", f"{base}/{made['id']}", _body(argument="hack")).status_code == 404
    assert _req(client, other, "DELETE", f"{base}/{made['id']}").status_code == 404
    assert _req(client, ext, "GET", base).json()["arguments"][0]["argument"] == "Deuda alta"


def test_seed_arguments_from_thesis_bull_and_bear_not_evaluable():
    seeds = svc.build_seed_arguments(
        "La empresa gana cuota con caja positiva.",
        ["El precio supera de forma sostenida el valor base (10.00)."],
    )
    assert [s["side"] for s in seeds] == ["bull", "bear"]
    assert all(s["status"] == "no_evaluable" for s in seeds)
    assert seeds[1]["what_to_watch"]


def test_seed_arguments_skips_placeholder_invalidation():
    seeds = svc.build_seed_arguments(
        None,
        ["Tesis en formación: sin criterios automáticos hasta completar la valoración."],
    )
    assert seeds == []
