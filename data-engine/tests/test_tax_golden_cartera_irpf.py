"""Caso dorado integral IRPF: cartera multibróker y multidivisa, ejercicio 2025.

Cálculo a mano (céntimo a céntimo), fijado contra el motor fiscal completo
(``TaxReportService.compute_report`` + capa de casillas). Tipos de cambio
inventados y redondos (EUR por unidad de divisa) para que la aritmética sea
auditable; no son tipos BCE reales.

Normativa aplicada:
- FIFO global por contribuyente, no por bróker (art. 37.2 LIRPF): la venta
  en DEGIRO consume primero el lote comprado en MyInvestor; la recompra en
  IBKR bloquea la pérdida vendida en DEGIRO.
- Comisiones de compra suman al valor de adquisición y las de venta restan
  del de transmisión (art. 35 LIRPF).
- Divisa (criterio DGT V1740-17, reproducido en V2422-20 y V0706-22): la
  ganancia se calcula en la moneda del valor y la diferencia se convierte a
  euros al tipo vigente en la fecha de la alteración patrimonial (venta);
  la posterior conversión de la divisa es un hecho fiscal separado. NO se
  convierte la compra al tipo de su fecha. Dividendos: íntegro y retención
  convertidos al tipo de la fecha de pago.
- Regla de los 2 meses (art. 33.5.f LIRPF, valores cotizados): pérdida no
  computable en la proporción recomprada; se difiere sumándola al coste del
  lote recomprado y aflora al transmitirlo definitivamente.
- Doble imposición (art. 80 LIRPF): deducción = menor entre retención con
  tope de convenio por dividendo (EE. UU. 15 %, BOE-A-1990-30940 art.
  10.2.b) y bruto × tipo medio efectivo del ahorro; el exceso se reclama
  en origen. Retención española → casilla 0597, nunca 0588.
- Compensación (art. 49 LIRPF): saldos negativos de los 4 ejercicios
  anteriores contra ganancias del año; cruce contra rendimientos del
  capital mobiliario con límite conjunto del 25 %.
- Escala del ahorro 2025 (arts. 66 y 76 LIRPF, Ley 7/2024): 19 % hasta
  6.000, 21 % hasta 50.000, 23 % hasta 200.000, 27 % hasta 300.000,
  30 % en adelante.

Cartera (bróker entre paréntesis):

1. USCO (IBKR, USD). Compras 100×40$+10$ (2023) y 100×50$+10$ (2024):
   lotes de 4.010$ (40,10$/acc.) y 5.010$ (50,10$/acc.). Dividendo
   15-04-2025: bruto 200$, retención 60$ (30 %, sin W-8BEN), tipo 0,90 →
   180,00 € / 54,00 €; tope convenio 15 % = 27,00 €, exceso reclamable
   27,00 €; con TME 21 % el límite (b) es 37,80 € → deducción 27,00 €.
   Venta parcial 02-06-2025: 150×60$−15$ = 8.985$; coste FIFO
   4.010 + 50×50,10 = 6.515$; ganancia 2.470$ × 0,92 (tipo de la venta)
   = 2.272,40 € (transmisión 8.266,20 €, adquisición 5.993,80 €).
2. GBCO (DEGIRO, GBP). Compra 200×10£+20£ = 2.020£ (10,10£/acc.).
   Dividendo 100£ sin retención, tipo 1,17 → 117,00 €. Venta parcial
   50×14£−5£ = 695£; coste 505£; ganancia 190£ × 1,16 = 220,40 €
   (transmisión 806,20 €, adquisición 585,80 €).
3. SPLT (DEGIRO, EUR), split 4:1 aplicado: compra original 25×80 €+20 €
   de comisión; tras aplicar el split las patas quedan 100×20 €+20 €
   (coste total intacto 2.020 €, 20,20 €/acc.; el split no genera
   ganancia). Venta 40×30 €−10 € = 1.190 €; coste 808 €; ganancia 382 €.
4. WASH (EUR), regla de los 2 meses entre brókeres: compra 100×20 €
   (2024); venta 03-02-2025 100×12 € → pérdida bruta −800 €; recompra
   03-03-2025 en IBKR de 60×13 € (dentro de 2 meses) bloquea 60/100×800
   = 480 €; pérdida computable −320 €. El diferido se suma al lote
   recomprado: coste 780+480 = 1.260 €; venta definitiva 03-11-2025
   60×15 € = 900 € → pérdida −360 €. Total WASH computable −680 €.
   En casillas la primera venta se parte: computable (480/800, −320) y
   bloqueada (720/1.200, −480, no imputación por recompra); 0340 suma
   solo −320−360 = 680 € de pérdidas imputables.
5. BIG (MyInvestor, EUR): compra 1.000×10 € (2021), dividendo 500 € con
   retención española 95 € (19 % → 0597), venta 1.000×70 € → +60.000 €.
6. ESCO (EUR), FIFO multibróker: compra MyInvestor 10×10 € (2023) y
   DEGIRO 10×20 € (2024); venta DEGIRO 15×30 € = 450 €; coste FIFO
   global 100+100 = 200 € (no 300 € del lote DEGIRO); ganancia 250 €.
7. Pérdidas anteriores: 2020 −7.777 € (caducada en 2025: solo compensa
   en 2021-2024), 2021 −1.000 € (último año útil: 2025) y 2023 −5.000 €.
   Se aplican 6.000 € contra las ganancias de 2025, la más antigua
   primero; la de 2020 no aparece.

Totales 2025 a mano:
- Dividendos íntegros (0029): 180+117+500 = 797,00 €.
- Retenciones totales: 54+0+95 = 149,00 € (0597: 95,00 €; 0588: 27,00 €).
- Ganancias/pérdidas computables: 2.272,40+220,40+382−680+60.000+250
  = 62.444,80 €. Pérdida bloqueada: 480,00 €.
- Casillas acciones: 0328 = 82.812,40 €; 0331 = 20.847,60 €;
  0339 = 63.124,80 €; 0340 = 680,00 €.
  (0328−0331 = 61.964,80 = 62.444,80 − 480 bloqueados no imputables.)
- Base del ahorro antes de arrastres: 797+62.444,80 = 63.241,80 €;
  tras aplicar 6.000 € de pérdidas anteriores: 57.241,80 €.
- Cuota del ahorro 2025: 6.000×19 % + 44.000×21 % + 7.241,80×23 %
  = 1.140 + 9.240 + 1.665,614 = 12.045,614 € → 12.045,61 €.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    Company,
    CorporateAction,
    FXRate,
    Portfolio,
    Transaction,
)
from app.services.tax_irpf_filing import (
    build_casillas,
    build_loss_compensation,
    calculate_savings_tax,
    integrate_savings_base,
)
from app.services.tax_report_service import TaxReportService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


class Golden:
    """Construye la cartera dorada descrita en el docstring del módulo."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.ports = {}
        for name in ("IBKR", "DEGIRO", "MyInvestor"):
            portfolio = Portfolio(
                name=name, base_currency="EUR", is_default=name == "IBKR"
            )
            db.add(portfolio)
            db.flush()
            self.ports[name] = portfolio.id
        self.companies = {
            "USCO": self._company("USCO", "USD", "US", "US0000000001"),
            "GBCO": self._company("GBCO", "GBP", "GB", "GB0000000002"),
            "SPLT": self._company("SPLT", "EUR", "ES", "ES0000000003"),
            "WASH": self._company("WASH", "EUR", "ES", "ES0000000004"),
            "BIG": self._company("BIG", "EUR", "ES", "ES0000000005"),
            "ESCO": self._company("ESCO", "EUR", "ES", "ES0000000006"),
            "OLD20": self._company("OLD20", "EUR", "ES", "ES0000000009"),
            "OLD21": self._company("OLD21", "EUR", "ES", "ES0000000007"),
            "OLD23": self._company("OLD23", "EUR", "ES", "ES0000000008"),
        }

    def _company(self, ticker, currency, country, isin):
        company = Company(
            ticker=ticker, name=ticker, exchange="X", currency=currency,
            sector="S", industry="I", company_type="holding",
            valuation_model="unassigned", special_sources=[],
            special_risks=[], factor_tags=[], domicile_country=country,
            isin=isin,
        )
        self.db.add(company)
        self.db.flush()
        return company

    def tx(self, ticker, broker, day, action, qty, price, currency="EUR",
           fees="0"):
        self.db.add(Transaction(
            company_id=self.companies[ticker].id,
            portfolio_id=self.ports[broker], trade_date=day, action=action,
            quantity=Decimal(str(qty)), price=Decimal(str(price)),
            fees=Decimal(fees), currency=currency,
        ))

    def fx(self, currency, day, rate):
        self.db.add(FXRate(
            base_currency="EUR", quote_currency=currency, rate_date=day,
            rate=Decimal(rate), source="golden",
        ))

    def build(self):
        # Pérdidas de ejercicios anteriores (caducada / último año / viva).
        self.tx("OLD20", "MyInvestor", date(2019, 6, 3), "buy", 100, 100)
        self.tx("OLD20", "MyInvestor", date(2020, 6, 3), "sell", 100, "22.23")
        self.tx("OLD21", "MyInvestor", date(2020, 6, 3), "buy", 100, 20)
        self.tx("OLD21", "MyInvestor", date(2021, 6, 3), "sell", 100, 10)
        self.tx("OLD23", "DEGIRO", date(2022, 6, 3), "buy", 100, 60)
        self.tx("OLD23", "DEGIRO", date(2023, 6, 3), "sell", 100, 10)
        # BIG + dividendo español.
        self.tx("BIG", "MyInvestor", date(2021, 6, 1), "buy", 1000, 10)
        self.tx("BIG", "MyInvestor", date(2025, 7, 1), "dividend", 1, 500)
        self.tx("BIG", "MyInvestor", date(2025, 7, 1), "withholding", 1, 95)
        self.tx("BIG", "MyInvestor", date(2025, 10, 1), "sell", 1000, 70)
        # SPLT con split 4:1 ya aplicado (patas reescaladas 25x80 -> 100x20).
        self.tx("SPLT", "DEGIRO", date(2022, 1, 10), "buy", 100, 20, fees="20")
        self.tx("SPLT", "DEGIRO", date(2025, 3, 3), "sell", 40, 30, fees="10")
        # USCO en USD (IBKR).
        self.tx("USCO", "IBKR", date(2023, 3, 1), "buy", 100, 40, "USD", "10")
        self.tx("USCO", "IBKR", date(2024, 3, 1), "buy", 100, 50, "USD", "10")
        self.tx("USCO", "IBKR", date(2025, 4, 15), "dividend", 1, 200, "USD")
        self.tx("USCO", "IBKR", date(2025, 4, 15), "withholding", 1, 60, "USD")
        self.tx("USCO", "IBKR", date(2025, 6, 2), "sell", 150, 60, "USD", "15")
        self.fx("USD", date(2025, 4, 15), "0.90")
        self.fx("USD", date(2025, 6, 2), "0.92")
        # GBCO en GBP (DEGIRO).
        self.tx("GBCO", "DEGIRO", date(2024, 5, 1), "buy", 200, 10, "GBP", "20")
        self.tx("GBCO", "DEGIRO", date(2025, 5, 20), "dividend", 1, 100, "GBP")
        self.tx("GBCO", "DEGIRO", date(2025, 9, 1), "sell", 50, 14, "GBP", "5")
        self.fx("GBP", date(2025, 5, 20), "1.17")
        self.fx("GBP", date(2025, 9, 1), "1.16")
        # WASH: venta en DEGIRO, recompra parcial en IBKR, venta definitiva.
        self.tx("WASH", "DEGIRO", date(2024, 1, 15), "buy", 100, 20)
        self.tx("WASH", "DEGIRO", date(2025, 2, 3), "sell", 100, 12)
        self.tx("WASH", "IBKR", date(2025, 3, 3), "buy", 60, 13)
        self.tx("WASH", "IBKR", date(2025, 11, 3), "sell", 60, 15)
        # ESCO: FIFO global entre brókeres.
        self.tx("ESCO", "MyInvestor", date(2023, 2, 1), "buy", 10, 10)
        self.tx("ESCO", "DEGIRO", date(2024, 2, 1), "buy", 10, 20)
        self.tx("ESCO", "DEGIRO", date(2025, 12, 1), "sell", 15, 30)
        self.db.commit()
        return self


