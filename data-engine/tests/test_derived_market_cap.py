"""Market cap derivado (QA AENA/ASML): precio x acciones con fuente, como
respaldo cuando el proveedor no cubre; nunca pisa un market_cap de
proveedor fresco ni inventa acciones."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from app.models.entities import (
    Base,
    Company,
    CorporateAction,
    FinancialFact,
    MarketPrice,
    Tenant,
)
from app.services.derived_market_cap_service import refresh_derived_market_cap

# Fecha real: el endpoint usa date.today(); con una constante el test caducaba solo
# (precio "de hace 3 dias" pasaba a viejo y el derivado se negaba a servirse, que es correcto).
TODAY = date.today()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        session.add(Tenant(id=1, external_id="one"))
        session.commit()
        session.info["tenant_id"] = 1
        yield session
    engine.dispose()


def _company(db, ticker="AENA", currency="EUR"):
    company = Company(
        ticker=ticker, name=ticker, exchange="BME", currency=currency,
        sector="S", industry="I", company_type="standard",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _price(db, company, close, day):
    db.add(MarketPrice(company_id=company.id, date=day, open=close, high=close,
                       low=close, close=close))


def _fact(db, company, metric, value, *, year=None, source="ESEF", reported=True):
    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(str(value)),
        unit="EUR", period=f"{year}-12-31:FY" if year else "2026-10-16",
        fiscal_year=year, fiscal_quarter="FY" if year else None,
        source_type=source, is_reported=reported, tenant_id=1,
    ))


@pytest.mark.parametrize("company_unit,quote_unit", [("", None), ("   ", " "), ("not-a-currency", None)])
def test_no_market_cap_without_a_verified_unit(db, company_unit, quote_unit):
    company = _company(db, currency=company_unit)
    db.add(MarketPrice(company_id=company.id, date=TODAY, close=Decimal("10"), quote_currency=quote_unit))
    _fact(db, company, "shares_outstanding", 100, source="SEC")
    db.commit()

    assert refresh_derived_market_cap(db, company, today=TODAY) == {
        "status": "unavailable", "reason": "unknown_cap_currency",
    }
    assert db.scalar(select(FinancialFact).where(FinancialFact.metric == "market_cap")) is None


@pytest.mark.parametrize("quote_unit,expected_unit,expected_cap", [
    ("EUR", "EUR", 150000),
    ("GBp", "GBP", 1500),
    ("GBX", "GBP", 1500),
    ("USD", "USD", 150000),
])
def test_unlabelled_company_keeps_the_verified_quote_unit(db, quote_unit, expected_unit, expected_cap):
    company = _company(db, currency="")
    db.add(MarketPrice(company_id=company.id, date=TODAY, close=Decimal("1500"), quote_currency=quote_unit))
    _fact(db, company, "shares_outstanding", 100, source="SEC")
    db.commit()

    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok" and result["currency"] == expected_unit
    assert result["market_cap"] == expected_cap
    row = db.scalar(select(FinancialFact).where(FinancialFact.metric == "market_cap"))
    assert row is not None and (row.unit, row.value) == (expected_unit, Decimal(expected_cap))


def test_derived_from_reported_shares(db):
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(25.70 * 150_000_000)
    fact = db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap"))
    assert fact.is_reported is False and fact.source_type == "derived"
    assert fact.unit == "EUR" and fact.period == (TODAY - timedelta(days=3)).isoformat()


def test_aena_case_shares_derived_from_net_income_over_eps(db):
    """AENA: sin conteo de acciones en ESEF; acciones = net_income/EPS del
    mismo ejercicio (10,87 EUR FY2023 real)."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "net_income", 1_934_000_000, year=2024)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2024)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert "derived_net_income_over_eps FY2024" in result["shares_basis"]
    assert result["market_cap"] == pytest.approx(
        25.70 * (1_934_000_000 / 12.89), rel=1e-6)


