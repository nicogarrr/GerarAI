"""Base sembrada con la cartera y la watchlist reales de Nico (tests del Cerebro).

Cifras de prueba redondas y calculadas a mano en cada test: no son precios
reales. Cartera (tenant 1, base EUR): ASTS, BN, RKLB, UBER, ONDS, BABA, KRKNF.
Watchlist: CGEO.L, CPT, KKR, POOL, CB, UNH, HIMS, RXRX, NAUT, ABCL, IBRX, AAPL.
El tenant 2 guarda una posición «SECRET» que nunca debe aparecer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    AlertRule,
    Base,
    Company,
    DecisionJournalEntry,
    FundamentalModelVersion,
    InsiderFiling,
    InsiderTransaction,
    InvestmentPlan,
    MarketPrice,
    NewsEvent,
    Portfolio,
    Position,
    ProPickCandidate,
    ProPickRun,
    ResearchAlert,
    SavedScreen,
    SavedScreenMatch,
    Tenant,
    ThesisVersion,
    WatchItem,
)
from app.models.paper_trading import PaperTrade

TODAY = date(2026, 10, 27)
NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
PORTFOLIO = ["ASTS", "BN", "RKLB", "UBER", "ONDS", "BABA", "KRKNF"]
WATCHLIST = ["CGEO.L", "CPT", "KKR", "POOL", "CB", "UNH", "HIMS", "RXRX", "NAUT", "ABCL", "IBRX", "AAPL"]

# ticker: (nombre, bolsa, divisa, sector)
COMPANIES = {
    "ASTS": ("AST SpaceMobile", "NASDAQ", "USD", "Communication Services"),
    "BN": ("Brookfield Corporation", "NYSE", "USD", "Financials"),
    "RKLB": ("Rocket Lab", "NASDAQ", "USD", "Industrials"),
    "UBER": ("Uber Technologies", "NYSE", "USD", "Industrials"),
    "ONDS": ("Ondas Holdings", "NASDAQ", "USD", "Information Technology"),
    "BABA": ("Alibaba Group", "NYSE", "USD", "Consumer Discretionary"),
    "KRKNF": ("Kraken Robotics", "OTC", "USD", "Industrials"),
    "CGEO.L": ("Georgia Capital", "LSE", "GBP", "Financials"),
    "CPT": ("Camden Property Trust", "NYSE", "USD", "Real Estate"),
    "KKR": ("KKR & Co.", "NYSE", "USD", "Financials"),
    "POOL": ("Pool Corporation", "NASDAQ", "USD", "Consumer Discretionary"),
    "CB": ("Chubb", "NYSE", "USD", "Financials"),
    "UNH": ("UnitedHealth Group", "NYSE", "USD", "Health Care"),
    "HIMS": ("Hims & Hers Health", "NYSE", "USD", "Health Care"),
    "RXRX": ("Recursion Pharmaceuticals", "NASDAQ", "USD", "Health Care"),
    "NAUT": ("Nautilus Biotechnology", "NASDAQ", "USD", "Health Care"),
    "ABCL": ("AbCellera Biologics", "NASDAQ", "USD", "Health Care"),
    # IBRX se deja SIN ficha a propósito: «aún sin ficha en GerarAI».
    "AAPL": ("Apple", "NASDAQ", "USD", "Information Technology"),
    # HD no está en la watchlist ni en la cartera: solo llega por screener y
    # ProPicks, para probar que «qué está barato» mira más allá de la watchlist.
    "HD": ("Home Depot", "NYSE", "USD", "Consumer Discretionary"),
}

# ticker: (cantidad, valor EUR, coste EUR, precio USD)
POSITIONS = {
    "ASTS": ("100", "4000", "2500", "46.00"),
    "BN": ("50", "2500", "2000", "57.50"),
    "RKLB": ("80", "1500", "1000", "21.50"),
    "UBER": ("20", "1200", "1300", "69.00"),
    "ONDS": ("300", "400", "600", "1.55"),
    "BABA": ("10", "300", "400", "34.50"),
    "KRKNF": ("100", "100", "50", "1.15"),
}
TOTAL_EUR = 10000.0

# Watchlist: último cierre y tesis publicada (valor esperado).
CLOSES = {"KKR": "120", "POOL": "300", "AAPL": "260", "CB": "280", "CGEO.L": "4200", "UNH": "320", "HD": "200"}
THESES = {
    # ticker: (valor esperado, criterios de invalidación)
    "KKR": ("160", ["Las comisiones recurrentes caen por debajo del 60 % de los ingresos"]),
    "POOL": ("400", ["El margen bruto baja del 28 % dos trimestres seguidos"]),
    "AAPL": ("200", ["Los servicios dejan de crecer a doble dígito"]),
    # Precio en peniques (GBX) contra valor en GBP: margen NO calculable.
    "CGEO.L": ("42.55", ["El descuento sobre NAV se cierra sin recompras"]),
    "ASTS": ("60", ["Retraso de más de 12 meses en el despliegue de satélites BlueBird"]),
    # HD: (240 − 200) / 240 = +16,7 %; solo en screener y ProPicks.
    "HD": ("240", ["Las ventas comparables caen dos trimestres seguidos"]),
}


@dataclass
class FakeDcaReading:
    symbol: str
    level: int
    label: str
    status: str = "confirmed"
    signal_date: date = date(2026, 10, 1)


DCA_LEVELS = {
    "POOL": FakeDcaReading("POOL", 4, "4X DCA"),
    "UNH": FakeDcaReading("UNH", 3, "3X DCA"),
    "KKR": FakeDcaReading("KKR", 2, "2X DCA"),
    "AAPL": FakeDcaReading("AAPL", -1, "RECORTE LIGERO"),
    "ASTS": FakeDcaReading("ASTS", -2, "RECORTE FUERTE"),
    "UBER": FakeDcaReading("UBER", 1, "1X DCA"),
}


def fake_dca_reader(db, tenant, symbols):  # noqa: ARG001 - firma de DcaReader
    return {s: r for s, r in DCA_LEVELS.items() if s in symbols}


def no_dca_engine(db, tenant, symbols):  # noqa: ARG001 - motor DCA ausente
    return None


def seeded_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add_all([Tenant(id=1, external_id="nico"), Tenant(id=2, external_id="otro")])
    db.flush()
    companies: dict[str, Company] = {}
    for ticker, (name, exchange, currency, sector) in {**COMPANIES, "SECRET": ("Secret Co", "NYSE", "USD", "X")}.items():
        comp = Company(
            ticker=ticker, name=name, exchange=exchange, currency=currency, sector=sector,
            industry="x", company_type="standard", valuation_model="standard_dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        db.add(comp)
        companies[ticker] = comp
    db.flush()
    portfolio = Portfolio(tenant_id=1, name="Main", base_currency="EUR", is_default=True)
    db.add(portfolio)
    db.flush()
    for ticker, (qty, value, cost, price) in POSITIONS.items():
        db.add(Position(
            tenant_id=1, portfolio_id=portfolio.id, company_id=companies[ticker].id,
            quantity=Decimal(qty), average_cost=Decimal(cost) / Decimal(qty), market_price=Decimal(price),
            market_value=Decimal(value), market_value_base=Decimal(value), cost_basis_base=Decimal(cost),
            unrealized_pnl_base=Decimal(value) - Decimal(cost), currency="USD", base_currency="EUR",
            as_of=TODAY,
        ))
    db.add(Position(
        tenant_id=2, company_id=companies["SECRET"].id, quantity=Decimal("9"), average_cost=Decimal("1"),
        market_value=Decimal("99999"), market_value_base=Decimal("99999"), base_currency="EUR", as_of=TODAY,
    ))
    db.add(WatchItem(tenant_id=2, symbol="SECRET"))
    for symbol in WATCHLIST:
        db.add(WatchItem(tenant_id=1, symbol=symbol, company=COMPANIES.get(symbol, (None,))[0]))
    for ticker, close in CLOSES.items():
        db.add(MarketPrice(company_id=companies[ticker].id, date=date(2026, 10, 24), close=Decimal(close)))
        db.add(MarketPrice(company_id=companies[ticker].id, date=date(2026, 9, 1), close=Decimal("1")))
    for ticker, (expected, criteria) in THESES.items():
        db.add(ThesisVersion(
            tenant_id=1, company_id=companies[ticker].id, version=2, status="published",
            thesis_markdown="#", executive_summary="Resumen", rating="buy",
            expected_value=Decimal(expected), hypothesis=f"Tesis de {ticker}",
            invalidation_criteria=criteria, created_at=NOW, updated_at=NOW,
        ))
        # Tesis publicada: su valor justo solo cuenta con un modelo publicable
        # vigente del mismo tenant (puerta de publicación, fail-closed).
        db.add(FundamentalModelVersion(
            tenant_id=1, company_id=companies[ticker].id, version=1, engine_version="test",
            algorithm_version="test", framework_key="dcf", horizon_years=10, status="ok",
            publishable=True, input_fingerprint=f"cerebro-{ticker}", forecast_fingerprint="forecast",
            market_snapshot_fingerprint="market", valuation_snapshot_fingerprint="valuation",
        ))
    db.add(ResearchAlert(
        tenant_id=1, company_id=companies["ONDS"].id, severity="high", status="open",
        alert_type="price", title="ONDS cae un 12 % en una sesión", message="m", fingerprint="f1",
        created_at=NOW, last_triggered_at=NOW,
    ))
    db.add(AlertRule(
        tenant_id=1, company_id=companies["UBER"].id, name="UBER bajo 60", rule_type="price_below",
        condition={"price": 60}, target={},
    ))
    db.add(DecisionJournalEntry(
        tenant_id=1, company_id=companies["BN"].id, decision_date=date(2026, 10, 2), decision="buy",
        rationale="Descuento sobre el valor de los activos de Brookfield", what_must_be_true=["NAV crece"],
        price=Decimal("55"), status="open",
    ))
    db.add(InvestmentPlan(
        tenant_id=1, portfolio_id=portfolio.id, monthly_contribution=Decimal("300"),
        monthly_contribution_currency="EUR", start_date=date(2026, 1, 1), horizon_years=20,
        target_allocations=[{"ticker": "POOL", "weight": 50}, {"ticker": "UBER", "weight": 50}],
    ))
    # Bloques nuevos (W-G1): screener, noticias, insiders, ProPicks, paper.
    # POOL y KKR empatan en margen (+25,0 %): la compra de insiders de POOL
    # (+5 pp) es lo que desempatará el ranking de «qué está barato».
    screen = SavedScreen(
        tenant_id=1, name="Valor", description="Margen de seguridad positivo",
        criteria=[{"metric": "margin_of_safety", "op": ">", "value": 0.1}],
        ranking_formula="margin_of_safety", ranking_direction="desc",
        alerts_enabled=True, active=True, last_run_at=NOW,
    )
    db.add(screen)
    db.flush()
    for ticker in ("KKR", "UNH", "HD"):
        db.add(SavedScreenMatch(
            tenant_id=1, saved_screen_id=screen.id, company_id=companies[ticker].id,
            first_matched_at=NOW, last_matched_at=NOW, active=True, result={"matched": True},
        ))
    db.add(NewsEvent(
        tenant_id=1, company_id=companies["KKR"].id,
        date=datetime(2026, 10, 25, 10, 0, tzinfo=UTC),
        title="KKR eleva su dividendo trimestral", source="Yahoo RSS",
        url="https://example.com/kkr-dividendo", summary="KKR sube el dividendo.",
        event_type="dividend", materiality_score=70, impact_direction="positive",
    ))
    db.add(NewsEvent(
        tenant_id=1, company_id=companies["POOL"].id,
        date=datetime(2026, 10, 20, 9, 0, tzinfo=UTC),
        title="Pool Corporation presenta resultados trimestrales", source="Google News RSS",
        url="https://example.com/pool-resultados", summary="POOL publica resultados.",
        event_type="earnings", materiality_score=40, impact_direction="neutral",
    ))
    filing_pool = InsiderFiling(
        tenant_id=1, accession_number="0001234567-26-000001", form="4", is_amendment=False,
        issuer_cik="0001234567", issuer_ticker="POOL", issuer_name=companies["POOL"].name,
        filing_date="2026-10-22", parser_version="test", status="parsed",
    )
    filing_aapl = InsiderFiling(
        tenant_id=1, accession_number="0001234567-26-000002", form="4", is_amendment=False,
        issuer_cik="0001234567", issuer_ticker="AAPL", issuer_name=companies["AAPL"].name,
        filing_date="2026-10-21", parser_version="test", status="parsed",
    )
    db.add_all([filing_pool, filing_aapl])
    db.flush()
    db.add(InsiderTransaction(
        tenant_id=1, fingerprint="fp-pool-1", filing_id=filing_pool.id,
        accession_number=filing_pool.accession_number, form="4", issuer_ticker="POOL",
        insider="John Smith", role="officer", officer_title="Chief Financial Officer",
        code="P", acquired_disposed="A", shares=500, price=290.0, value=145000.0,
        tx_date="2026-10-22", is_derivative=False, rule_10b5_1=False,
    ))
    db.add(InsiderTransaction(
        tenant_id=1, fingerprint="fp-aapl-1", filing_id=filing_aapl.id,
        accession_number=filing_aapl.accession_number, form="4", issuer_ticker="AAPL",
        insider="Jane Roe", role="director", officer_title="Director",
        code="S", acquired_disposed="D", shares=200, price=250.0, value=50000.0,
        tx_date="2026-10-21", is_derivative=False, rule_10b5_1=False,
    ))
    run = ProPickRun(
        tenant_id=1, as_of=datetime(2026, 10, 26, 9, 0, tzinfo=UTC), status="completed",
        funnel_version="test-v1", universe_size=100, passed_count=2, top_n=20, duration_ms=1000,
    )
    db.add(run)
    db.flush()
    for ticker, rank, score, passed, failed in (
        ("HD", 1, 0.9, True, []), ("KKR", 2, 0.85, True, []), ("AAPL", None, 0.3, False, ["valoración"]),
    ):
        db.add(ProPickCandidate(
            tenant_id=1, run_id=run.id, company_id=companies[ticker].id,
            passed=passed, rank=rank, score=score, failed_gates=failed, metrics={}, coverage={},
        ))
    # KKR abierta: (120 − 115) × 10 = +50,00 USD no realizados. POOL cerrada:
    # (320 − 300) × 5 = +100,00 USD realizados.
    db.add(PaperTrade(
        tenant_id=1, proposal_key="paper-kkr-1", ticker="KKR", direction="long", horizon="long",
        thesis="Tesis de prueba", conviction=Decimal("0.8"),
        proposed_entry=Decimal("110"), stop=Decimal("100"), target=Decimal("150"),
        quantity=Decimal("10"), author="LLM", inference_label="inferencia",
        inference_basis="Prueba", status="open",
        proposal_currency="USD", proposal_currency_known=True, currency="USD",
        entry_price=Decimal("115"), entry_at=datetime(2026, 10, 26, 10, 0, tzinfo=UTC),
        mark_price=Decimal("120"), mark_at=NOW,
    ))
    db.add(PaperTrade(
        tenant_id=1, proposal_key="paper-pool-1", ticker="POOL", direction="long", horizon="long",
        thesis="Tesis de prueba", conviction=Decimal("0.7"),
        proposed_entry=Decimal("295"), stop=Decimal("270"), target=Decimal("350"),
        quantity=Decimal("5"), author="LLM", inference_label="inferencia",
        inference_basis="Prueba", status="closed",
        proposal_currency="USD", proposal_currency_known=True, currency="USD",
        entry_price=Decimal("300"), entry_at=datetime(2026, 10, 1, 10, 0, tzinfo=UTC),
        mark_price=Decimal("320"), mark_at=datetime(2026, 10, 15, 10, 0, tzinfo=UTC),
        exit_price=Decimal("320"), exit_at=datetime(2026, 10, 15, 10, 0, tzinfo=UTC),
        close_reason="target",
    ))
    db.commit()
    db.info["tenant_id"] = 1
    return db
