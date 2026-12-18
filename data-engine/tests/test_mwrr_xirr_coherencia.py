"""MWRR/XIRR coherente entre Inicio, Cartera e Inteligencia.

Casos verificables a mano (ACT/365, flujos del inversor: aportación
salida -, retirada y NAV final entrada +):

- Aportación: -1.000, -1.000 al año, +2.310 a los dos años. Al 10 %:
  -1.000 - 1.000/1,1 + 2.310/1,21 = -1.000 - 909,09 + 1.909,09 = 0.
- Retirada: -1.000, +500 al año, +660 a los dos años. Al 10 %:
  -1.000 + 454,55 + 545,45 = 0. Con el signo de la retirada cambiado
  saldría otra cifra: el signo es parte del contrato.
- Dos raíces: -100, +230 al año, -132 a los dos años anula el VAN al
  10 % (-100 + 209,09 - 109,09) y al 20 % (-100 + 191,67 - 91,67):
  no hay UNA rentabilidad que publicar.
- Foto base solo-posiciones (500 sin caja) y foto final completa
  (1.050 con caja): el MWRR publicaba +110 % con rentabilidad real
  +5 %. Foto final con la caja antigua excluida (550, caja 500 fuera):
  publicaba -45 % con patrimonio 1.050.
- Flujo externo desconocido (None) tratado como cero: NAV 1.000 ->
  2.000 por una aportación sin registrar salía como MWRR +100 %.
- Ganancia del 2.000 % en un año (raíz 20,0): el titular la publicaba
  e Inteligencia decía «no converge» (intervalo canónico hasta
  +1.000 %).
"""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance, Company, Position, Transaction
from app.services.portfolio_intelligence_service import (
    PortfolioIntelligenceService,
    solve_xirr,
)
from app.services.portfolio_performance import performance_from_segment, xirr

BASE = date(2025, 1, 1)


def _row(days, nav, flow=0, meta=None):
    return SimpleNamespace(
        snapshot_date=BASE + timedelta(days=days),
        total_value_base=nav,
        net_external_flow_base=flow,
        base_currency="EUR",
        metadata_=meta or {},
    )


def test_mwrr_aportacion_a_mitad_de_tramo_exacto():
    # NAV 1.000 -> aporta 1.000 al año (NAV 2.000, retorno 0 %) ->
    # 2.310 a los dos años (+15,5 %). MWRR = 10 % exacto (arriba);
    # TWRR acumulado 15,5 %, anualizado sqrt(1,155)-1 = 7,47 %.
    segment = [_row(0, 1000), _row(365, 2000, flow=1000), _row(730, 2310)]
    result = performance_from_segment(segment, [0.0, 0.155])
    assert result["status"] == "ok"
    assert result["mwrr_xirr"] == pytest.approx(0.10, abs=1e-9)
    assert result["twrr_annualized"] == pytest.approx(1.155**0.5 - 1, abs=1e-12)
    assert result["timing_effect"] == pytest.approx(
        0.10 - (1.155**0.5 - 1), abs=1e-9
    )
    assert result["start_date"] == "2025-01-01"
    assert result["end_date"] == "2027-01-01"
    assert result["days"] == 730


def test_mwrr_retirada_es_entrada_del_inversor():
    # NAV 1.000 -> retira 500 al año (NAV 600; retorno del intervalo
    # (600+500)/1.000-1 = +10 %) -> 660 (+10 %). MWRR = TWRR = 10 %.
    segment = [_row(0, 1000), _row(365, 600, flow=-500), _row(730, 660)]
    result = performance_from_segment(segment, [0.10, 0.10])
    assert result["mwrr_xirr"] == pytest.approx(0.10, abs=1e-9)
    assert result["timing_effect"] == pytest.approx(0.0, abs=1e-9)
    assert result["net_external_flow_base"] == -500.0


def test_xirr_dos_raices_no_publica_ninguna():
    flows = [(BASE, -100.0), (BASE + timedelta(days=365), 230.0),
             (BASE + timedelta(days=730), -132.0)]
    assert xirr(flows) is None
    # La misma ausencia en Inteligencia, con su causa real.
    assert solve_xirr(flows) == (None, "multiple_roots")


def test_xirr_fuera_del_intervalo_canonico_no_publica():
    # -1.000 -> +21.000 en 365 días: raíz 20,0 (+2.000 %), fuera del
    # intervalo [-99,99 %, +1.000 %] compartido con Inteligencia.
    flows = [(BASE, -1000.0), (BASE + timedelta(days=365), 21000.0)]
    assert xirr(flows) is None
    assert solve_xirr(flows) == (None, "no_root")
    # Dentro del intervalo sí: -1.000 -> +6.000 es +500 % exacto.
    assert xirr([(BASE, -1000.0),
                 (BASE + timedelta(days=365), 6000.0)]) == pytest.approx(5.0, abs=1e-9)