@pytest.mark.parametrize("eps_end,eps_label,eps_quarter,income_unit,eps_unit", [
    ("03-31", "Q1", "Q1", "EUR", "EUR/share"),
    ("12-31", "Q4", None, "EUR", "EUR/share"),
    ("12-31", "FY", "Q4", "EUR", "EUR/share"),
    ("06-30", "FY", "FY", "EUR", "EUR/share"),
    ("12-31", "FY", "FY", "EUR", "USD/share"),
    ("12-31", "FY", "FY", "EUR", "EUR/bond"),
    ("12-31", "FY", "FY", "EUR", ""),
    ("12-31", "FY", "FY", "pure", "EUR/share"),
])
def test_incompatible_income_and_eps_never_invent_shares(db, eps_end, eps_label, eps_quarter, income_unit, eps_unit):
    company = _company(db)
    year = TODAY.year - 1
    _price(db, company, Decimal("10"), TODAY)
    db.add(FinancialFact(
        company_id=company.id, metric="net_income", value=Decimal("500"), unit=income_unit,
        period=f"{year}-12-31:FY", fiscal_year=year, fiscal_quarter="FY", source_type="ESEF", is_reported=True,
    ))
    db.add(FinancialFact(
        company_id=company.id, metric="eps_diluted", value=Decimal("1"), unit=eps_unit,
        period=f"{year}-{eps_end}:{eps_label}", fiscal_year=year, fiscal_quarter=eps_quarter,
        source_type="ESEF", is_reported=True,
    ))
    db.commit()

    assert refresh_derived_market_cap(db, company, today=TODAY) == {"status": "unavailable", "reason": "no_shares"}
    assert db.scalar(select(FinancialFact).where(FinancialFact.metric == "market_cap")) is None


@pytest.mark.parametrize("income_unit,amount,eps_unit,eps", [
    ("GBP", "500", "GBp/share", "500"),
    ("GBX", "50000", "GBP/shares", "5"),
    ("GBP", "500", "GBP", "5"),
    ("GBP", "500", "gbp/share", "5"),
])
def test_equivalent_income_and_eps_units_keep_the_exact_share_count(db, income_unit, amount, eps_unit, eps):
    company = _company(db, currency="GBP")
    year = TODAY.year - 1
    _price(db, company, Decimal("10"), TODAY)
    for name, value, unit in [("net_income", amount, income_unit), ("eps_diluted", eps, eps_unit)]:
        db.add(FinancialFact(
            company_id=company.id, metric=name, value=Decimal(value), unit=unit,
            period=f"{year}-12-31:FY", fiscal_year=year, fiscal_quarter="FY", source_type="ESEF", is_reported=True,
        ))
    db.commit()

    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok" and result["market_cap"] == 1000
    assert result["currency"] == "GBP"


def test_vendor_market_cap_never_overwritten(db):
    company = _company(db)
    day = TODAY - timedelta(days=1)
    _price(db, company, Decimal("25.70"), day)
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("3900000000"), unit="EUR", period=day.isoformat(),
        source_type="FMP_profile", is_reported=True, tenant_id=1))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "skipped"
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1 and caps[0].source_type == "FMP_profile"


def test_no_shares_no_cap_honest(db):
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "unavailable" and result["reason"] == "no_shares"


def test_stale_price_no_cap(db):
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=30))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "unavailable" and result["reason"] == "no_fresh_price"


def test_idempotent_rewrite(db):
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    refresh_derived_market_cap(db, company, today=TODAY)
    refresh_derived_market_cap(db, company, today=TODAY)
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1


def test_watchlist_metrics_endpoint_reports_derived_cap_and_per(db):
    from datetime import timedelta as _td

    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - _td(days=1))
    # Ejercicio relativo a hoy (antes FY2024 fijo): un ejercicio de más de 18 meses ya da PER N/D
    # (regla «per-antiguedad-v1», tests/test_r5_datos_per_antiguedad.py).
    _fact(db, company, "net_income", 1_934_000_000, year=TODAY.year - 1)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=TODAY.year - 1)
    db.commit()
    refresh_derived_market_cap(db, company, today=TODAY)

    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] == pytest.approx(
        25.70 * (1_934_000_000 / 12.89), rel=1e-6)
    assert payload["per"] == pytest.approx(25.70 / 12.89, rel=1e-6)
    assert payload["currency"] == "EUR"
    assert any("derivada" in src for src in payload["sources"])


