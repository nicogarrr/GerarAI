"""Bloques nuevos de UserContext (W-G1): screener, noticias, insider,
ProPicks, paper-trading e impuestos detallados; y el ranking de «barato»
sobre watchlist + screener + ProPicks ponderado por insiders y avisos.

Base sembrada con los tickers reales de Nico (``tests/cerebro_seed.py``).
Las cifras esperadas están calculadas a mano en cada aserción.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    FundamentalModelVersion,
    MarketPrice,
    TaxReport,
    Tenant,
    ThesisVersion,
    WatchItem,
)
from app.services.personal_answer import detect_personal_intent, deterministic_lines
from app.services.review_alert_service import ReviewAlertService
from app.services.user_context import build_user_context
from tests.cerebro_seed import (
    NOW,
    TODAY,
    fake_dca_reader,
    seeded_session,
)


@pytest.fixture
def db():
    session = seeded_session()
    yield session
    session.close()


def _ctx(db, **kw):
    kw.setdefault("today", TODAY)
    kw.setdefault("now", NOW)
    kw.setdefault("dca_reader", fake_dca_reader)
    ctx = build_user_context(db, **kw)
    assert ctx is not None
    return ctx


def test_screener_con_margen_y_dca(db):
    ctx = _ctx(db)
    text = ctx.render()
    assert "Screener guardado (/screener)" in text
    assert "1 pantallas guardadas activas con 3 valores en total." in text
    assert "Pantalla «Valor»: 3 valores" in text
    # KKR: (160 − 120) / 160 = +25 %; HD solo llega por screener/ProPicks.
    assert "KKR (KKR & Co.), cierre 120,00 USD (24 oct 2026), valor justo 160,00 USD" in text
    kkr_line = next(line for line in ctx.blocks["screener"].lines if line.startswith("- KKR ("))
    assert "margen de seguridad +25,0 %" in kkr_line
    assert kkr_line.endswith(", pantalla «Valor».")
    rows = {row["ticker"]: row for row in ctx.blocks["screener"].rows}
    assert rows["HD"]["mos"] == pytest.approx((240 - 200) / 240)
    assert rows["HD"]["screen"] == "Valor"
    assert rows["UNH"]["fair_value"] is None  # sin tesis ni motor: sin margen


def test_noticias_recientes_sobre_cartera_y_watchlist(db):
    ctx = _ctx(db)
    text = ctx.render()
    assert "Noticias recientes (/research/news)" in text
    assert "2 noticias recientes sobre tu cartera y tu watchlist (últimos 14 días)." in text
    assert "KKR: KKR eleva su dividendo trimestral (Yahoo RSS, 25 oct 2026, impacto positivo, materialidad 70)." in text
    assert "POOL: Pool Corporation presenta resultados trimestrales (Google News RSS, 20 oct 2026, impacto neutro, materialidad 40)." in text
    rows = {row["ticker"]: row for row in ctx.blocks["noticias"].rows}
    assert rows["KKR"]["impact"] == "positive"


def test_insider_compras_y_ventas_en_mercado_abierto(db):
    ctx = _ctx(db)
    text = ctx.render()
    assert "Insiders (/insider)" in text
    assert "1 compras y 1 ventas en mercado abierto de insiders en los últimos 90 días (Form 4, SEC)." in text
    assert "POOL: John Smith (Chief Financial Officer) compró 500 acciones a 290,00 USD (145.000,00 USD en total) (22 oct 2026)." in text
    assert "AAPL: Jane Roe (Director) vendió 200 acciones a 250,00 USD (50.000,00 USD en total) (21 oct 2026)." in text
    rows = {row["ticker"]: row for row in ctx.blocks["insider"].rows}
    assert rows["POOL"]["buy"] is True
    assert rows["AAPL"]["buy"] is False


def test_propicks_ultima_pasada_con_margen(db):
    ctx = _ctx(db)
    text = ctx.render()
    assert "ProPicks (/propicks)" in text
    assert "Última pasada ProPicks (26 oct 2026): 2 de 100 valores superan el embudo (top 20)." in text
    assert "HD (Home Depot), cierre 200,00 USD (24 oct 2026), valor justo 240,00 USD" in text
    assert "margen de seguridad +16,7 %, sin nivel DCA evaluado, ProPicks #1 (puntuación 0,90)" in text
    rows = {row["ticker"]: row for row in ctx.blocks["propicks"].rows}
    assert rows["HD"]["rank"] == 1
    assert rows["HD"]["mos"] == pytest.approx((240 - 200) / 240)
    assert "AAPL" not in rows  # no superó el embudo: no es candidato


def test_paper_trading_abiertas_y_cerradas(db):
    ctx = _ctx(db)
    text = ctx.render()
    assert "Paper-trading (/paper-trading)" in text
    assert "1 abiertas y 1 cerradas (solo simulación: no es dinero real). Realizado: +100,00 USD." in text
    # KKR abierta: (120 − 115) × 10 = +50,00 USD no realizados.
    assert "KKR largo, horizonte largo plazo, convicción 80,0 %, entrada propuesta 110,00 USD, ejecutada a 115,00 USD (26 oct 2026), marca 120,00 USD (27 oct 2026), P&L no realizado +50,00 USD." in text
    rows = {row["ticker"]: row for row in ctx.blocks["paper"].rows}
    assert rows["KKR"]["unrealized_pnl"] == pytest.approx(50.0)


def test_fiscal_detalle_por_empresa(db):
    # Filas con la forma que produce compute_report: la capa de declaración
    # (_build_filing) lee «sales» y «missing_fx» de cada bloque; sin ellas el
    # informe persistido no se puede leer y el bloque degrada a «no se pudo».
    db.add(TaxReport(
        tenant_id=1, fiscal_year=2025, base_currency="EUR",
        summary={
            "base_currency": "EUR",
            "total_dividends_base": 100.0,
            "total_withholding_base": 15.0,
            "total_realized_gain_base": -50.0,
            "total_blocked_loss_base": 10.0,
            "net_taxable_base": 40.0,
        },
        dividends=[{
            "ticker": "BN", "currency": "USD", "dividends_native": 110.0, "dividends_base": 100.0,
            "withholding_native": 16.5, "withholding_base": 15.0, "missing_fx": False,
            "ambiguous_cash": False, "unattributed": False, "payments": [], "special_payments": 0,
        }],
        realized=[{
            "ticker": "UBER", "currency": "USD", "proceeds_native": 1000.0, "cost_native": 1050.0,
            "gain_native": -50.0, "gain_base": -50.0, "blocked_loss_native": 10.0,
            "blocked_loss_base": 10.0, "missing_fx": False, "wash_sale_window_open": True,
            "sale_count": 1, "over_sell_count": 0, "over_sell": False, "cost_unknown": False,
            "cancelled_lot": False, "sales": [],
        }],
        misc=[],
    ))
    db.commit()
    text = _ctx(db, sections=["fiscal"], fiscal_year=2025).render()
    assert "Ejercicio 2025" in text
    assert "Dividendos por empresa: BN 100,00 EUR (retenido 15,00 EUR)." in text
    assert "Ventas realizadas por empresa: UBER -50,00 EUR (pérdida bloqueada 10,00 EUR) (ventana de recompra abierta)." in text


def test_barato_ordena_por_margen_ajustado_y_cubre_screener_y_propicks(db):
    intent = detect_personal_intent("¿qué está barato de mi watchlist?")
    assert intent is not None and intent.kind == "barato"
    assert "screener" in intent.sections and "propicks" in intent.sections
    assert "insider" in intent.sections and "noticias" in intent.sections
    lines = deterministic_lines(intent, _ctx(db, sections=intent.sections), db)
    text = "\n".join(lines)
    # POOL y KKR empatan en margen (+25,0 %): la compra de insiders de POOL
    # (+5 pp) la pone primera, y el ajuste se muestra junto al margen.
    pool = next(i for i, line in enumerate(lines) if line.startswith("- POOL:"))
    kkr = next(i for i, line in enumerate(lines) if line.startswith("- KKR:"))
    assert pool < kkr
    assert "POOL: +25,0 % (ajustado +30,0 %: compras de insiders +5,0 pp)" in lines[pool]
    assert "KKR: +25,0 %" in lines[kkr]
    # HD no está en la watchlist: llega por screener y ProPicks, con su fuente.
    hd = next(i for i, line in enumerate(lines) if line.startswith("- HD:"))
    assert "HD: +16,7 %" in lines[hd] and "(screener «Valor», ProPicks #1)" in lines[hd]
    assert "Ventas de insiders en los últimos 90 días: AAPL." in lines


def test_barato_penaliza_aviso_abierto(db):
    kkr = db.scalar(select(Company).where(Company.ticker == "KKR"))
    # El aviso se emite por el camino REAL (ReviewAlertService.emit_alert, el
    # mismo que usan reglas de precio, DCA, insiders y resultados), no con una
    # fila ResearchAlert montada a mano: la asociacion aviso -> ticker es la
    # company_id valida que escriben los productores de verdad.
    alert = ReviewAlertService().emit_alert(
        db,
        company_id=kkr.id,
        alert_type="price",
        severity="high",
        title="KKR cae un 8 % en una sesión",
        message="m",
        fingerprint_parts=["price", "KKR", "test-wg1"],
        channels=["in_app"],
    )
    assert alert.status == "open" and alert.company_id == kkr.id
    db.commit()
    intent = detect_personal_intent("¿qué está barato?")
    assert intent is not None and intent.kind == "barato"
    lines = deterministic_lines(intent, _ctx(db, sections=intent.sections), db)
    # El bloque «avisos» tambien pinta una linea "- KKR: ..." (la del aviso);
    # la del ranking de baratos es la que lleva el margen ("- KKR: +...").
    kkr_line = next(line for line in lines if line.startswith("- KKR: +"))
    assert "KKR: +25,0 % (ajustado +20,0 %: aviso abierto −5,0 pp)" in kkr_line
    pool = next(i for i, line in enumerate(lines) if line.startswith("- POOL:"))
    kkr_i = next(i for i, line in enumerate(lines) if line.startswith("- KKR: +"))
    assert pool < kkr_i


def test_barato_mos_cero_queda_fuera(db):
    """Frontera mos == 0: NO es «barato» (el margen tiene que ser > 0).

    ZERO cotiza exactamente a su valor justo (precio 100 = valor 100):
    (V - P) / V == 0.0. Un mutante `< 0` en el filtro la colaria en la
    lista de baratos; aqui debe quedar fuera y aparecer solo en el grupo
    de «por encima de su valor justo» (mos <= 0).
    """
    zero = Company(
        ticker="ZERO", name="Zero Margin Co", exchange="NYSE", currency="USD", sector="X",
        industry="x", company_type="standard", valuation_model="standard_dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(zero)
    db.flush()
    db.add(MarketPrice(company_id=zero.id, date=date(2026, 10, 24), close=Decimal("100")))
    db.add(ThesisVersion(
        tenant_id=1, company_id=zero.id, version=2, status="published",
        thesis_markdown="#", executive_summary="Resumen", rating="hold",
        expected_value=Decimal("100"), hypothesis="Tesis de ZERO",
        invalidation_criteria=[], created_at=NOW, updated_at=NOW,
    ))
    db.add(FundamentalModelVersion(
        tenant_id=1, company_id=zero.id, version=1, engine_version="test",
        algorithm_version="test", framework_key="dcf", horizon_years=10, status="ok",
        publishable=True, input_fingerprint="cerebro-ZERO", forecast_fingerprint="forecast",
        market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
    ))
    db.add(WatchItem(tenant_id=1, symbol="ZERO", company="Zero Margin Co"))
    db.commit()
    intent = detect_personal_intent("¿qué está barato?")
    lines = deterministic_lines(intent, _ctx(db, sections=intent.sections), db)
    assert not any(line.startswith("- ZERO:") for line in lines), "mos == 0 no es margen positivo"
    pricey = next(line for line in lines if line.startswith("Por encima de su valor justo:"))
    assert "ZERO" in pricey


def test_bloques_nuevos_no_fugan_otro_tenant(db):
    # El tenant 2 ve SU posición SECRET (es suya); lo que no debe ver es nada
    # del tenant 1: ni sus pantallas, ni sus noticias, ni sus insiders, ni
    # sus ProPicks, ni su paper, ni sus empresas.
    db.info["tenant_id"] = 2
    text = _ctx(db).render()
    assert "SECRET (Secret Co)" in text
    for leak in ("ASTS", "POOL", "KKR", "Home Depot", "John Smith", "«Valor»"):
        assert leak not in text
    assert "Sin pantallas guardadas activas." in text
    assert "Sin pasadas de ProPicks guardadas." in text
    assert "Sin operaciones de paper-trading." in text


def test_bloques_nuevos_sin_datos_degradan_limpio():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    empty = Session(engine)
    empty.add(Tenant(id=1, external_id="nico"))
    empty.commit()
    empty.info["tenant_id"] = 1
    ctx = build_user_context(
        empty,
        sections=("screener", "noticias", "insider", "propicks", "paper"),
        today=TODAY, now=NOW, dca_reader=fake_dca_reader,
    )
    assert ctx is not None
    text = ctx.render()
    assert "Sin pantallas guardadas activas." in text
    assert "Sin empresas seguidas: no hay noticias que mostrar." in text
    assert "Sin empresas seguidas: no hay insiders que mostrar." in text
    assert "Sin pasadas de ProPicks guardadas." in text
    assert "Sin operaciones de paper-trading." in text
    empty.close()


def _ctx_con_plan(allocations):
    from app.models.entities import InvestmentPlan

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.add(Tenant(external_id="plan-alloc", name="plan-alloc", metadata_={}))
    session.commit()
    tenant = session.scalar(select(Tenant))
    session.info["tenant_id"] = tenant.id
    session.add(
        InvestmentPlan(
            monthly_contribution=Decimal("300"),
            monthly_contribution_currency="EUR",
            start_date=date(2026, 1, 1),
            horizon_years=20,
            target_allocations=allocations,
        )
    )
    session.commit()
    ctx = build_user_context(session, sections=["plan"], today=TODAY, now=NOW)
    assert ctx is not None
    text = ctx.render()
    session.close()
    return text


def test_plan_asignacion_objetivo_con_forma_canonica_de_la_api():
    """La API guarda {kind, label, target_pct} (PlanTarget.model_dump): el
    bloque de plan no puede renderizar «?» con la forma que de verdad se
    persiste (antes leía ticker/weight, claves que la API nunca escribe)."""
    text = _ctx_con_plan([
        {"kind": "ticker", "label": "POOL", "target_pct": 50},
        {"kind": "ticker", "label": "UBER", "target_pct": 50},
    ])
    assert "Asignación objetivo: POOL 50,0 %; UBER 50,0 %" in text
    assert "?" not in text.split("Asignación objetivo:")[1].split(".")[0]


@pytest.mark.parametrize(
    "target_pct, expected",
    [(0, "0,0 %"), (0.5, "0,5 %"), (1, "1,0 %"), (100, "100,0 %")],
)
def test_plan_asignacion_canonica_es_siempre_porcentaje_0_100(target_pct, expected):
    """target_pct es porcentaje 0-100 por contrato (PlanTarget ge=0, le=100):
    sin la heurística legacy, 0,5 rinde 0,5 % (no 50 %) y 1 rinde 1 % (no 100 %)."""
    text = _ctx_con_plan([{"kind": "ticker", "label": "POOL", "target_pct": target_pct}])
    assert f"Asignación objetivo: POOL {expected}" in text


def test_plan_asignacion_legacy_fraccion_o_porcentaje_sin_cambio():
    """Control legacy: los planes escritos antes del contrato canónico podían
    guardar el peso como fracción (0,5) o porcentaje (50); ambos rinden 50 %."""
    text = _ctx_con_plan([
        {"ticker": "POOL", "weight": 0.5},
        {"ticker": "UBER", "weight": 50},
    ])
    assert "Asignación objetivo: POOL 50,0 %; UBER 50,0 %" in text
