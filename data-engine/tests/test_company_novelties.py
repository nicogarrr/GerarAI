"""Top novedades: ventana, evidencia determinista, tope 10 y N/D."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, NewsEvent
from app.services.company_novelties_service import (
    EVIDENCE_CONFIRMED,
    EVIDENCE_REPORTED,
    EVIDENCE_SINGLE,
    TOP_N,
    classify_evidence,
    is_primary,
    novelties,
)

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    cs = []
    for t in ("AST", "OTH"):
        c = Company(ticker=t, name=f"{t} Corp", exchange="TEST", currency="USD", sector="x", industry="x",
                    company_type="standard", valuation_model="standard_dcf")
        db.add(c)
        cs.append(c)
    db.flush()
    return db, cs[0], cs[1]


def _ev(db, c, title, url, source="rss", days_ago=1, sec_id=None, hours=0, tenant=None):
    db.add(NewsEvent(tenant_id=tenant, company_id=c.id, title=title, url=url, source=source,
                     date=NOW - timedelta(days=days_ago, hours=hours), sec_filing_identity=sec_id))
    db.flush()


@pytest.mark.parametrize("url,ident,expected", [
    ("https://www.sec.gov/Archives/x", None, True),
    ("ftp://www.sec.gov/Archives/x", None, False),
    ("https://user@sec.gov/Archives/x", None, False),
    ("https://efts.sec.gov/x", None, True),
    ("https://docs.fcc.gov/x", None, True),
    ("https://www.itu.int/x", None, True),
    ("https://investor.ast.com/news", None, False),
    ("https://ir.randomblog.com/x", None, False),
    ("https://investor.fakenews.net/a", None, False),
    ("https://investors.example.org/a", None, False),
    ("https://notsec.gov.evil.com/x", None, False),
    ("https://evilsec.gov/x", None, False),
    ("https://www.businesswire.com/x", None, False),
    (None, None, False),
    ("https://ir.example.com/x", None, False),
    (None, "0001-23-45", True),
])
def test_is_primary(url, ident, expected):
    assert is_primary(url, ident) is expected


def _m(source, url, primary=False):
    return {"source": source, "url": url, "primary": primary}


def test_classify_evidence_levels():
    assert classify_evidence([_m("a", "https://a.com/1", True)]) == EVIDENCE_CONFIRMED
    assert classify_evidence([_m("a", "https://a.com/1"), _m("b", "https://b.com/1")]) == EVIDENCE_REPORTED
    assert classify_evidence([_m("a", "https://a.com/1"), _m("a", "https://www.a.com/2")]) == EVIDENCE_SINGLE
    assert classify_evidence([_m("a", "https://news.a.com/1"), _m("a", "https://a.com/2")]) == EVIDENCE_SINGLE
    assert classify_evidence([_m("Yahoo", None), _m("Moomoo", None)]) == EVIDENCE_REPORTED
    assert classify_evidence([_m("Yahoo", None), _m("yahoo", None)]) == EVIDENCE_SINGLE
    assert classify_evidence([_m("", None)]) == EVIDENCE_SINGLE
    assert classify_evidence([_m("a", "https://a.com/1"), _m("b", "https://b.com/1", True)]) == EVIDENCE_CONFIRMED


def test_window_company_and_nd():
    db, a, b = _db()
    _ev(db, a, "AST SpaceMobile launches BlueBird satellites", "https://x.com/1", days_ago=3)
    _ev(db, a, "Old satellite story from long ago", "https://x.com/2", days_ago=15)
    _ev(db, b, "Other company news today", "https://x.com/3", days_ago=1)
    out = novelties(db, a, days=14, now=NOW)
    assert [i["titulo"] for i in out["items"]] == ["AST SpaceMobile launches BlueBird satellites"]
    assert "motivo_nd" not in out
    wide = novelties(db, a, days=30, now=NOW)
    assert len(wide["items"]) == 2
    empty = novelties(db, b, days=1, now=NOW - timedelta(days=10))
    assert empty["items"] == [] and empty["motivo_nd"] == "sin_noticias_guardadas_en_la_ventana"
    assert out["desde"] == (NOW - timedelta(days=14)).isoformat()


def test_future_events_excluded():
    db, a, _ = _db()
    _ev(db, a, "Future dated oddity headline", "https://x.com/f", days_ago=-2)
    assert novelties(db, a, now=NOW)["items"] == []


def test_same_story_two_publishers_is_reported_and_orders_by_evidence():
    db, a, _ = _db()
    _ev(db, a, "AST SpaceMobile secures regulatory approval Blackwater satellites", "https://reuters.com/a", days_ago=2)
    _ev(db, a, "AST SpaceMobile secures regulatory approval for Blackwater satellites", "https://cnbc.com/b", days_ago=2, hours=1)
    _ev(db, a, "Quarterly filing submitted today", "https://www.sec.gov/Archives/z", source="SEC", days_ago=5)
    _ev(db, a, "Lonely rumour about acquisition target Zebulon", "https://blog.io/r", days_ago=1)
    out = novelties(db, a, now=NOW)
    assert [i["evidencia"] for i in out["items"]] == [EVIDENCE_CONFIRMED, EVIDENCE_REPORTED, EVIDENCE_SINGLE]
    rep = out["items"][1]
    assert rep["n_publicadores"] == 2 and rep["n_eventos"] == 2
    assert out["items"][0]["url"] == "https://www.sec.gov/Archives/z"


_WORDS = ['launches','merger','spectrum','lawsuit','dividend','outage','contract','layoffs','audit','recall','license','tariff','upgrade','probe']


def test_top_n_cap_and_total():
    db, a, _ = _db()
    for i in range(TOP_N + 4):
        _ev(db, a, f"{_WORDS[i]} {_WORDS[(i + 7) % 14]}er alpha{i:02d}xx", f"https://s{i}.com/x", days_ago=1, hours=i)
    out = novelties(db, a, now=NOW)
    assert len(out["items"]) == TOP_N and out["total_historias"] == TOP_N + 4
    assert out["items"][0]["fecha"] > out["items"][-1]["fecha"]


def test_route_validates_days_and_404(monkeypatch):
    from app.api.routes import companies as mod
    from app.core.database import get_db

    app = FastAPI()
    app.include_router(mod.router, prefix="/api/companies")
    app.dependency_overrides[get_db] = lambda: None
    monkeypatch.setattr(mod, "resolve_company", lambda db, t: None)
    c = TestClient(app)
    for bad in ("0", "31", "-1", "x"):
        assert c.get(f"/api/companies/AST/novedades?days={bad}").status_code == 422
    for ok in ("1", "14", "30"):
        assert c.get(f"/api/companies/AST/novedades?days={ok}").status_code == 404


def test_empty_publisher_does_not_count_as_second():
    assert classify_evidence([_m("", None), _m("a", "https://a.com/1")]) == EVIDENCE_SINGLE


def test_more_publishers_first_within_same_evidence_even_if_older():
    db, a, _ = _db()
    _ev(db, a, "Spectrum auction winner declared Zanzibar region", "https://one.com/a", days_ago=1)
    _ev(db, a, "Antenna patent granted Tasmania office", "https://two.com/a", days_ago=6)
    _ev(db, a, "Antenna patent granted Tasmania office today", "https://three.com/a", days_ago=6, hours=1)
    out = novelties(db, a, now=NOW)
    assert [i["evidencia"] for i in out["items"]] == [EVIDENCE_REPORTED, EVIDENCE_SINGLE]
    assert out["items"][0]["n_publicadores"] == 2


def test_primary_item_keeps_matching_source_link_and_date():
    db, a, _ = _db()
    _ev(db, a, "Merger agreement Kestrel Holdings announced publicly", "https://news.com/a", days_ago=1)
    _ev(db, a, "Merger agreement Kestrel Holdings announced publicly", "https://www.sec.gov/Archives/k", source="SEC", days_ago=1, hours=2)
    item = novelties(db, a, now=NOW)["items"][0]
    assert item["evidencia"] == EVIDENCE_CONFIRMED and item["url"] == "https://www.sec.gov/Archives/k"
    assert item["fuente"] == "SEC" and item["fuente_regulatoria"] is True
    assert item["fecha"] == (NOW - timedelta(days=1, hours=2)).isoformat()


def test_sec_identity_does_not_make_an_unrelated_link_regulatory():
    db, a, _ = _db()
    _ev(db, a, "Regulatory filing Kestrel Holdings", "https://news.example/k", source="SEC", sec_id="legacy:0001-23-45")
    item = novelties(db, a, now=NOW)["items"][0]
    assert item["fuente_regulatoria"] is True and item["url"] is None


def test_scan_limit_marks_partial(monkeypatch):
    from app.services import company_novelties_service as mod

    db, a, _ = _db()
    for i, w in enumerate(["launches", "merger", "spectrum", "lawsuit", "dividend"]):
        _ev(db, a, f"{w} unique{i:02d}zz", f"https://s{i}.com/x", days_ago=1, hours=i)
    monkeypatch.setattr(mod, "SCAN_LIMIT", 3)
    out = mod.novelties(db, a, now=NOW)
    assert out["parcial"] is True and out["total_historias"] == 3
    monkeypatch.setattr(mod, "SCAN_LIMIT", 5)
    assert mod.novelties(db, a, now=NOW)["parcial"] is False


def test_publisher_count_breaks_ties_before_recency():
    db, a, _ = _db()
    _ev(db, a, "Spectrum auction winner declared Zanzibar region", "https://one.com/a", days_ago=1)
    _ev(db, a, "Spectrum auction winner declared Zanzibar region today", "https://two.com/a", days_ago=1, hours=1)
    for n, h in (("three", 0), ("four", 1), ("five", 2)):
        _ev(db, a, "Antenna patent granted Tasmania office" + (" today" if h else ""), f"https://{n}.com/a", days_ago=6, hours=h)
    items = novelties(db, a, now=NOW)["items"]
    assert [i["n_publicadores"] for i in items] == [3, 2]


def test_google_news_rows_use_source_name_as_publisher():
    g = "https://news.google.com/rss/articles/"
    assert classify_evidence([_m("Reuters", g + "1"), _m("CNBC", g + "2")]) == EVIDENCE_REPORTED
    assert classify_evidence([_m("Reuters", g + "1"), _m("reuters", g + "2")]) == EVIDENCE_SINGLE
    assert classify_evidence([_m("Reuters", g + "1"), _m("Yahoo", "https://finance.yahoo.com/x")]) == EVIDENCE_REPORTED
    assert classify_evidence([_m("", g + "1"), _m("CNBC", g + "2")]) == EVIDENCE_SINGLE
    assert is_primary(g + "1") is False


def test_asts_like_mix_google_news_dominant():
    """Mezcla tipo ASTS (host: google 116, yahoo 13, tikr 9...): sin colapsar google en un dominio."""
    db, a, _ = _db()
    g = "https://news.google.com/rss/articles/"
    for i, (src, h) in enumerate([("Reuters", 0), ("CNBC", 1), ("Barrons", 2)]):
        _ev(db, a, "Satellite launch BlueBird success announced" + (" today" * i), f"{g}{i}", source=src, days_ago=2, hours=h)
    _ev(db, a, "Analyst raises price estimate Zanzibar", f"{g}9", source="MarketBeat", days_ago=1)
    _ev(db, a, "Retail chatter about shares Quokka", "https://stocktwits.com/x", source="stocktwits", days_ago=1, hours=3)
    out = novelties(db, a, now=NOW)
    assert [(i["evidencia"], i["n_publicadores"]) for i in out["items"]] == [
        (EVIDENCE_REPORTED, 3), (EVIDENCE_SINGLE, 1), (EVIDENCE_SINGLE, 1),
    ]
    assert sum(1 for i in out["items"] if i["evidencia"] == EVIDENCE_CONFIRMED) == 0


def test_aggregator_host_variants():
    for host in ("https://google.com/a", "https://feeds.google.com/a", "https://news.google.com/a"):
        assert classify_evidence([_m("A", host + "1"), _m("B", host + "2")]) == EVIDENCE_REPORTED
        assert classify_evidence([_m("A", host + "1"), _m("a", host + "2")]) == EVIDENCE_SINGLE
    # un dominio que solo acaba igual no es agregador: mismo dominio raiz = 1 publicador
    assert classify_evidence([_m("A", "https://notgoogle.com/1"), _m("B", "https://notgoogle.com/2")]) == EVIDENCE_SINGLE


def test_backend_only_returns_https_links():
    db, a, _ = _db()
    _ev(db, a, "Plain http story about Quokka merger", "http://insecure.com/a", days_ago=1)
    _ev(db, a, "Scheme story about Zanzibar spectrum", "javascript:alert(1)", days_ago=2)
    _ev(db, a, "Secure story about Tasmania antenna", "https://secure.com/a", days_ago=3)
    urls = {i["titulo"].split()[0]: i["url"] for i in novelties(db, a, now=NOW)["items"]}
    assert urls == {"Plain": None, "Scheme": None, "Secure": "https://secure.com/a"}


def test_http_links_still_count_for_publisher_domain_and_uppercase_scheme_ok():
    db, a, _ = _db()
    _ev(db, a, "Zanzibar spectrum auction result declared", "http://same.com/a", source="A", days_ago=1)
    _ev(db, a, "Zanzibar spectrum auction result declared again", "http://same.com/b", source="B", days_ago=1, hours=1)
    _ev(db, a, "Quokka antenna patent granted Tasmania", "HTTPS://secure.com/a", days_ago=2)
    items = {i["titulo"].split()[0]: i for i in novelties(db, a, now=NOW)["items"]}
    assert items["Zanzibar"]["n_publicadores"] == 1 and items["Zanzibar"]["url"] is None
    assert items["Quokka"]["url"] == "HTTPS://secure.com/a"


def test_primary_with_http_url_is_confirmed_but_not_linked():
    db, a, _ = _db()
    _ev(db, a, "Filing Kestrel merger announced publicly", "http://www.sec.gov/Archives/k", source="SEC", days_ago=1)
    item = novelties(db, a, now=NOW)["items"][0]
    assert item["evidencia"] == EVIDENCE_CONFIRMED and item["url"] is None


def test_other_tenant_news_not_returned():
    db, a, _ = _db()
    _ev(db, a, "Own tenant story about Quokka", "https://own.com/a", days_ago=1, tenant=1)
    _ev(db, a, "Other tenant story about Zanzibar", "https://other.com/a", days_ago=1, tenant=2)
    db.info["tenant_id"] = 1  # tras sembrar: el guard de escritura bloquea cruzar tenants
    titles = [i["titulo"] for i in novelties(db, a, now=NOW)["items"]]
    assert titles == ["Own tenant story about Quokka"]


def test_blank_headlines_are_skipped():
    db, a, _ = _db()
    _ev(db, a, "   ", "https://blank.com/a", days_ago=1)
    _ev(db, a, "Real story about Tasmania antenna", "https://real.com/a", days_ago=1)
    out = novelties(db, a, now=NOW)
    assert [i["titulo"] for i in out["items"]] == ["Real story about Tasmania antenna"]
    assert out["total_historias"] == 1
    _ev(db, a, "", "https://blank.com/b", days_ago=1)
    assert novelties(db, a, now=NOW)["total_historias"] == 1


def test_explicit_tenant_predicate_is_fail_closed_without_context(monkeypatch):
    """Segunda capa: sin tenant en produccion, falla en vez de leer todos los tenants."""
    from types import SimpleNamespace

    from app.core import tenancy

    db, a, _ = _db()
    _ev(db, a, "Story about Quokka merger", "https://own.com/a", days_ago=1, tenant=2)
    monkeypatch.setattr(tenancy, "get_settings", lambda: SimpleNamespace(research_auth_required=True, is_production=True))
    with pytest.raises(RuntimeError, match="Tenant context is required"):
        novelties(db, a, now=NOW)