def test_watchlist_metrics_endpoint_derives_on_demand(db):
    # QA Tester 6 (19-oct-2026): el endpoint deriva el cap si el barrido
    # aún no lo escribió, sin llamada previa a refresh_derived_market_cap.
    from datetime import timedelta as _td

    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - _td(days=1))
    _fact(db, company, "net_income", 1_934_000_000, year=2024)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2024)
    db.commit()

    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] == pytest.approx(
        25.70 * (1_934_000_000 / 12.89), rel=1e-6)
    assert any("derivada" in src for src in payload["sources"])


def test_watchlist_metrics_endpoint_honest_nulls(db):
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db, ticker="NODATA")
    db.commit()
    payload = watchlist_metrics("NODATA", db)
    # per_* (A18) y market_cap_* (A19) viajan a null: huecos honestos.
    assert payload == {"market_cap": None, "per": None,
                       "currency": "EUR", "sources": [],
                       "per_eps": None, "per_price": None,
                       "per_price_date": None, "per_kind": None,
                       "market_cap_currency": None, "market_cap_source": None,
                       "market_cap_as_of": None, "market_cap_derived": None}
    assert watchlist_metrics("UNKNOWN", db)["market_cap"] is None
def _split(db, company, effective, ratio):
    db.add(CorporateAction(
        company_id=company.id, action_type="split", ratio=Decimal(str(ratio)),
        effective_date=effective, description="test split",
    ))


def _backdate_updated_at(db, company, hours):
    """updated_at antiguo sin disparar el onupdate (valor explícito manda)."""
    db.execute(
        update(FinancialFact)
        .where(FinancialFact.company_id == company.id,
               FinancialFact.metric == "market_cap")
        .values(updated_at=datetime.now(UTC) - timedelta(hours=hours))
    )
    db.flush()


def test_derived_cap_adjusted_for_split_after_period(db):
    """Caso real AENA (medido en prod 19-oct-2026): split 10:1 tras el
    FY2025; precio post-split x acciones derivadas pre-split daba el cap
    10x bajo (3,93B en vez de ~39,3B). El recuento se expresa en acciones
    actuales multiplicando por el factor acumulado, como el PER.

    Nota (#3227 + este cambio): el split va ANTES del ultimo cierre (como en
    el caso real: 25,70 ya era precio post-split). Antes el test ponia el
    cierre un dia antes del split; ese hueco es ahora N/D porque la base de
    ese cierre es desconocida (ver test_close_before_effective_split_is_nd)."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=4), 10)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["split_factor"] == 10
    assert "ajustadas por split x10" in result["shares_basis"]
    assert result["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89) * 10, rel=1e-6)
    fact = db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap"))
    assert fact.is_adjusted is True


def test_reported_shares_adjusted_for_split_after_dei(db):
    """Conteo reportado (SEC dei) con split posterior: tambien se expresa
    en acciones actuales, como la serie de long_term_model_service."""
    company = _company(db)
    _price(db, company, Decimal("60"), TODAY - timedelta(days=1))
    db.add(FinancialFact(
        company_id=company.id, metric="shares_outstanding",
        value=Decimal("150000000"), unit="shares", period="2026-06-30:DEI",
        source_type="SEC", is_reported=True, tenant_id=1,
    ))
    _split(db, company, date(2026, 8, 1), 4)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(60 * 600_000_000)
    assert "reported_shares_outstanding" in result["shares_basis"]
    assert "ajustadas por split x4" in result["shares_basis"]


def test_split_before_period_not_applied(db):
    """Split anterior al cierre del ejercicio del hecho: el recuento ya es
    post-split, factor 1 y nada que declarar."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, date(2024, 1, 15), 10)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["split_factor"] == 1.0
    assert "ajustadas por split" not in result["shares_basis"]
    assert result["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89), rel=1e-6)
    fact = db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap"))
    assert fact.is_adjusted is False


def test_endpoint_declares_split_adjusted_derived_cap(db):
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=4), 10)
    db.commit()
    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89) * 10, rel=1e-6)
    assert any("acciones ajustadas por split" in src for src in payload["sources"])