def _bucket(report, ticker):
    return next(r for r in report["realized"] if r["ticker"] == ticker)


def test_cartera_dorada_2025_al_centimo(db):
    Golden(db).build()
    report = TaxReportService().compute_report(db, 2025, tme=Decimal("0.21"))
    summary = report["summary"]

    # Ventas parciales FIFO con comisiones, por divisa (criterio DGT).
    usco = _bucket(report, "USCO")["sales"][0]
    assert (usco["proceeds_base"], usco["cost_base"], usco["gain_base"]) == (
        8266.20, 5993.80, 2272.40)
    gbco = _bucket(report, "GBCO")["sales"][0]
    assert (gbco["proceeds_base"], gbco["cost_base"], gbco["gain_base"]) == (
        806.20, 585.80, 220.40)
    # Split aplicado: coste total conservado.
    assert _bucket(report, "SPLT")["gain_base"] == 382.00
    # FIFO multibróker: coste 200, no el lote del bróker vendedor.
    esco = _bucket(report, "ESCO")["sales"][0]
    assert (esco["cost_base"], esco["gain_base"]) == (200.00, 250.00)
    # Regla de los 2 meses entre brókeres + afloramiento al vender el lote.
    wash = _bucket(report, "WASH")
    first, second = wash["sales"]
    assert (first["raw_gain_native"], first["blocked_loss_base"],
            first["gain_base"]) == (-800.00, 480.00, -320.00)
    assert (second["cost_base"], second["gain_base"]) == (1260.00, -360.00)
    assert wash["gain_base"] == -680.00

    # Totales del ejercicio.
    assert summary["total_dividends_base"] == 797.00
    assert summary["total_withholding_base"] == 149.00
    assert summary["total_realized_gain_base"] == 62444.80
    assert summary["total_blocked_loss_base"] == 480.00
    assert summary["net_taxable_base"] == 63241.80
    assert summary["pending_split"] == []
    assert summary["manual_review"] is False

    filing = report["filing"]
    acciones = filing["casillas"]["acciones_negociadas"]
    assert acciones["0328_transmision_global"] == 82812.40
    assert acciones["0331_adquisicion_global"] == 20847.60
    assert acciones["0339_suma_ganancias"] == 63124.80
    assert acciones["0340_suma_perdidas"] == 680.00
    assert filing["casillas"]["dividendos"]["0029_ingresos_integros"] == 797.00
    # Cada fila de casillas cuadra transmisión − adquisición = resultado.
    for row in acciones["rows"]:
        assert round(row["transmission_base"] - row["acquisition_base"], 2) \
            == row["gain_base"]
    blocked_rows = [r for r in acciones["rows"] if r["no_imputacion_recompra"]]
    assert len(blocked_rows) == 1
    assert (blocked_rows[0]["transmission_base"],
            blocked_rows[0]["acquisition_base"],
            blocked_rows[0]["gain_base"]) == (720.00, 1200.00, -480.00)

    # Doble imposición: tope de convenio manda sobre bruto × TME.
    dt = filing["double_taxation"]
    us = dt["countries"][0]
    assert (us["country"], us["gross_base"], us["withheld_base"],
            us["treaty_cap_base"], us["tme_limit_base"],
            us["deduction_base"], us["excess_reclaimable_base"]) == (
        "US", 180.00, 54.00, 27.00, 37.80, 27.00, 27.00)
    assert dt["total_deduction_base"] == 27.00
    assert dt["spanish_withholding_base"]["amount"] == 95.00

    # Arrastre: 2021 (último año) y 2023 se aplican; 2020 ya caducó.
    lc = filing["loss_compensation"]
    assert [(p["year"], p["applied_to_gains_base"], p["remaining_base"])
            for p in lc["prior_losses"]] == [(2021, 1000.00, 0.00),
                                             (2023, 5000.00, 0.00)]
    assert lc["applied_to_gains_total_base"] == 6000.00
    assert lc["remaining_to_carry_base"] == 0.00

    # Base tras arrastres y cuota por tramos 2025.
    base = Decimal("63241.80") - Decimal("6000")
    assert base == Decimal("57241.80")
    assert calculate_savings_tax(base, 2025) == Decimal("12045.614")


