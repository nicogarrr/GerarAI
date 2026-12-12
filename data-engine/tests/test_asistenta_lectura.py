"""Lectura de Asistenta: flag apagado, firma metodo+ruta, datos del dueno."""
import hashlib
import hmac
import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import asistenta_lectura as routes
from app.models import Company, Position, ResearchAlert, TelegramChatBinding, ThesisVersion
from tests.test_outbound_alerts import db  # noqa: F401

SECRET = "s" * 40
RESUMEN_SECRET = "r" * 40


def sign(secret, path, stamp=None):
    stamp = stamp or str(int(time.time()))
    sig = hmac.new(secret.encode(), f"{stamp}.GET.{path}.".encode(), hashlib.sha256).hexdigest()
    return {"X-Asistenta-Timestamp": stamp, "X-Asistenta-Signature": sig}


def client(db, monkeypatch, *, enabled=True, secret=SECRET, resumen_secret=RESUMEN_SECRET):
    class Context:
        def __enter__(self):
            return db

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(routes, "SessionLocal", Context)
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(
        asistenta_lectura_enabled=enabled,
        asistenta_lectura_secret=secret,
        asistenta_resumen_secret=resumen_secret,
    ))
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


def seed(db):
    db.add(TelegramChatBinding(tenant_id=1, user_id="owner", chat_id="12345"))
    company = Company(ticker="SAN", name="Banco Santander", exchange="BME",
                      company_type="bank", valuation_model="dcf")
    other = Company(ticker="ITX", name="Inditex", exchange="BME",
                    company_type="retail", valuation_model="dcf")
    db.add_all([company, other])
    db.commit()
    db.add_all([
        ThesisVersion(tenant_id=1, company_id=company.id, version=1, status="published",
                      thesis_markdown="vieja", executive_summary="Resumen viejo"),
        ThesisVersion(tenant_id=1, company_id=company.id, version=2, status="published",
                      thesis_markdown="nueva", executive_summary="Resumen nuevo"),
        ThesisVersion(tenant_id=1, company_id=other.id, version=1, status="draft",
                      thesis_markdown="borrador", executive_summary="No sale"),
        Position(tenant_id=1, company_id=company.id, quantity=100, market_value_base=500),
        Position(tenant_id=1, company_id=other.id, quantity=10, market_value_base=1500),
        ResearchAlert(tenant_id=1, alert_type="thesis_broken", title="Tesis rota",
                      message="Evidencia en contra", fingerprint="a1", severity="high",
                      status="open"),
        ResearchAlert(tenant_id=1, alert_type="price", title="Cerrada", message="x",
                      fingerprint="a2", severity="low", status="resolved"),
    ])
    db.commit()
    # Otro tenant: nunca debe salir. Fuera de contexto para saltar la guarda
    # cross-tenant de escritura (es justo lo que se quiere probar en lectura).
    db.info.pop("tenant_id", None)
    db.add(ThesisVersion(tenant_id=99, company_id=other.id, version=1, status="published",
                         thesis_markdown="ajena", executive_summary="Ajena"))
    db.commit()
    db.info["tenant_id"] = 1
    return company


def test_flag_apagado_404_como_si_no_existiera(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch, enabled=False)
    for path in ("tesis", "cartera", "alertas", "resumen"):
        res = c.get(f"/api/asistenta/{path}", headers=sign(SECRET, f"/api/asistenta/{path}"))
        assert res.status_code == 404


def test_sin_secreto_503_y_firma_mala_401(db, monkeypatch):
    seed(db)
    assert client(db, monkeypatch, secret=None).get(
        "/api/asistenta/tesis", headers=sign(SECRET, "/api/asistenta/tesis")
    ).status_code == 503
    c = client(db, monkeypatch)
    assert c.get("/api/asistenta/tesis").status_code == 401
    # Firma de otra ruta no vale (ata metodo+ruta).
    assert c.get("/api/asistenta/cartera",
                 headers=sign(SECRET, "/api/asistenta/tesis")).status_code == 401
    # Firma vieja de /link (solo timestamp) tampoco.
    stamp = str(int(time.time()))
    vieja = hmac.new(SECRET.encode(), f"{stamp}.".encode(), hashlib.sha256).hexdigest()
    assert c.get("/api/asistenta/tesis", headers={
        "X-Asistenta-Timestamp": stamp, "X-Asistenta-Signature": vieja}).status_code == 401
    # Caducada.
    assert c.get("/api/asistenta/tesis",
                 headers=sign(SECRET, "/api/asistenta/tesis", str(int(time.time()) - 1000))
                 ).status_code == 401


def test_sin_vinculo_403(db, monkeypatch):
    c = client(db, monkeypatch)
    assert c.get("/api/asistenta/tesis",
                 headers=sign(SECRET, "/api/asistenta/tesis")).status_code == 403


def test_tesis_cartera_alertas_del_dueno(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    tesis = c.get("/api/asistenta/tesis", headers=sign(SECRET, "/api/asistenta/tesis")).json()
    assert tesis["version"] == 1
    assert [t["ticker"] for t in tesis["tesis"]] == ["SAN"]
    assert tesis["tesis"][0]["resumen"] == "Resumen nuevo"

    cartera = c.get("/api/asistenta/cartera",
                    headers=sign(SECRET, "/api/asistenta/cartera")).json()
    assert cartera["valor_total_eur"] == 2000
    por_ticker = {p["ticker"]: p for p in cartera["posiciones"]}
    assert por_ticker["SAN"]["peso_pct"] == 25
    assert por_ticker["SAN"]["tesis_id"] == tesis["tesis"][0]["id"]
    assert "tesis_id" not in por_ticker["ITX"]

    alertas = c.get("/api/asistenta/alertas",
                    headers=sign(SECRET, "/api/asistenta/alertas")).json()
    assert [(a["titulo"], a["severidad"]) for a in alertas["alertas"]] == [
        ("Tesis rota", "critical")]


def test_resumen_con_su_secreto_propio(db, monkeypatch):
    seed(db)
    c = client(db, monkeypatch)
    # El secreto de lectura no abre el resumen, ni al reves.
    assert c.get("/api/asistenta/resumen",
                 headers=sign(SECRET, "/api/asistenta/resumen")).status_code == 401
    assert c.get("/api/asistenta/tesis",
                 headers=sign(RESUMEN_SECRET, "/api/asistenta/tesis")).status_code == 401
    resumen = c.get("/api/asistenta/resumen",
                    headers=sign(RESUMEN_SECRET, "/api/asistenta/resumen")).json()
    kinds = {(i["kind"], i["title"]) for i in resumen["items"]}
    assert ("alerta", "Tesis rota") in kinds
    assert any(k == "novedad" and "Santander" in t for k, t in kinds)


def test_cartera_sin_valor_eur_no_inventa_total(db, monkeypatch):
    company = seed(db)
    pos = db.query(Position).filter_by(company_id=company.id).one()
    pos.market_value_base = None
    db.commit()
    cartera = client(db, monkeypatch).get(
        "/api/asistenta/cartera", headers=sign(SECRET, "/api/asistenta/cartera")).json()
    assert "valor_total_eur" not in cartera
    san = next(p for p in cartera["posiciones"] if p["ticker"] == "SAN")
    assert "valor_eur" not in san and "peso_pct" not in san