def test_mwrr_foto_base_solo_posiciones_no_publica():
    segment = [
        _row(0, 500, meta={"positions_only": True}),
        _row(365, 1050),
    ]
    result = performance_from_segment(segment, [0.05])
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "foto_incompleta"


def test_mwrr_foto_final_sin_caja_antigua_no_publica():
    segment = [
        _row(0, 1000),
        _row(365, 550, meta={
            "cash_stale_forward": [
                {"cash_currency": "EUR", "valuation_date": "2025-01-01"}
            ],
            "missing_pricing": [
                {"cash_currency": "EUR", "valuation_date": "2025-01-01"}
            ],
        }),
    ]
    result = performance_from_segment(segment, [-0.45])
    assert result["mwrr_xirr"] is None
    # Motivo accionable: es la caja antigua (sincronizar/importar
    # extracto posterior), no un genérico foto_incompleta.
    assert result["reason"] == "caja_antigua"


def test_mwrr_caja_arrastrada_verificada_si_publica():
    # Caja antigua pero verificada sin movimientos y dentro del NAV:
    # -1.000 -> +1.100 en 365 días = +10 % exacto.
    segment = [
        _row(0, 1000),
        _row(365, 1100, meta={
            "cash_carried_forward": [
                {"cash_currency": "EUR", "valuation_date": "2025-12-20"}
            ],
        }),
    ]
    result = performance_from_segment(segment, [0.10])
    assert result["mwrr_xirr"] == pytest.approx(0.10, abs=1e-9)


def test_mwrr_flujo_desconocido_no_es_cero():
    segment = [_row(0, 1000), _row(365, 2000, flow=None)]
    result = performance_from_segment(segment, [0.0])
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "flujo_desconocido"


def test_mwrr_sin_solucion_perdida_total_y_nav_negativo():
    # Pérdida total: NAV final 0, la raíz sería -100 % (frontera no
    # publicable). NAV final negativo (margen): ningún flujo positivo.
    for end_nav in (0, -100):
        result = performance_from_segment(
            [_row(0, 1000), _row(365, end_nav)], [-1.0]
        )
        assert result["mwrr_xirr"] is None
        assert result["reason"] == "xirr_sin_raiz"


def test_mwrr_anualizacion_puerta_30_dias():
    corto = performance_from_segment([_row(0, 1000), _row(29, 1100)], [0.10])
    assert corto["mwrr_xirr"] is None
    assert corto["reason"] == "tramo_corto_sin_anualizar"
    # A 30 días exactos sí anualiza: 1,1^(365/30)-1 = +218,87 %.
    justo = performance_from_segment([_row(0, 1000), _row(30, 1100)], [0.10])
    assert justo["mwrr_xirr"] == pytest.approx(1.1 ** (365 / 30) - 1, abs=1e-9)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _freeze_today(monkeypatch):
    today = date.today()
    import app.services.portfolio_intelligence_service as pi_module

    monkeypatch.setattr(pi_module, "local_today", lambda: today)
    return today


def test_xirr_inteligencia_caja_antigua_tras_deposito_no_publica(db, monkeypatch):
    """Depósito 1.000 hace un año, foto de caja 500 de ese día (compra
    500, posición hoy 550) y depósito de 500 AYER que la foto de caja no
    contiene: el valor final mezclaba posiciones de hoy con caja de
    hace un año y el XIRR salía negativo con la cuenta en positivo."""
    from app.services.portfolio_fx_service import PortfolioFXService

    today = _freeze_today(monkeypatch)
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    portfolio = PortfolioFXService().ensure_portfolio(db)
    start = today - timedelta(days=365)
    db.add_all([
        Transaction(
            portfolio_id=portfolio.id, company_id=None, trade_date=start,
            action="deposit", quantity=Decimal("1"), price=Decimal("1000"),
            currency="EUR", external_id="mwrr-stale-dep-1",
        ),
        Transaction(
            portfolio_id=portfolio.id, company_id=None,
            trade_date=today - timedelta(days=1),
            action="deposit", quantity=Decimal("1"), price=Decimal("500"),
            currency="EUR", external_id="mwrr-stale-dep-2",
        ),
        CashBalance(currency="EUR", balance=Decimal("500"), as_of=start),
    ])
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("5"), market_price=Decimal("110"),
        market_value_base=Decimal("550"), currency="EUR", as_of=today,
    )
    db.add(position)
    db.commit()

    value, trace = PortfolioIntelligenceService()._xirr(db, [(position, company)])
    assert value is None
    assert trace["status"] == "incomplete_stale_cash_balance"