def test_endpoint_refreshes_existing_derived_row(db):
    """Revisión auditor 19-oct-2026: un derivado antiguo erróneo no se sirve
    indefinidamente: la fila derivada se recalcula (con el ajuste de split
    ya aplicado) en cada lectura."""
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=4), 10)
    # Derivado antiguo erróneo (valor imposible: debe ser reemplazado),
    # envejecido más allá del TTL para que el refresco proceda:
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("999"), unit="EUR",
        period=(TODAY - timedelta(days=3)).isoformat(),
        source_type="derived", is_reported=False, tenant_id=1,
    ))
    db.commit()
    _backdate_updated_at(db, company, 7)
    db.commit()
    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89) * 10, rel=1e-6)
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1  # idempotente: el derivado viejo se reemplaza


def test_endpoint_refresh_persists_committed(db):
    """Revisión auditor 19-oct-2026: get_db cierra cada request con
    rollback; sin commit explícito el derivado del GET no se persistía
    nunca. Tras la lectura, una sesión NUEVA ve el hecho."""
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    db.commit()
    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] is not None
    engine = db.bind
    from sqlalchemy.orm import sessionmaker
    with sessionmaker(engine)() as fresh:
        caps = fresh.scalars(select(FinancialFact).where(
            FinancialFact.company_id == company.id,
            FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1 and caps[0].source_type == "derived"


def test_endpoint_never_rewrites_vendor_cap(db):
    """Un market_cap de proveedor NO se refresca ni se toca."""
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    day = TODAY - timedelta(days=1)
    _price(db, company, Decimal("25.70"), day)
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("3900000000"), unit="EUR", period=day.isoformat(),
        source_type="FMP_profile", is_reported=True, tenant_id=1))
    db.commit()
    payload = watchlist_metrics("aena", db)
    assert payload["market_cap"] == pytest.approx(3_900_000_000)
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1 and caps[0].source_type == "FMP_profile"


def test_fresh_identical_derived_not_rewritten(db):
    """TTL (revisión auditor): un derivado idéntico y fresco no se
    reescribe: nada de delete+insert+commit en cada lectura."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    first = refresh_derived_market_cap(db, company, today=TODAY)
    assert first["status"] == "ok"
    second = refresh_derived_market_cap(db, company, today=TODAY)
    assert second["status"] == "skipped" and second["reason"] == "fresh_derived"
    fact = db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap"))
    assert float(fact.value) == pytest.approx(25.70 * 150_000_000)


def test_wrong_fresh_row_corrected_despite_ttl(db):
    """Revisión auditor: el TTL acota reescrituras, nunca blinda un valor
    malo: una fila derivada FRESCA pero errónea se corrige en la primera
    lectura (caso AENA: 3,93B escrito antes del fix del split)."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=4), 10)
    # Fila fresca pero errónea (escrita por el algoritmo anterior):
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("3931817034"), unit="EUR",
        period=(TODAY - timedelta(days=3)).isoformat(),
        source_type="derived", is_reported=False, tenant_id=1,
    ))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89) * 10, rel=1e-6)


