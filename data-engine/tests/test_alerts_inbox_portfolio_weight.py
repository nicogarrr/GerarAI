"""Orden determinista de la bandeja: severidad, ámbito, peso, fecha.

Dentro de cada banda de estado manda la severidad efectiva: una
crítica va delante de cualquier alta, también si la alta es de tu
mayor posición y la crítica de un valor que no tienes. A igual
severidad, tus posiciones y los avisos generales antes que los
valores fuera de cartera; después, peso descendente, recencia e id
como desempate total. Es el criterio declarado en la UI de /alerts.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import _portfolio_weights, alert_inbox
from app.models.entities import Base, Company, Position, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker):
    company = Company(ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                      company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    return company


def _alert(db, company, key, severity, *, hours_ago=1):
    db.add(ResearchAlert(
        company_id=company.id, alert_type="price_above", severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}", channels=["in_app"],
        status="open",
        last_triggered_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        metadata_={"source_url": f"https://example.com/{key}"},
    ))


def _position(db, company, value_base, *, quantity="10", hold=None):
    db.add(Position(
        company_id=company.id, quantity=Decimal(quantity),
        market_value=Decimal(value_base),
        market_value_base=Decimal(value_base),
        valuation_hold_reason=hold,
    ))


def test_inbox_criticas_primero_y_a_igual_severidad_manda_el_peso(db):
    grande = _company(db, "GRANDE")   # 75 % de las posiciones
    chica = _company(db, "CHICA")     # 25 %
    fuera = _company(db, "FUERA")     # sin posición
    _position(db, grande, "750")
    _position(db, chica, "250")
    # Crítica sin posición: va tras la crítica de tu posición pero
    # delante de cualquier alta propia, sin perder severidad ni
    # salir del contador.
    _alert(db, fuera, "fuera-crit", "critical", hours_ago=0)
    _alert(db, grande, "grande-alta", "high", hours_ago=2)
    _alert(db, chica, "chica-crit", "critical", hours_ago=3)
    # A igual severidad y ambas en cartera manda el peso, no la
    # recencia: la alta reciente de la posición chica (25 %) no encabeza
    # sobre la de la grande (75 %) contra lo declarado en la UI.
    _alert(db, chica, "chica-alta", "high", hours_ago=0)
    db.commit()

    page = alert_inbox(limit=15, offset=0, priority_only=True, db=db)

    assert [item.ticker for item in page.items] == [
        "CHICA", "FUERA", "GRANDE", "CHICA",
    ]
    weights = [item.metadata.get("portfolio_weight_pct") for item in page.items]
    assert weights == [25.0, None, 75.0, 25.0]
    # Contador intacto: la crítica ajena sigue contando en
    # campana/bandeja (2 críticas + 2 altas por revisar).
    assert page.open_count.open == 4
    assert page.open_count.critical == 2
    assert page.open_count.high == 2
    assert [item.severity for item in page.items] == [
        "critical", "critical", "high", "high",
    ]


def test_sin_posiciones_orden_anterior(db):
    a = _company(db, "AAA")
    b = _company(db, "BBB")
    _alert(db, a, "a-alta", "high", hours_ago=0)
    _alert(db, b, "b-crit", "critical", hours_ago=5)
    db.commit()

    page = alert_inbox(limit=15, offset=0, priority_only=True, db=db)

    assert [item.ticker for item in page.items] == ["BBB", "AAA"]
    assert all(
        "portfolio_weight_pct" not in item.metadata for item in page.items
    )


def test_peso_excluye_suspenso_y_cantidad_cero(db):
    viva = _company(db, "VIVA")
    suspenso = _company(db, "SUSP")
    cero = _company(db, "CERO")
    _position(db, viva, "100")
    _position(db, suspenso, "900", hold="split sin precio verificado")
    _position(db, cero, "900", quantity="0")
    db.commit()

    assert _portfolio_weights(db) == {viva.id: 100.0}


def _news(db, company, key, *, alert_type, direction, headline, hours_ago):
    db.add(ResearchAlert(
        company_id=company.id, alert_type=alert_type, severity="critical",
        title=f"Noticia sobre {company.ticker}: {headline}",
        message="m", fingerprint=f"fp-{key}", channels=["in_app"],
        status="open",
        last_triggered_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        metadata_={
            "source_url": f"https://example.com/{key}",
            "headline": headline,
            "impact_direction": direction,
        },
    ))


def _positive_noise(db, count=210):
    # Más positivas «críticas» recientes que filas de la muestra de
    # Inicio (200 con limit=1): sin ranking previo al corte la llenaban
    # y lo accionable de verdad nunca llegaba al triaje.
    for index in range(count):
        company = _company(db, f"POS{index}")
        _news(
            db, company, f"pos-{index}",
            alert_type="news_material_positive", direction="positive",
            headline=f"{company.ticker} supera las previsiones del trimestre",
            hours_ago=0,
        )


def test_muestra_inicio_positivas_no_expulsan_cartera(db):
    from app.api.routes.alerts import list_alerts

    _positive_noise(db)
    grande = _company(db, "GRANDE")
    _position(db, grande, "1000")
    _alert(db, grande, "grande-alta", "high", hours_ago=5)
    db.commit()

    items = list_alerts(limit=1, db=db)

    assert [item.ticker for item in items] == ["GRANDE"]
    assert items[0].metadata["portfolio_weight_pct"] == 100.0


def test_muestra_inicio_positiva_nunca_sobre_critica_adversa(db):
    from app.api.routes.alerts import list_alerts

    _positive_noise(db)
    adversa = _company(db, "ADVERSA")
    _news(
        db, adversa, "adversa",
        alert_type="tracked_news", direction="negative",
        headline="ADVERSA guidance cut, earnings miss below estimates",
        hours_ago=5,
    )
    db.commit()

    items = list_alerts(limit=1, db=db)

    assert [item.ticker for item in items] == ["ADVERSA"]
    assert items[0].severity == "critical"


def test_muestra_inicio_criticas_delante_de_alta_de_cartera(db):
    from app.api.routes.alerts import list_alerts

    # Más críticas adversas ajenas que filas de la muestra: con la
    # severidad primero en el ranking previo al corte, el head de la
    # muestra es una crítica, como el head de la bandeja; el alta de
    # tu posición no encabeza sobre ninguna crítica.
    for index in range(210):
        company = _company(db, f"AJENA{index}")
        _news(
            db, company, f"ajena-{index}",
            alert_type="tracked_news", direction="negative",
            headline=f"{company.ticker} guidance cut, earnings miss below estimates",
            hours_ago=0,
        )
    grande = _company(db, "GRANDE")
    _position(db, grande, "1000")
    _alert(db, grande, "grande-alta", "high", hours_ago=5)
    db.commit()

    items = list_alerts(limit=1, db=db)

    assert len(items) == 1
    assert items[0].ticker.startswith("AJENA")
    assert items[0].severity == "critical"
