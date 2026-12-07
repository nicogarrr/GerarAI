"""Aviso agregado de nuevas coincidencias de un screener guardado.

Cubre el contrato de la fase 1 (un aviso por screener y dia, no uno por
empresa):

- Solo avisa en PRIMERA entrada: la permanencia no genera aviso nuevo y la
  re-entrada tras salir si.
- Cooldown por pantalla+dia: dos refrescos el mismo dia con empresas
  distintas acumulan tickers en EL MISMO aviso y Telegram no reenvia.
- Con avisos apagados en el screener no hay aviso.
- Un canal roto no pierde el aviso in-app ni tumba el refresco (el caso
  refresh esta en test_market_refresh_orquestacion_bordes.py).

Los dobles son solo el envio de Telegram (sin red) y nada mas: el resto del
camino (run_saved real, emit_alert real, dispatch real) se ejercita entero
con SQLite.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    AlertDelivery,
    CalculatedMetric,
    Company,
    FinancialFact,
    ResearchAlert,
    SavedScreen,
    Tenant,
)
from app.services import screener_alert_copy
from app.services.screener_alerts import ALERT_TYPE, notify_new_matches

AS_OF = date(2026, 12, 7)


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant = Tenant(external_id="screen-alert-test", name="Screen alert test")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        session.info["user_id"] = "user-test"
        yield session
    engine.dispose()


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Co",
        exchange="TEST",
        currency="USD",
        sector="Test",
        industry="Test",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _metric(db: Session, company: Company, metric: str, value: str) -> None:
    db.add(
        CalculatedMetric(
            company_id=company.id,
            metric=metric,
            value=Decimal(value),
            unit="decimal",
            period="FY2025",
            fiscal_year=2025,
            status="ok",
            definition_version="test-v1",
            formula=metric,
            source_fact_ids=[],
            calculation_trace={},
            confidence=Decimal("0.9"),
        )
    )


def _fact(db: Session, company: Company, metric: str, value: str, year: int) -> None:
    db.add(
        FinancialFact(
            company_id=company.id,
            metric=metric,
            value=Decimal(value),
            unit="USD" if metric == "free_cash_flow" else "shares",
            period=f"FY{year}",
            fiscal_year=year,
            fiscal_quarter="FY",
            source_type="sec_filing",
            confidence=Decimal("0.95"),
        )
    )


def _screen(db: Session, *, alerts_enabled: bool = True) -> SavedScreen:
    """Screener probado en test_screener_service: ROIC spread + FCF cagr."""
    from app.services.screener_service import CustomMetricService, ScreenerService

    CustomMetricService().create(
        db,
        metric_key="roic_spread",
        name="ROIC spread",
        formula="roic - wacc",
        unit="decimal",
        description="ROIC less WACC",
    )
    criteria = [
        {"left": "roic_spread", "operator": ">", "right": "0.05"},
        {"left": "fcf_per_share_cagr", "operator": ">", "right": "0.08"},
        {"left": "shares_cagr", "operator": "<", "right": "0.02"},
        {"left": "net_debt_to_ebitda", "operator": "<", "right": "2"},
    ]
    return ScreenerService().create_screen(
        db,
        name="Quality compounders",
        description="Evidence-aware compounder screen",
        criteria=criteria,
        ranking_formula="roic_spread + fcf_per_share_cagr",
        ranking_direction="desc",
        alerts_enabled=alerts_enabled,
    )


def _matching_company(db: Session, ticker: str) -> Company:
    company = _company(db, ticker)
    _metric(db, company, "roic", "0.18")
    _metric(db, company, "wacc", "0.08")
    _metric(db, company, "net_debt_to_ebitda", "1.2")
    for first_fcf, last_fcf in (("10", "20"),):
        _fact(db, company, "free_cash_flow", first_fcf, 2020)
        _fact(db, company, "free_cash_flow", last_fcf, 2025)
        _fact(db, company, "shares_diluted", "10", 2020)
        _fact(db, company, "shares_diluted", "10", 2025)
    db.commit()
    return company


def _set_roic(db: Session, company: Company, value: str) -> None:
    row = db.scalar(
        select(CalculatedMetric).where(
            CalculatedMetric.company_id == company.id,
            CalculatedMetric.metric == "roic",
        )
    )
    assert row is not None
    row.value = Decimal(value)
    db.commit()


def _alerts(db: Session) -> list[ResearchAlert]:
    return db.scalars(
        select(ResearchAlert).where(ResearchAlert.alert_type == ALERT_TYPE)
    ).all()


def _run_and_notify(db: Session, screen: SavedScreen) -> list[int]:
    from app.services.screener_service import ScreenerService

    result = ScreenerService().run_saved(db, screen)
    new_ids = result["new_match_company_ids"]
    if new_ids:
        notify_new_matches(db, screen, new_ids, as_of=AS_OF)
    return new_ids


# --- Copy -------------------------------------------------------------------


def test_copy_nombra_una_empresa_y_cuenta_varias():
    one = {"screen_name": "Calidad", "tickers": ["ACME"], "total_new": 1}
    many = {"screen_name": "Calidad", "tickers": ["ACME", "BETA"], "total_new": 2}
    assert screener_alert_copy.title(one) == "ACME ha entrado en tu screener Calidad"
    assert screener_alert_copy.title(many) == "2 empresas han entrado en tu screener Calidad"
    assert "ACME" in screener_alert_copy.message_text(one)
    assert "BETA" in screener_alert_copy.message_text(many)
    assert screener_alert_copy.title(one, "en") == "ACME entered your screen Calidad"
    assert screener_alert_copy.title(many, "en") == "2 companies entered your screen Calidad"


def test_copy_resume_el_resto_a_partir_de_diez():
    screen = {
        "screen_name": "Amplio",
        "tickers": [f"T{i:02d}" for i in range(12)],
        "total_new": 12,
    }
    lines = screener_alert_copy.listed_lines(screen)
    assert lines[-1] == "y 2 más"
    assert len(lines) == 11
    assert "T11" not in screener_alert_copy.message_text(screen)
    email = screener_alert_copy.email_content(screen)
    assert email.subject == "12 empresas han entrado en tu screener Amplio"
    assert "y 2 más" in email.text


# --- Primera entrada / permanencia / re-entrada ------------------------------


def test_primera_entrada_crea_un_aviso_agregado(db: Session):
    company = _matching_company(db, "CMPD")
    screen = _screen(db)

    assert _run_and_notify(db, screen) == [company.id]

    alerts = _alerts(db)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.title == "CMPD ha entrado en tu screener Quality compounders"
    assert "CMPD" in alert.message
    assert alert.company_id is None  # agregado: varias empresas, ninguna duena
    assert alert.metadata_["screen"]["saved_screen_id"] == screen.id
    assert alert.metadata_["screen"]["company_ids"] == [company.id]
    assert alert.metadata_["screen"]["tickers"] == ["CMPD"]
    assert alert.metadata_["screen"]["date"] == AS_OF.isoformat()
    # In-app entregado sin salir a ningun canal externo.
    delivery = db.scalar(
        select(AlertDelivery).where(
            AlertDelivery.alert_id == alert.id, AlertDelivery.channel == "in_app"
        )
    )
    assert delivery is not None and delivery.status == "delivered"


def test_permanencia_no_genera_otro_aviso(db: Session):
    company = _matching_company(db, "CMPD")
    screen = _screen(db)

    assert _run_and_notify(db, screen) == [company.id]
    assert _run_and_notify(db, screen) == []

    assert len(_alerts(db)) == 1


def test_reentrada_tras_salir_avisa_de_nuevo(db: Session):
    company = _matching_company(db, "CMPD")
    screen = _screen(db)

    assert _run_and_notify(db, screen) == [company.id]
    _set_roic(db, company, "0.10")  # roic_spread 0.02: deja de coincidir
    assert _run_and_notify(db, screen) == []
    _set_roic(db, company, "0.18")  # vuelve a coincidir
    assert _run_and_notify(db, screen) == [company.id]

    # Mismo dia, mismo screener: el aviso se actualiza, no se duplica.
    alerts = _alerts(db)
    assert len(alerts) == 1
    assert alerts[0].metadata_["screen"]["tickers"] == ["CMPD"]


# --- Cooldown por pantalla+dia ----------------------------------------------


def test_mismo_dia_dos_empresas_acumulan_en_un_solo_aviso(db: Session, monkeypatch):
    from app.services.notification_service import NotificationService

    telegram_calls: list[dict] = []

    def _fake_telegram(self, settings, payload):
        telegram_calls.append(payload)
        return {"status": "delivered", "attempted_at": "2026-12-07T00:00:00+00:00", "error": None}

    monkeypatch.setattr(
        "app.services.outbound_alerts.subscription_for",
        lambda db, alert, _cache=None: SimpleNamespace(chat_id="123"),
    )
    monkeypatch.setattr(NotificationService, "_dispatch_telegram", _fake_telegram)

    first = _matching_company(db, "AAAA")
    screen = _screen(db)
    assert _run_and_notify(db, screen) == [first.id]
    second = _matching_company(db, "BBBB")
    assert _run_and_notify(db, screen) == [second.id]

    alerts = _alerts(db)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.title == "2 empresas han entrado en tu screener Quality compounders"
    assert alert.metadata_["screen"]["tickers"] == ["AAAA", "BBBB"]
    assert alert.metadata_["screen"]["total_new"] == 2
    # Telegram se envio una sola vez (el segundo despacho reclama un canal ya
    # entregado y no reenvia); el texto que salio era el del primer aviso.
    assert len(telegram_calls) == 1
    assert telegram_calls[0]["type"] == "screen_new_matches"
    assert "AAAA" in telegram_calls[0]["title"]
    deliveries = db.scalars(
        select(AlertDelivery).where(
            AlertDelivery.alert_id == alert.id, AlertDelivery.channel == "telegram"
        )
    ).all()
    assert len(deliveries) == 1
    assert deliveries[0].status == "delivered"


def test_otro_dia_otro_aviso(db: Session):
    company = _matching_company(db, "CMPD")
    screen = _screen(db)

    notify_new_matches(db, screen, [company.id], as_of=date(2026, 12, 7))
    # Re-entrada al dia siguiente: la huella cambia con la fecha.
    _set_roic(db, company, "0.10")
    from app.services.screener_service import ScreenerService

    ScreenerService().run_saved(db, screen)
    _set_roic(db, company, "0.18")
    result = ScreenerService().run_saved(db, screen)
    notify_new_matches(db, screen, result["new_match_company_ids"], as_of=date(2026, 12, 8))

    alerts = _alerts(db)
    assert len(alerts) == 2
    assert {a.metadata_["screen"]["date"] for a in alerts} == {
        "2026-12-07",
        "2026-12-08",
    }


# --- Interruptor y robustez ---------------------------------------------------


def test_screener_con_avisos_apagados_no_avisa(db: Session):
    company = _matching_company(db, "CMPD")
    screen = _screen(db, alerts_enabled=False)

    assert notify_new_matches(db, screen, [company.id], as_of=AS_OF) is None
    assert _alerts(db) == []


def test_sin_entradas_nuevas_no_avisa(db: Session):
    screen = _screen(db)
    assert notify_new_matches(db, screen, [], as_of=AS_OF) is None
    assert _alerts(db) == []


def test_ids_sin_empresa_no_avisan(db: Session):
    screen = _screen(db)
    assert notify_new_matches(db, screen, [424242], as_of=AS_OF) is None
    assert _alerts(db) == []


def test_fallo_del_despacho_no_pierde_el_aviso_in_app(db: Session, monkeypatch):
    from app.services.notification_service import NotificationService

    company = _matching_company(db, "CMPD")
    screen = _screen(db)

    def _boom(self, db, alert):  # noqa: ARG001
        raise RuntimeError("Telegram caido")

    monkeypatch.setattr(NotificationService, "dispatch", _boom)

    alert = notify_new_matches(db, screen, [company.id], as_of=AS_OF)

    assert alert is not None
    persisted = db.scalar(
        select(ResearchAlert).where(ResearchAlert.id == alert.id)
    )
    assert persisted is not None
    assert persisted.title == "CMPD ha entrado en tu screener Quality compounders"