def test_unavailable_branches_delete_old_derived(db):
    """Revisión auditor: sin precio fresco o sin acciones, el derivado
    viejo se BORRA (no se sirve un valor de hace 30 días como vigente)."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=30))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("3855000000"), unit="EUR",
        period=(TODAY - timedelta(days=30)).isoformat(),
        source_type="derived", is_reported=False, tenant_id=1,
    ))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "unavailable" and result["reason"] == "no_fresh_price"
    assert db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap",
        FinancialFact.source_type == "derived")).all() == []


def test_vendor_fresh_deletes_old_derived(db):
    """Con cap de proveedor fresco el derivado viejo también se borra:
    el respaldo sobra cuando el proveedor cubre."""
    company = _company(db)
    day = TODAY - timedelta(days=1)
    _price(db, company, Decimal("25.70"), day)
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("999"), unit="EUR", period=day.isoformat(),
        source_type="derived", is_reported=False, tenant_id=1))
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap",
        value=Decimal("3900000000"), unit="EUR", period=day.isoformat(),
        source_type="FMP_profile", is_reported=True, tenant_id=1))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "skipped" and result["reason"] == "vendor_market_cap_fresh"
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1 and caps[0].source_type == "FMP_profile"


def test_ttl_none_writes_only_on_change(db):
    """ttl=None (barrido nocturno): una fila idéntica nunca se reescribe;
    solo se escribe cuando el valor cambia."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    assert refresh_derived_market_cap(db, company, today=TODAY, ttl=None)["status"] == "ok"
    _backdate_updated_at(db, company, 72)
    db.commit()
    # Idéntica aunque muy vieja: sin reescritura.
    assert refresh_derived_market_cap(db, company, today=TODAY, ttl=None)["reason"] == "fresh_derived"
    # Y con precio nuevo: se escribe aunque la fila sea idéntica en frescura.
    _price(db, company, Decimal("30.00"), TODAY)
    db.commit()
    _backdate_updated_at(db, company, 1)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY, ttl=None)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(30.00 * 150_000_000)


