"""Los endpoints crudos de la API de Finnhub no se enlazan al usuario.

Bug 4-dic-2026 (captura de Nico): la tarjeta «Desde tu última visita»
enlazaba el documento «Finnhub profile backfill» a
``https://finnhub.io/api/v1/stock/profile2?symbol=...``, que sin clave
devuelve ``{"error":"Please use an API key."}``. Las filas antiguas se
neutralizan al leer (sin migración), y las nuevas ya nacen sin source_url.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.source_urls import linkable_source_url
from app.models.entities import Base, Company, Document
from app.services.company_changes_service import changes_since

API_URL = "https://finnhub.io/api/v1/stock/profile2?symbol=XYZ"
HUMAN_URL = "https://sec.example/filing-real"

T0 = datetime(2026, 10, 1, tzinfo=UTC)


def test_linkable_neutraliza_api_finnhub():
    assert linkable_source_url(API_URL) is None
    assert linkable_source_url("https://finnhub.io/api/v1/quote?symbol=XYZ") is None
    # La página humana de finnhub.io (no /api/) sí enlaza.
    assert linkable_source_url("https://finnhub.io/") == "https://finnhub.io/"
    assert linkable_source_url(HUMAN_URL) == HUMAN_URL
    assert linkable_source_url(None) is None


def test_changes_since_no_enlaza_documento_con_url_de_api():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(ticker="AAA", name="AAA", exchange="TEST", currency="USD",
                      sector="x", industry="x", company_type="standard",
                      valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    new = T0 + timedelta(days=1)
    db.add(Document(company_id=company.id, title="Finnhub profile backfill 2026-12-04",
                    source_type="finnhub_profile", source_url=API_URL, created_at=new))
    db.add(Document(company_id=company.id, title="10-K anual",
                    source_type="sec_filing", source_url=HUMAN_URL, created_at=new))
    db.flush()
    items = changes_since(db, company.id, T0, now=T0 + timedelta(days=2))["documentos"]["items"]
    by_title = {d["titulo"]: d["url"] for d in items}
    assert by_title["Finnhub profile backfill 2026-12-04"] is None
    assert by_title["10-K anual"] == HUMAN_URL