def test_arrastre_declarado_casillas_y_caducidad():
    """Con saldos del anexo C.3 se publican casillas; 2020 no entra en 2025."""
    lc = build_loss_compensation(
        [], Decimal("62444.80"), Decimal("797"), 2025,
        declared_pending={2020: Decimal("7777"), 2021: Decimal("1000"),
                          2023: Decimal("5000")},
    )
    assert [(p["year"], p["casilla_integracion"], p["casilla_resto"])
            for p in lc["prior_losses"]] == [(2021, "0439", "0453"),
                                             (2023, "0441", "0455")]
    assert lc["estimativo"] is False


def test_cruce_25_por_ciento_y_arrastre_del_resto():
    """Art. 49: GyP −10.000 y dividendos 1.000 → base 750; arrastran 9.750.

    El saldo negativo del propio ejercicio cruza contra rendimientos solo
    hasta el 25 % de estos (250); el resto no resta de la base.
    """
    assert integrate_savings_base(Decimal("1000"), Decimal("-10000")) \
        == Decimal("750")
    lc = build_loss_compensation([], Decimal("-10000"), Decimal("1000"), 2025)
    assert lc["current_year_cross"]["applied_to_income_base"] == 250.00
    # Pérdida anterior de 4.000 con GyP del año 1.000 y dividendos 2.000:
    # 1.000 contra ganancias + 500 (25 % de 2.000) contra rendimientos;
    # quedan 2.500 arrastrando.
    lc = build_loss_compensation(
        [], Decimal("1000"), Decimal("2000"), 2025,
        declared_pending={2024: Decimal("4000")},
    )
    prior = lc["prior_losses"][0]
    assert (prior["applied_to_gains_base"], prior["applied_to_income_base"],
            prior["remaining_base"]) == (1000.00, 500.00, 2500.00)