def test_xirr_inteligencia_tramo_corto_no_anualiza(db, monkeypatch):
    """Compra hace 10 días por 1.000, hoy vale 1.100: anualizar da
    +3.142 %; el MWRR titular ya lo suprimía por tramo corto."""
    from app.services.portfolio_fx_service import PortfolioFXService

    today = _freeze_today(monkeypatch)
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="EUR",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    portfolio = PortfolioFXService().ensure_portfolio(db)
    db.add(Transaction(
        portfolio_id=portfolio.id, company_id=company.id,
        trade_date=today - timedelta(days=10), action="buy",
        quantity=Decimal("10"), price=Decimal("100"), currency="EUR",
        external_id="mwrr-short-buy",
    ))
    position = Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("10"), market_price=Decimal("110"),
        market_value_base=Decimal("1100"), currency="EUR", as_of=today,
    )
    db.add(position)
    db.commit()

    value, trace = PortfolioIntelligenceService()._xirr(db, [(position, company)])
    assert value is None
    assert trace["status"] == "insufficient_period"
    assert trace["span_days"] == 10


def test_mwrr_posiciones_sin_valorar_motivo_propio():
    segment = [
        _row(0, 1000),
        _row(365, 900, meta={"missing_pricing": [{"company_id": 1}]}),
    ]
    result = performance_from_segment(segment, [-0.10])
    assert result["mwrr_xirr"] is None
    assert result["reason"] == "posiciones_sin_valorar"


def test_mwrr_motivo_ultima_foto_con_caja_antigua_no_es_tramo_corto():
    """La foto con caja antigua queda fuera del tramo continuo
    (daily_return=None): el motivo accionable es la caja, no un
    genérico «tramo corto» que no dice qué sincronizar."""
    from types import SimpleNamespace

    from app.services.tearsheet_service import latest_snapshot_blocker

    def snap(day, meta=None):
        return SimpleNamespace(
            snapshot_date=date(2026, 12, day), metadata_=meta or {})

    segment = [snap(10), snap(16)]
    stale = snap(17, {"cash_stale_forward": [
        {"cash_currency": "EUR", "valuation_date": "2026-12-11"}]})
    assert latest_snapshot_blocker([*segment, stale], segment) == "caja_antigua"
    unvalued = snap(17, {"missing_pricing": [{"company_id": 1}]})
    assert latest_snapshot_blocker(
        [*segment, unvalued], segment) == "posiciones_sin_valorar"
    ambiguous = snap(17, {"unexplained_cash_delta": True})
    assert latest_snapshot_blocker(
        [*segment, ambiguous], segment) == "flujos_ambiguos"
    # El tramo llega a la última foto: sin bloqueo posterior que declarar.
    assert latest_snapshot_blocker(segment, segment) is None
    assert latest_snapshot_blocker([], []) is None

def test_xirr_varias_raices_mismo_motivo_en_ambas_superficies(db, monkeypatch):
    from app.services.portfolio_fx_service import PortfolioFXService

    # Tres tasas exactas (10 %, 20 %, 30 %) al descontar estos flujos.
    today = _freeze_today(monkeypatch)
    d0 = today - timedelta(days=1095)
    portfolio = PortfolioFXService().ensure_portfolio(db)
    for offset, action, amount in [(0, "deposit", "100"), (365, "withdrawal", "360"),
                                   (730, "deposit", "431")]:
        db.add(Transaction(
            portfolio_id=portfolio.id, company_id=None, trade_date=d0 + timedelta(days=offset),
            action=action, quantity=Decimal("1"), price=Decimal(amount),
            currency="EUR", external_id=f"mwrr-three-roots-{offset}",
        ))
    db.add(CashBalance(currency="EUR", balance=Decimal("171.6"), as_of=today))
    db.commit()

    rate, trace = PortfolioIntelligenceService()._xirr(db, [], base_currency="EUR")
    assert rate is None
    assert trace["status"] == "multiple_xirr_roots"

    rows = [_row(0, 100), _row(365, 500, flow=-360), _row(730, 700, flow=431),
            _row(1095, 171.6)]
    headline = performance_from_segment(rows, [7.6, (700 - 431) / 500 - 1, 171.6 / 700 - 1])
    assert headline["mwrr_xirr"] is None
    assert headline["reason"] == "xirr_varias_raices"
    assert headline["twrr_cumulative"] is not None
