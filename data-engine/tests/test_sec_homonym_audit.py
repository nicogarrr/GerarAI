"""Auditoria de homonimos SEC en fichas no elegibles (sin CIK, bolsa no US).

Prod 3-dic-2026: 9 fichas BME con hechos SEC de un homonimo de EE. UU. (PRM de
PRIM vs Perimeter, AMS vs American Shared, GCO vs Genesco...). La guarda #4528 vive
dentro de refresh_from_sec, pero sec_eligible cierra el paso a esas fichas (sin CIK
y bolsa no US), asi que nadie retiraba los hechos viejos. Tests sinteticos con la
forma de los casos reales.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base, Company, Document, FinancialFact
from app.services import sec_fundamentals_backfill as backfill
from app.services import tracked_financial_refresh as svc


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with factory() as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker, name, *, exchange="BME", currency="EUR", cik=None):
    row = Company(
        ticker=ticker, name=name, exchange=exchange, currency=currency, sector="S", industry="I",
        company_type="general", valuation_model="unassigned", special_sources=[],
        special_risks=[], factor_tags=[], cik=cik,
    )
    db.add(row)
    db.commit()
    return row


def _seed_sec(db, company, *, esef=False):
    doc = Document(company_id=company.id, title=f"SEC XBRL facts - {company.ticker}", source_type="SEC",
                   metadata_={"last_refreshed_at": "2026-10-01T10:00:00+00:00"})
    db.add(doc)
    db.commit()
    db.add(FinancialFact(company_id=company.id, source_id=doc.id, metric="revenue", period="2025:FY",
                         value=Decimal("650000000"), unit="USD", source_type="SEC"))
    if esef:
        edoc = Document(company_id=company.id, title=f"ESEF XBRL facts - {company.ticker}", source_type="ESEF")
        db.add(edoc)
        db.commit()
        db.add(FinancialFact(company_id=company.id, source_id=edoc.id, metric="revenue", period="2025:FY",
                             value=Decimal("1"), unit="EUR", source_type="ESEF"))
    db.commit()


def _facts(db, company, source_type):
    return list(db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id, FinancialFact.source_type == source_type)))


def _fake(monkeypatch, entity, *, cik="0000000077", calls=None):
    class _Fake:
        async def cik_of_sec_listing(self, ticker):
            if calls is not None:
                calls.append(ticker)
            if isinstance(cik, Exception):
                raise cik
            return cik

        async def company_facts(self, _cik):
            return {"cik": 77, "entityName": entity, "facts": {}}

    monkeypatch.setattr(svc, "SECClient", _Fake)


@pytest.mark.parametrize(("ticker", "name", "sec_name"), [
    ("PRM", "PRIM, S.A.", "Perimeter Solutions, Inc."),
    ("AMS", "AMADEUS IT GROUP, S.A.", "American Shared Hospital Services"),
    ("GCO", "GRUPO CATALANA OCCIDENTE, S.A.", "Genesco Inc."),
])
def test_homonym_sec_facts_are_retired_and_other_sources_survive(db, monkeypatch, ticker, name, sec_name):
    company = _company(db, ticker, name)
    _seed_sec(db, company, esef=True)
    _fake(monkeypatch, sec_name)
    result = asyncio.run(svc.refresh_free_financials(db, company))
    db.expire_all()
    assert result["reason"] == "sec_homonimo_retirado"
    assert _facts(db, company, "SEC") == []
    assert len(_facts(db, company, "ESEF")) == 1  # lo de otras fuentes no se toca


def test_compatible_sec_entity_is_left_alone(db, monkeypatch):
    company = _company(db, "XYZ", "Banco Alfa Industrias, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "BANCO ALFA INDUSTRIAS SA")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert len(_facts(db, company, "SEC")) == 1


@pytest.mark.parametrize("cik", [None, RuntimeError("red caida")])
def test_unresolved_or_failing_sec_lookup_retires_nothing(db, monkeypatch, cik):
    company = _company(db, "XYZ", "Alfa Industrias, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "Omega Solutions, Inc.", cik=cik)
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert len(_facts(db, company, "SEC")) == 1


def test_company_without_sec_facts_never_hits_the_network(db, monkeypatch):
    company = _company(db, "XYZ", "Alfa Industrias, S.A.")
    calls: list[str] = []
    _fake(monkeypatch, "Omega Solutions, Inc.", calls=calls)
    assert asyncio.run(svc.refresh_free_financials(db, company))["reason"] == "emisor_no_sec"
    assert calls == []


def test_us_listing_and_companies_with_cik_are_not_audited(db, monkeypatch):
    calls: list[str] = []
    _fake(monkeypatch, "Omega Solutions, Inc.", calls=calls)
    us = _company(db, "ABC", "ABC", exchange="NASDAQ", currency="USD")
    _seed_sec(db, us)
    assert not svc.needs_sec_identity_audit(db, us)
    with_cik = _company(db, "DEF", "Alfa Industrias, S.A.", cik="0000000077")
    _seed_sec(db, with_cik)
    assert not svc.needs_sec_identity_audit(db, with_cik)
    assert calls == []


def test_backfill_candidates_include_only_foreign_suspects_with_sec_facts(db):
    now = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    suspect = _company(db, "PRM", "PRIM, S.A.")
    _seed_sec(db, suspect)
    clean = _company(db, "CLN", "Limpia, S.A.")  # no US, sin hechos SEC: no entra
    eligible_us = _company(db, "KO", "Coca-Cola", exchange="NYSE", currency="USD")
    with_cik = _company(db, "DEF", "Con CIK, S.A.", cik="0000000077")
    _seed_sec(db, with_cik)
    ids = backfill._candidate_ids(db, now=now, limit=100)
    assert suspect.id in ids and eligible_us.id in ids and with_cik.id in ids
    assert clean.id not in ids


def test_card_named_like_its_ticker_is_not_audited(db, monkeypatch):
    """name == ticker (altas masivas UNKNOWN de prod: KEY, AHH...): la ficha no
    aporta evidencia de identidad; retirar legitimos es peor que no limpiar."""
    company = _company(db, "KEY", "KEY", exchange="UNKNOWN", currency="USD")
    _seed_sec(db, company)
    assert not svc.needs_sec_identity_audit(db, company)  # sin evidencia de identidad no se audita
    calls: list[str] = []
    _fake(monkeypatch, "KeyCorp", calls=calls)
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert len(_facts(db, company, "SEC")) == 1
    assert calls == []  # ni siquiera resuelve: no hay nombre con el que contrastar


def test_backfill_candidates_skip_cards_named_like_their_ticker(db):
    now = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    unnamed = _company(db, "KEY", "KEY", exchange="UNKNOWN", currency="USD")
    _seed_sec(db, unnamed)
    named = _company(db, "PRM", "PRIM, S.A.")
    _seed_sec(db, named)
    ids = backfill._candidate_ids(db, now=now, limit=100)
    assert named.id in ids
    assert unnamed.id not in ids


def test_retire_called_directly_with_ticker_named_card_touches_nothing(db, monkeypatch):
    company = _company(db, "AHH", "AHH", exchange="UNKNOWN", currency="USD")
    _seed_sec(db, company)
    calls: list[str] = []
    _fake(monkeypatch, "Armada Hoffler Properties, Inc.", calls=calls)
    assert asyncio.run(svc.retire_sec_homonym_facts(db, company)) is False
    assert calls == []
    assert len(_facts(db, company, "SEC")) == 1


def test_backfill_ignores_non_foreign_card_with_sec_facts(db):
    """Reserva auditor 3 (#6415): is_foreign_listing en backfill — una ficha NO
    extranjera (bolsa vacía, sin CIK) con hechos SEC no entra como sospechosa:
    la auditoría de homónimos solo mira listados extranjeros declarados."""
    now = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    empty_exchange = _company(db, "PRX", "Prueba X, S.A.", exchange="", currency="USD")
    _seed_sec(db, empty_exchange)
    ids = backfill._candidate_ids(db, now=now, limit=100)
    assert empty_exchange.id not in ids


def test_backfill_with_sec_respeta_aislamiento_de_tenant(db):
    """Reserva auditor 3 (#6415): un hecho SEC de OTRO tenant no convierte a la
    ficha en candidata de ESTE tenant (with_sec va filtrado por tenant)."""
    from sqlalchemy.orm import sessionmaker

    now = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    suspect = _company(db, "PRM", "PRIM, S.A.")
    otro = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False, expire_on_commit=False)()
    otro.info["tenant_id"] = 999999
    doc = Document(company_id=suspect.id, title="SEC XBRL facts - PRM", source_type="SEC")
    otro.add(doc)
    otro.commit()
    otro.add(FinancialFact(
        company_id=suspect.id, source_id=doc.id, metric="revenue", period="2025:FY",
        value=Decimal("1"), unit="USD", source_type="SEC",
    ))
    otro.commit()
    otro.close()
    ids = backfill._candidate_ids(db, now=now, limit=100)
    assert suspect.id not in ids


def test_empty_name_card_is_not_sec_eligible(db):
    """Reserva auditor 1 (#6470): quitar bool(name) de card_name_carries_identity
    sobrevivía; nombre vacío + UNKNOWN+USD sin CIK no debe entrar en SEC."""
    company = _company(db, "EPT", "", exchange="UNKNOWN", currency="USD")
    assert not svc.sec_eligible(company)


def test_backfill_with_sec_filtro_explicito_de_tenant(db):
    """Reserva auditor 3 (#6476): el with_sec del backfill lleva tenant_filters
    EXPLÍCITO; con la criteria automática de sesión desactivada
    (include_all_tenants) es lo único que oculta el hecho de otro tenant."""
    from sqlalchemy.orm import sessionmaker

    now = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    suspect = _company(db, "PRM", "PRIM, S.A.")
    otro = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False, expire_on_commit=False)()
    otro.info["tenant_id"] = 999999
    doc = Document(company_id=suspect.id, title="SEC XBRL facts - PRM", source_type="SEC")
    otro.add(doc)
    otro.commit()
    otro.add(FinancialFact(
        company_id=suspect.id, source_id=doc.id, metric="revenue", period="2025:FY",
        value=Decimal("1"), unit="USD", source_type="SEC",
    ))
    otro.commit()
    otro.close()
    s = sessionmaker(
        bind=db.get_bind(), autoflush=False, autocommit=False, expire_on_commit=False,
        execution_options={"include_all_tenants": True},
    )()
    s.info["tenant_id"] = "tenant-test"
    ids = backfill._candidate_ids(s, now=now, limit=100)
    assert suspect.id not in ids
    s.close()


def _real_sec(monkeypatch, sec_ticker, cik, title, entity_name):
    """SECClient real con indice ticker->CIK sintetico, SIN red y SIN mockear
    la resolucion: lookup/lookup_named corren de verdad sobre CikIndex; solo
    se sustituyen el indice, el manifest y la descarga de company_facts."""
    from app.services.connectors import sec as sec_module
    from app.services.sec_ticker import CikIndex

    client = sec_module.SECClient()

    async def _index():
        return CikIndex([(sec_ticker, cik, title)])

    async def company_facts(_cik):
        return {"cik": int(cik), "entityName": entity_name, "facts": {}}

    client._ticker_index = _index  # type: ignore[method-assign]
    client.company_facts = company_facts  # type: ignore[method-assign]
    monkeypatch.setattr(sec_module.sec_edgar, "manifest_cik", lambda *_a, **_k: None)
    monkeypatch.setattr(svc, "SECClient", lambda *a, **k: client)


def test_via_organica_resuelve_el_indice_real_y_retira_el_caso_lre(db, monkeypatch):
    """La SEC dice que LRE es Lead Real Estate Co Ltd; la ficha es Lar
    Espana (BME). Con cik_for_ticker esta via era codigo muerto: lookup_named
    devuelve None justo cuando el nombre no casa, que es el caso a limpiar
    (medido por el piloto en la simulacion #6415)."""
    company = _company(db, "LRE", "Lar España Real Estate SOCIMI, S.A.")
    _seed_sec(db, company, esef=True)
    _real_sec(monkeypatch, "LRE", "0001888980", "Lead Real Estate Co Ltd", "Lead Real Estate Co Ltd")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    db.expire_all()
    assert result["reason"] == "sec_homonimo_retirado"
    assert _facts(db, company, "SEC") == []
    assert len(_facts(db, company, "ESEF")) == 1  # lo de otras fuentes no se toca


def test_via_organica_conserva_entidad_compatible(db, monkeypatch):
    company = _company(db, "XYZ", "Banco Alfa Industrias, S.A.")
    _seed_sec(db, company)
    _real_sec(monkeypatch, "XYZ", "0000000077", "BANCO ALFA INDUSTRIAS SA", "BANCO ALFA INDUSTRIAS SA")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert len(_facts(db, company, "SEC")) == 1


def test_via_organica_sin_registro_sec_no_toca_nada(db, monkeypatch):
    company = _company(db, "ZZZ", "Zeta Industrias, S.A.")
    _seed_sec(db, company)
    _real_sec(monkeypatch, "QQQ", "0000000077", "Omega Solutions, Inc.", "Omega Solutions, Inc.")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert len(_facts(db, company, "SEC")) == 1


def test_cik_of_sec_listing_prefiere_el_manifest(db, monkeypatch):
    """El manifest revisado manda sobre el indice, igual que en cik_for_ticker."""
    from app.services.connectors import sec as sec_module

    monkeypatch.setattr(sec_module.sec_edgar, "manifest_cik", lambda *_a, **_k: "0001234567")
    client = sec_module.SECClient()
    assert asyncio.run(client.cik_of_sec_listing("LRE")) == "0001234567"


def test_cik_of_sec_listing_normaliza_el_ticker_a_mayusculas(monkeypatch):
    from app.services.connectors import sec as sec_module

    seen = []
    monkeypatch.setattr(sec_module.sec_edgar, "manifest_cik", lambda t, *_a, **_k: seen.append(t) or None)

    class _Idx:
        def lookup(self, t):
            seen.append(t)
            return "0000000042"

    client = sec_module.SECClient()

    async def _idx():
        return _Idx()

    monkeypatch.setattr(client, "_ticker_index", _idx)
    assert asyncio.run(client.cik_of_sec_listing("lre")) == "0000000042"
    assert seen == ["LRE", "LRE"]


# --- Traza de la auditoria (IBG, 7-dic-2026): cada decision con su motivo ---


def test_audit_reason_retirado(db, monkeypatch):
    company = _company(db, "IBG", "IBERPAPEL GESTION, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "Innovation Beverage Group Ltd")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "sec_homonimo_retirado"
    assert _facts(db, company, "SEC") == []


def test_audit_reason_nombre_compatible_no_retira(db, monkeypatch):
    company = _company(db, "SAN", "Banco Santander, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "Banco Santander, S.A.")
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert result["sec_audit"] == "nombre_compatible"
    assert len(_facts(db, company, "SEC")) == 1


def test_audit_reason_sin_cik(db, monkeypatch):
    company = _company(db, "IBG", "IBERPAPEL GESTION, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "X", cik=None)
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["sec_audit"] == "sin_cik"
    assert len(_facts(db, company, "SEC")) == 1


def test_audit_reason_error_falla_cerrado_con_motivo(db, monkeypatch):
    company = _company(db, "IBG", "IBERPAPEL GESTION, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "X", cik=TimeoutError("sec caida"))
    result = asyncio.run(svc.refresh_free_financials(db, company))
    assert result["reason"] == "emisor_no_sec"
    assert result["sec_audit"] == "error:TimeoutError"
    assert len(_facts(db, company, "SEC")) == 1


def test_audit_reason_sin_identidad(db, monkeypatch):
    company = _company(db, "AHH", "AHH", exchange="UNKNOWN", currency="USD")
    _seed_sec(db, company)
    _fake(monkeypatch, "Armada Hoffler")
    assert asyncio.run(svc.audit_sec_homonym(db, company)) == (False, "sin_identidad")


def test_audit_logs_the_decision(db, monkeypatch, caplog):
    import logging

    company = _company(db, "IBG", "IBERPAPEL GESTION, S.A.")
    _seed_sec(db, company)
    _fake(monkeypatch, "X", cik=None)
    with caplog.at_level(logging.INFO, logger="app.services.tracked_financial_refresh"):
        asyncio.run(svc.refresh_free_financials(db, company))
    assert any("IBG" in r.getMessage() and "sin_cik" in r.getMessage() for r in caplog.records)