def test_stale_derived_beyond_ttl_refreshed_in_place(db):
    """Superado el TTL se refresca ACTUALIZANDO la misma fila (sin ventana
    sin fila ni duplicados por GET concurrentes)."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    db.commit()
    refresh_derived_market_cap(db, company, today=TODAY)
    _backdate_updated_at(db, company, 7)
    _price(db, company, Decimal("30.00"), TODAY)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(30.00 * 150_000_000)
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1


def test_duplicate_derived_rows_repaired(db):
    """Dos filas derivadas (p. ej. de una carrera de primeros refrescos):
    el siguiente refresco deja exactamente una, con el valor correcto."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 150_000_000, year=None, source="SEC")
    for value in (111, 222):
        db.add(FinancialFact(
            company_id=company.id, metric="market_cap",
            value=Decimal(value), unit="EUR",
            period=(TODAY - timedelta(days=1)).isoformat(),
            source_type="derived", is_reported=False, tenant_id=1,
        ))
    db.commit()
    _backdate_updated_at(db, company, 7)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    caps = db.scalars(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")).all()
    assert len(caps) == 1
    assert float(caps[0].value) == pytest.approx(25.70 * 150_000_000)


def test_two_consecutive_refreshes_second_is_skipped(db):
    """Revisión auditor (medido con AENA): la división larga del recuento
    derivado deja más de 6 decimales y sin cuantizar cada refresh
    reescribía. Dos refrescos seguidos: el segundo es skipped."""
    company = _company(db)
    _price(db, company, Decimal("25.700001"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=4), 10)
    db.commit()
    first = refresh_derived_market_cap(db, company, today=TODAY)
    assert first["status"] == "ok"
    second = refresh_derived_market_cap(db, company, today=TODAY)
    assert second["status"] == "skipped" and second["reason"] == "fresh_derived"


def test_ebro_reviewed_eps_conflict_blocks_per_and_derivation(db):
    from app.api.routes.watchlist import watchlist_metrics
    from app.models import Document
    from app.services.esef_fact_quarantine import EBRO_LEI
    from app.valuation.financial_snapshot import _facts_for_metric

    company = _company(db, ticker="EBRO")
    source = Document(company_id=company.id, title="ESEF EBRO", source_type="ESEF", metadata_={"lei": EBRO_LEI})
    db.add(source)
    db.flush()
    _price(db, company, Decimal("17.74"), date.today())
    db.add(FinancialFact(company_id=company.id, metric="eps_diluted", value=Decimal("1351"), unit="EUR/share", period="2025-01-01:FY", fiscal_year=2025, fiscal_quarter="FY", source_id=source.id, source_type="ESEF", is_reported=True))
    db.commit()
    payload = watchlist_metrics("EBRO", db)
    assert payload["per"] is None
    assert any("cuarentena" in reason for reason in payload["sources"])
    assert _facts_for_metric(db, company.id, "eps_diluted") == []
    assert db.scalar(select(FinancialFact.value).where(FinancialFact.company_id==company.id, FinancialFact.metric=="eps_diluted")) == Decimal("1351")


def test_adr_cap_uses_price_per_ordinary_share(db):
    """BABA: 1 ADR = 8 ordinarias (tabla citada); el filing cuenta ORDINARIAS.

    Cálculo independiente: 160 USD / 8 = 20 USD por ordinaria x 19.200 M
    ordinarias = 384.000 M USD (en main 160 x 19.200 M = 3,07 billones).
    """
    company = _company(db, ticker="BABA", currency="USD")
    _price(db, company, Decimal("160"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 19_200_000_000, year=None, source="SEC")
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["market_cap"] == pytest.approx(384_000_000_000)
    assert result["adr_ratio"] == 8


def test_adr_tag_without_ratio_no_cap(db):
    company = _company(db, ticker="XADR", currency="USD")
    company.factor_tags = ["adr"]
    _price(db, company, Decimal("160"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 19_200_000_000, year=None, source="SEC")
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result == {"status": "unavailable", "reason": "adr_ratio_unknown"}


def test_close_before_effective_split_is_nd(db):
    """Ultimo cierre anterior a un split ya efectivo: ese precio puede estar
    en la base vieja (25,70 x 10 acciones -> cap x10) o ya ajustado por el
    proveedor; no se sabe. N/D, como el margen de seguridad y el DCF inverso
    de la valoracion (#3227); y un derivado previo se borra, no se sirve."""
    company = _company(db)
    _price(db, company, Decimal("257.00"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=2), 10)
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap", value=Decimal("1"),
        unit="EUR", period=(TODAY - timedelta(days=5)).isoformat(),
        source_type="derived", is_reported=False, tenant_id=1,
    ))
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result == {
        "status": "unavailable", "reason": "price_basis_unknown_after_split"}
    assert db.scalar(select(FinancialFact).where(
        FinancialFact.company_id == company.id,
        FinancialFact.metric == "market_cap")) is None


def test_split_after_close_but_in_future_not_counted(db):
    """Un split posterior a HOY (anunciado, no efectivo) no ajusta las
    acciones ni bloquea: el cierre y el recuento siguen en la misma base."""
    company = _company(db)
    _price(db, company, Decimal("25.70"), TODAY - timedelta(days=1))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY + timedelta(days=5), 10)
    db.commit()
    result = refresh_derived_market_cap(db, company, today=TODAY)
    assert result["status"] == "ok"
    assert result["split_factor"] == 1.0
    assert result["market_cap"] == pytest.approx(
        25.70 * (1_972_000_000 / 12.89), rel=1e-6)


def test_watchlist_per_nd_when_close_before_effective_split(db):
    """PER de la watchlist: cierre de hace 3 dias, split 10:1 efectivo hace 2.
    Base del cierre desconocida: PER N/D (antes 257 / 12,89 = 19,9 con un
    cierre que podia estar ya ajustado -> PER real 199)."""
    from app.api.routes.watchlist import watchlist_metrics

    company = _company(db)
    _price(db, company, Decimal("257.00"), TODAY - timedelta(days=3))
    _fact(db, company, "net_income", 1_972_000_000, year=2025)
    _fact(db, company, "eps_diluted", Decimal("12.89"), year=2025)
    _split(db, company, TODAY - timedelta(days=2), 10)
    db.commit()
    payload = watchlist_metrics("aena", db)
    assert payload["per"] is None
    assert payload["market_cap"] is None
    assert any("anterior a un split ya efectivo" in s for s in payload["sources"])