def test_casillas_perdida_totalmente_bloqueada_una_sola_fila():
    """Recompra total: una fila no imputable; 0340 no la suma."""
    realized = [{
        "ticker": "FULL",
        "sales": [{
            "date": "2025-02-03", "proceeds_base": 1200.0,
            "cost_base": 2000.0, "gain_base": 0.0, "over_sell": False,
            "blocked_loss_base": 800.0,
        }],
    }]
    block = build_casillas([], realized, 2025)["acciones_negociadas"]
    assert len(block["rows"]) == 1
    row = block["rows"][0]
    assert row["no_imputacion_recompra"] is True
    assert (row["transmission_base"], row["acquisition_base"],
            row["gain_base"]) == (1200.00, 2000.00, -800.00)
    assert block["0328_transmision_global"] == 1200.00
    assert block["0331_adquisicion_global"] == 2000.00
    assert block["0340_suma_perdidas"] == 0.00


def test_split_pendiente_no_aplicado_marca_venta_no_declarable(db):
    """Split registrado sin aplicar: la venta post-split sale N/D.

    Compra 10×100 €, split 4:1 pendiente, venta 10×30 € post-split. Sin
    aplicar el split el FIFO daría coste 1.000 € y pérdida −700 €; el
    coste real es 250 € (40 acc. a 25 €) y la ganancia +50 €. El informe
    no debe publicar la cifra errónea: marca pending_split, revisión
    manual y total no fiable hasta aplicar la acción corporativa.
    """
    golden = Golden(db)
    company = golden._company("PEND", "EUR", "ES", "ES0000000010")
    golden.companies["PEND"] = company
    golden.tx("PEND", "DEGIRO", date(2024, 1, 10), "buy", 10, 100)
    golden.tx("PEND", "DEGIRO", date(2025, 6, 2), "sell", 10, 30)
    db.add(CorporateAction(
        company_id=company.id, action_type="split",
        effective_date=date(2025, 1, 15), ratio=Decimal("4"),
        description="split 4:1 pendiente", applied=False, source="manual",
    ))
    db.commit()

    report = TaxReportService().compute_report(db, 2025)
    bucket = _bucket(report, "PEND")
    sale = bucket["sales"][0]
    assert sale["pending_split"] is True
    assert sale["manual_review"] is True
    assert sale["gain_base"] is None
    assert sale["cost_base"] is None
    assert sale["proceeds_base"] == 300.00
    assert bucket["pending_split"] is True
    assert bucket["gain_base"] is None
    assert report["summary"]["pending_split"] == ["PEND"]
    assert report["summary"]["manual_review"] is True
    assert report["summary"]["total_realized_gain_base"] is None
    acciones = report["filing"]["casillas"]["acciones_negociadas"]
    assert acciones["incomplete"] is True
    assert acciones["0339_suma_ganancias"] is None


def test_split_pendiente_historico_no_marca(db):
    """Split pendiente anterior a la primera compra: patas ya post-split."""
    golden = Golden(db)
    company = golden._company("HIST", "EUR", "ES", "ES0000000011")
    golden.companies["HIST"] = company
    golden.tx("HIST", "DEGIRO", date(2024, 1, 10), "buy", 40, 25)
    golden.tx("HIST", "DEGIRO", date(2025, 6, 2), "sell", 10, 30)
    db.add(CorporateAction(
        company_id=company.id, action_type="split",
        effective_date=date(2023, 1, 15), ratio=Decimal("4"),
        description="split historico", applied=False, source="manual",
    ))
    db.commit()

    report = TaxReportService().compute_report(db, 2025)
    bucket = _bucket(report, "HIST")
    assert bucket["pending_split"] is False
    assert bucket["gain_base"] == 50.00
    assert report["summary"]["pending_split"] == []