def test_canonical_stale_reported_yields_to_fresh_derived(db):
    # A19: cap de proveedor con periodo de hace 90 días (backfill sin
    # cadencia diaria) tapaba el derivado precio x acciones de esta semana
    # y se servía como vigente. Manda el de periodo más reciente.
    from app.services.derived_market_cap_service import canonical_market_cap

    company = _company(db, ticker="STAL", currency="EUR")
    _price(db, company, Decimal("10"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 100_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap", value=Decimal("500000000"),
        unit="USD", period=(TODAY - timedelta(days=90)).isoformat(),
        source_type="Finnhub", is_reported=True, tenant_id=1,
    ))
    db.commit()
    cap = canonical_market_cap(db, company)
    assert cap is not None and cap["derived"] is True, cap
    assert cap["value"] == pytest.approx(10 * 100_000_000)
    assert cap["currency"] == "EUR"
    assert cap["as_of"] == (TODAY - timedelta(days=1)).isoformat()


def test_canonical_fresh_reported_still_wins(db):
    # Reportada reciente: sigue mandando sobre el derivado (A18).
    from app.services.derived_market_cap_service import canonical_market_cap

    company = _company(db, ticker="FRSH", currency="EUR")
    _price(db, company, Decimal("10"), TODAY - timedelta(days=1))
    _fact(db, company, "shares_outstanding", 100_000_000, year=None, source="SEC")
    db.add(FinancialFact(
        company_id=company.id, metric="market_cap", value=Decimal("1230000000"),
        unit="EUR", period=(TODAY - timedelta(days=2)).isoformat(),
        source_type="Finnhub", is_reported=True, tenant_id=1,
    ))
    db.commit()
    cap = canonical_market_cap(db, company)
    assert cap is not None and cap["derived"] is False, cap
    assert cap["value"] == pytest.approx(1_230_000_000)


def test_select_canonical_cap_fact_readonly_matches_canonical_rule():
    # A20: Cerebro/screener leen sin refrescar; la selección es la canónica
    # (reportado primero; reportado >30 días cede ante derivado más reciente),
    # no fiscal_year/created_at.
    from app.services.derived_market_cap_service import select_canonical_cap_fact

    def row(value, period, *, reported, source, fy=None):
        return FinancialFact(
            company_id=1, metric="market_cap", value=Decimal(str(value)),
            unit="USD", period=period, fiscal_year=fy,
            source_type=source, is_reported=reported, tenant_id=1,
        )

    stale = row(500, (TODAY - timedelta(days=90)).isoformat(), reported=True, source="Finnhub", fy=TODAY.year)
    derived = row(1000, (TODAY - timedelta(days=1)).isoformat(), reported=False, source="derived")
    assert select_canonical_cap_fact([stale, derived], today=TODAY) is derived
    fresh = row(600, (TODAY - timedelta(days=2)).isoformat(), reported=True, source="Finnhub")
    assert select_canonical_cap_fact([derived, fresh], today=TODAY) is fresh
    # Sin derivado más reciente, la reportada vieja se sirve fechada.
    old_derived = row(900, (TODAY - timedelta(days=120)).isoformat(), reported=False, source="derived")
    assert select_canonical_cap_fact([stale, old_derived], today=TODAY) is stale
    assert select_canonical_cap_fact([], today=TODAY) is None


def test_market_cap_uses_latest_price_at_or_before_requested_date(db):
    from app.services.derived_market_cap_service import _latest_price

    company = _company(db)
    _price(db, company, 50, TODAY - timedelta(days=1))
    _price(db, company, 100, TODAY + timedelta(days=1))
    db.flush()
    assert _latest_price(db, company, today=TODAY).close == Decimal("50")


def _dated_fact(db, company, *, metric, value, period, filed=None):
    fact = FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(value),
        unit="shares" if metric == "shares_outstanding" else "EUR",
        period=period.isoformat(), filed=filed, source_type="SEC",
        is_reported=True, tenant_id=1,
    )
    db.add(fact)
    return fact


@pytest.mark.parametrize("future_field", ["filed", "period"])
def test_derived_cap_uses_last_available_share_count_before_limit(db, future_field):
    company = _company(db)
    # Explicit historical cutoff: the report is available now but not as of D.
    cutoff = TODAY - timedelta(days=30)
    _price(db, company, Decimal("10"), cutoff)
    prior = _dated_fact(db, company, metric="shares_outstanding", value="100",
                        period=cutoff - timedelta(days=4), filed=cutoff)
    later = _dated_fact(
        db, company, metric="shares_outstanding", value="900",
        period=cutoff + timedelta(days=1) if future_field == "period" else cutoff - timedelta(days=1),
        filed=cutoff + timedelta(days=1) if future_field == "filed" else None,
    )
    db.commit()

    result = refresh_derived_market_cap(db, company, today=cutoff)
    assert result["market_cap"] == 1000
    assert prior.value == 100 and later.value == 900
    # Inclusive boundary: with the same quote the once-future evidence is now available.
    next_result = refresh_derived_market_cap(db, company, today=cutoff + timedelta(days=1))
    assert next_result["market_cap"] == 9000


def test_future_shares_alone_do_not_create_a_cap(db):
    company = _company(db)
    _price(db, company, Decimal("10"), TODAY)
    _dated_fact(db, company, metric="shares_outstanding", value="900",
                period=TODAY, filed=TODAY + timedelta(days=1))
    db.commit()
    assert refresh_derived_market_cap(db, company, today=TODAY) == {
        "status": "unavailable", "reason": "no_shares",
    }
    assert db.scalar(select(FinancialFact).where(FinancialFact.metric == "market_cap")) is None


@pytest.mark.parametrize("metric", ["net_income", "eps_diluted"])
def test_future_eps_or_income_cannot_derive_shares(db, metric):
    company = _company(db)
    _price(db, company, Decimal("10"), TODAY)
    for name, value in [("net_income", "500"), ("eps_diluted", "5")]:
        row = _dated_fact(db, company, metric=name, value=value,
                          period=date(TODAY.year - 1, 12, 31),
                          filed=TODAY + timedelta(days=int(name == metric)))
        row.fiscal_year = TODAY.year - 1
    db.commit()
    assert refresh_derived_market_cap(db, company, today=TODAY) == {
        "status": "unavailable", "reason": "no_shares",
    }


@pytest.mark.parametrize("future_field", ["filed", "period"])
def test_vendor_cap_not_available_yet_cannot_suppress_or_replace_derived_cap(db, future_field):
    from app.services.derived_market_cap_service import (
        canonical_cap_fact_readonly,
        canonical_market_cap,
        select_canonical_cap_fact,
    )

    company = _company(db)
    _price(db, company, Decimal("10"), TODAY)
    _dated_fact(db, company, metric="shares_outstanding", value="100", period=TODAY, filed=TODAY)
    later = _dated_fact(
        db, company, metric="market_cap", value="9000",
        period=TODAY + timedelta(days=1) if future_field == "period" else TODAY,
        filed=TODAY + timedelta(days=1) if future_field == "filed" else None,
    )
    db.commit()
    assert select_canonical_cap_fact([later], today=TODAY) is None
    assert select_canonical_cap_fact([later], today=TODAY + timedelta(days=1)) is later
    assert refresh_derived_market_cap(db, company, today=TODAY)["market_cap"] == 1000
    cap = canonical_market_cap(db, company)
    assert cap is not None and cap["value"] == 1000 and cap["shares"] == 100
    read_only = canonical_cap_fact_readonly(db, company)
    assert read_only is not None and read_only.value == 1000
    assert later.is_reported and later.value == 9000


def test_earlier_reported_cap_remains_available_before_new_filing(db):
    from app.services.derived_market_cap_service import canonical_cap_fact_readonly, canonical_market_cap

    company = _company(db)
    prior = _dated_fact(db, company, metric="market_cap", value="1200",
                        period=TODAY - timedelta(days=1), filed=TODAY)
    _dated_fact(db, company, metric="market_cap", value="9000", period=TODAY,
                filed=TODAY + timedelta(days=1))
    db.commit()
    assert canonical_cap_fact_readonly(db, company) is prior
    cap = canonical_market_cap(db, company)
    assert cap is not None and cap["value"] == 1200 and not cap["derived"]
