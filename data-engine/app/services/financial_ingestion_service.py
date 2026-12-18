from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import delete, func, insert, or_, select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.models import Company, Document, FinancialFact, FinancialStatement, MarketPrice
from app.services.canonical_close import (
    bare_ticker_spot_allowed,
    spot_symbol_matches,
)
from app.services.company_identity_verification import names_compatible, sec_identity_mismatch
from app.services.connectors import esef as esef_connector
from app.services.connectors import fred as fred_connector
from app.services.connectors import sec_edgar as sec_edgar_connector
from app.services.connectors.fmp import FMPClient
from app.services.connectors.sec import ANNUAL_REPORT_FORMS, SECClient
from app.services.fact_chunk_service import sync_company_fact_chunks
from app.services.fact_deletion import (
    delete_financial_facts,
    drop_shadowed_facts,
    tenant_condition,
)
from app.services.fiscal_label import dei_label_offset
from app.services.number_parsing import parse_machine_decimal as _decimal
from app.services.price_units import price_in_currency
from app.services.source_documents import get_or_create_source_document
from app.services.spot_price_persistence import preserves_daily_bar, update_spot_price
from app.services.ttm_fundamentals import (
    NON_ADDITIVE_FLOWS,
    PeriodValue,
    derive_quarters_from_ytd,
)

MetricSpec = tuple[str, str, str]

# Concepts that are DISJOINT PARTS of one total, not alternative tags for it.
# Treating them as aliases meant whichever happened to be filed last won, so an
# issuer with 5.000 of finite-lived and 8.000 of indefinite-lived intangibles
# stored only one of the two and the metric silently changed meaning between
# years. These are summed per period instead.
SEC_INTANGIBLE_COMPONENTS = [
    "FiniteLivedIntangibleAssetsNet",
    "IndefiniteLivedIntangibleAssetsExcludingGoodwill",
]
# Metrics whose concepts are disjoint parts to be summed, not alternative tags.
SUMMED_COMPONENT_METRICS: frozenset[str] = frozenset({"intangible_assets"})
CAPITAL_FLOW_METRICS = frozenset({
    "common_stock_repurchased", "common_stock_issued", "shares_repurchased", "stock_based_compensation",
})
CAPITAL_PROVENANCE_METRICS = CAPITAL_FLOW_METRICS | {"shares_outstanding"}

# Formularios cuya portada declara acciones en circulacion (dei).
SHARES_OUTSTANDING_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "40-F"})

# Which provider wins when the same (metric, fiscal year) exists more than once.
# A regulator filing the number itself beats a vendor's restatement of it, and
# a vendor beats a manually typed value, which beats an unattributed row.
# Without this, `created_at` decided ownership and the DCF could be anchored on
# whichever provider happened to be ingested last.
SOURCE_PRIORITY: dict[str, int] = {
    "SEC": 0,
    "ESEF": 0,
    "CNMV": 0,
    "FMP": 10,
    "FMP_profile": 20,
    # Yahoo no oficial: por debajo de cualquier fuente oficial o FMP.
    "YAHOO_FUNDAMENTALS": 40,
}



def _iso_currency(raw: Any) -> str | None:
    """Codigo ISO de 3 letras en mayusculas, o None si no lo es."""
    text = str(raw or "").strip().upper()
    return text if len(text) == 3 and text.isalpha() else None


def _with_reporting_currency(unit: str, currency: str | None) -> str:
    """Sustituye la divisa de una unidad monetaria por la de reporte.

    Las tablas de metricas dicen ``USD``/``USD/share`` como plantilla de
    "importe monetario", no como hecho: BABA reporta en CNY, Toyota en JPY.
    ``shares``, ``decimal`` y demas unidades no monetarias no cambian. Sin
    divisa declarada se conserva la plantilla (comportamiento anterior).
    """
    if currency is None:
        return unit
    if unit == "USD":
        return currency
    if unit == "USD/share":
        return f"{currency}/share"
    return unit


def _sec_reporting_currency(us_gaap: dict[str, Any]) -> str | None:
    """Divisa de reporte de un filer SEC segun sus propios hechos us-gaap.

    Un 10-K reporta en USD, pero un 20-F en US GAAP puede reportar en CNY
    (BABA), TWD... y entonces companyfacts trae ``units: {"CNY": [...]}``.
    Leer solo la clave ``USD`` dejaba a esos emisores sin hechos (o, peor,
    con la traduccion de conveniencia del ultimo ano). Se cuenta, en los
    conceptos de referencia, cuantas observaciones hay por divisa ISO y gana
    la que mas tiene. Empate o ausencia de evidencia -> desconocida.
    """
    counts: Counter[str] = Counter()
    for concept in _SEC_CURRENCY_PROBE_CONCEPTS:
        units = (us_gaap.get(concept) or {}).get("units") or {}
        for key, entries in units.items():
            code = _iso_currency(key) if "/" not in str(key) else None
            if code is not None and isinstance(entries, list):
                counts[code] += len(entries)
    if not counts:
        return None
    best = max(counts.values())
    leaders = sorted(code for code, n in counts.items() if n == best)
    return leaders[0] if len(leaders) == 1 else None


def _sec_unit_keys(unit: str, currency: str | None) -> tuple[str, str] | None:
    """(unidad a guardar, clave de ``units`` en companyfacts) para la divisa."""
    if currency is None and unit in {"USD", "USD/share"}:
        return None
    stored = _with_reporting_currency(unit, currency)
    if stored.endswith("/share"):
        return stored, stored.replace("/share", "/shares")
    return stored, stored


_SEC_CURRENCY_PROBE_CONCEPTS = (
    "Assets",
    "Liabilities",
    "StockholdersEquity",
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "NetIncomeLoss",
    "NetCashProvidedByUsedInOperatingActivities",
    "CashAndCashEquivalentsAtCarryingValue",
)

INCOME_METRICS: list[MetricSpec] = [
    ("revenue", "revenue", "USD"),
    ("gross_profit", "grossProfit", "USD"),
    ("operating_income", "operatingIncome", "USD"),
    ("income_before_tax", "incomeBeforeTax", "USD"),
    ("income_tax_expense", "incomeTaxExpense", "USD"),
    ("interest_expense", "interestExpense", "USD"),
    ("net_income", "netIncome", "USD"),
    ("ebitda", "ebitda", "USD"),
    ("eps_diluted", "epsdiluted", "USD/share"),
    ("shares_diluted", "weightedAverageShsOutDil", "shares"),
]

BALANCE_METRICS: list[MetricSpec] = [
    ("cash_and_equivalents", "cashAndCashEquivalents", "USD"),
    ("total_debt", "totalDebt", "USD"),
    ("net_debt", "netDebt", "USD"),
    # Valores negociables / inversiones a corto plazo (fuera de la caja de FMP):
    # el puente de la deuda neta los resta cuando netDebt es solo deuda - caja.
    ("short_term_investments", "shortTermInvestments", "USD"),
    ("total_assets", "totalAssets", "USD"),
    ("total_liabilities", "totalLiabilities", "USD"),
    ("total_equity", "totalStockholdersEquity", "USD"),
    ("goodwill", "goodwill", "USD"),
    ("intangible_assets", "intangibleAssets", "USD"),
    ("operating_lease_liabilities", "operatingLeaseLiabilities", "USD"),
]

CASH_FLOW_METRICS: list[MetricSpec] = [
    ("operating_cash_flow", "operatingCashFlow", "USD"),
    ("capital_expenditure", "capitalExpenditure", "USD"),
    # Signo de flujo de caja: negativo = el circulante absorbió caja.
    ("change_in_working_capital", "changeInWorkingCapital", "USD"),
    ("free_cash_flow", "freeCashFlow", "USD"),
    ("common_stock_repurchased", "commonStockRepurchased", "USD"),
    ("dividends_paid", "dividendsPaid", "USD"),
]

RATIO_METRICS: list[MetricSpec] = [
    ("gross_margin", "grossProfitMargin", "decimal"),
    ("operating_margin", "operatingProfitMargin", "decimal"),
    ("net_margin", "netProfitMargin", "decimal"),
    ("debt_to_equity", "debtEquityRatio", "decimal"),
    ("effective_tax_rate", "effectiveTaxRate", "decimal"),
]

# --- total_debt: definicion explicita (suma de componentes, un tag por componente) ---
# total_debt = deuda financiera con coste: prestamos y bonos + pagares + lineas de
# credito dispuestas + arrendamientos financieros + convertibles. NUNCA se suma
# mas de un tag por componente (alias), y los tags que ya incluyen a otros se
# usan en lugar de ellos, no ademas:
#   1. DebtLongtermAndShorttermCombinedAmount: total declarado por el emisor.
#      Gana solo; no se le suma nada.
#   2. Si no hay total declarado, deuda a plazo (un tag, por prioridad):
#        LongTermDebt (incluye vencimientos corrientes por definicion US-GAAP)
#        > LongTermDebtNoncurrent (+ LongTermDebtCurrent si consta el mismo cierre)
#        > LongTermDebtAndCapitalLeaseObligations (+ su Current): YA incluye los
#          arrendamientos financieros, asi que no se les suma FinanceLease*.
#      Con deuda a plazo presente se anaden SOLO las partidas que no estan
#      dentro de ella: prestamos corrientes (ShortTermBorrowings > CommercialPaper > LinesOfCreditCurrent)
#      y arrendamientos financieros (si el tag de plazo no los incluye).
#   3. Sin deuda a plazo, se suman los componentes sueltos, uno por componente:
#      convertibles, pagares, linea de credito (LT y corriente), vencimiento corriente,
#      prestamos corrientes y arrendamientos financieros. DebtInstrumentCarryingAmount
#      solo si no hay ninguna otra partida de deuda (es un hecho por instrumento).
#      Un arrendamiento financiero SOLO no cuenta como deuda: sin otra partida, no hay total_debt.
# Fail closed: sin ninguna partida en el cierre no hay total_debt (nunca 0 inventado).
TOTAL_DEBT_AGGREGATE = "DebtLongtermAndShorttermCombinedAmount"
TOTAL_DEBT_TERM_CHOICES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("LongTermDebt", (), False),
    ("LongTermDebtNoncurrent", ("LongTermDebtCurrent",), False),
    ("LongTermDebtAndCapitalLeaseObligations", ("LongTermDebtAndCapitalLeaseObligationsCurrent",), True),
)
TOTAL_DEBT_SHORT_CHOICES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ShortTermBorrowings", ()),
    ("CommercialPaper", ()),
    ("LinesOfCreditCurrent", ()),
)
TOTAL_DEBT_LEASE_CHOICES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("FinanceLeaseLiability", ()),
    ("FinanceLeaseLiabilityNoncurrent", ("FinanceLeaseLiabilityCurrent",)),
)
# Componentes sueltos (solo sin deuda a plazo): cada grupo aporta UN tag.
TOTAL_DEBT_LOOSE_GROUPS: tuple[tuple[tuple[str, tuple[str, ...]], ...], ...] = (
    (("ConvertibleDebt", ()), ("ConvertibleNotesPayable", ()),
     ("ConvertibleDebtNoncurrent", ("ConvertibleDebtCurrent",)),
     ("ConvertibleNotesPayableNoncurrent", ("ConvertibleNotesPayableCurrent",))),
    (("NotesPayable", ()), ("LongTermNotesPayable", ()),
     ("NotesPayableNoncurrent", ("NotesPayableCurrent",))),
    (("LongTermLineOfCredit", ()),),
    # Deuda garantizada / no garantizada: el desglose de la deuda a plazo de quien no etiqueta LongTermDebt
    # (IBRX 10-Q 3T 2026: SecuredLongTermDebt 426,3 M$ y nada más). Cada tag ya incluye su parte corriente,
    # así que con cualquiera de ellos no se suma además LongTermDebtCurrent (TOTAL_DEBT_INCLUDES_CURRENT).
    (("SecuredLongTermDebt", ()), ("SecuredDebt", ())),
    (("UnsecuredLongTermDebt", ()), ("UnsecuredDebt", ())),
    (("LongTermDebtCurrent", ()),),
    TOTAL_DEBT_SHORT_CHOICES,
    TOTAL_DEBT_LEASE_CHOICES,
)
#: Componentes sueltos que ya llevan dentro los vencimientos corrientes: con alguno, LongTermDebtCurrent no se suma.
TOTAL_DEBT_INCLUDES_CURRENT = frozenset({"SecuredLongTermDebt", "SecuredDebt", "UnsecuredLongTermDebt", "UnsecuredDebt"})
TOTAL_DEBT_LAST_RESORT = "DebtInstrumentCarryingAmount"
# Deuda corriente TOTAL (vencimientos corrientes de la deuda a plazo + préstamos
# a corto + pagarés). Hay emisores que, junto a LongTermDebtNoncurrent, solo
# etiquetan este total corriente y no LongTermDebtCurrent (UNH 10-Q 3T 2026:
# 68.714 M no corrientes + 5.617 M corrientes; sin él total_debt salía 68.714).
# Solo entra con un tag de plazo NO corriente cuyo «Current» no consta, y en
# lugar de los préstamos a corto (ya los incluye), nunca además.
TOTAL_DEBT_CURRENT_TOTAL = "DebtCurrent"
TOTAL_DEBT_NONCURRENT_TERM_TAGS = frozenset({"LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"})
TOTAL_DEBT_CONCEPTS: tuple[str, ...] = tuple(dict.fromkeys(
    [TOTAL_DEBT_AGGREGATE]
    + [t for t, _, _ in TOTAL_DEBT_TERM_CHOICES]
    + [t for _, extra, _ in TOTAL_DEBT_TERM_CHOICES for t in extra]
    + [t for g in (TOTAL_DEBT_SHORT_CHOICES, TOTAL_DEBT_LEASE_CHOICES, *TOTAL_DEBT_LOOSE_GROUPS)
       for t, extra in g for t in (t, *extra)]
    + [TOTAL_DEBT_LAST_RESORT, TOTAL_DEBT_CURRENT_TOTAL]
))

# Version de las REGLAS de ingesta SEC; forma parte de la huella del payload
# (sec_payload_fingerprint). Hay que subirla cuando cambie cualquier regla que
# altere el resultado de reingerir el MISMO payload (aliases de
# SEC_METRIC_MAP, puertas de signo, prioridades de alcance, derivadas...):
# sin subirla, una empresa cuyo payload no cambia nunca recogeria la regla
# nueva.
# 3 (8-nov-2026): ``acquisitions`` (PaymentsToAcquireBusinesses…), que el motor de TIR necesita.
# 4 (8-nov-2026): ``gain_on_sale_real_estate`` (plusvalías por ventas de inmuebles), para el FFO de un REIT.
# 5 (8-nov-2026): filers IFRS sin minoritarios: ProfitLoss/Equity de respaldo; ``total_debt`` = Borrowings.
# 6 (8-nov-2026): ``net_income_total`` (ProfitLoss) y ``finance_income_cost``, para el EBITDA por componentes.
# 7 (8-nov-2026): minoritarios: ``minority_interest`` IFRS (NoncontrollingInterests) y ``net_income_minority``.
# 8 (8-nov-2026): acciones y BPA «básico y diluido» (WeightedAverageNumberOfShareOutstandingBasicAndDiluted,
#    EarningsPerShareBasicAndDiluted), que etiquetan las empresas con pérdidas.
# 9 (8-nov-2026): ingresos de arrendadores (OperatingLeaseLeaseIncome): en la misma presentación gana el mayor
#    entre ese concepto y el de contratos con clientes (CPT 12,97 M -> 1.573,5 M).
# 10 (8-nov-2026): total_debt con DebtCurrent cuando el emisor solo etiqueta la deuda a plazo no corriente
#    y el total corriente (UNH 3T 2026: 68.714 -> 74.331 M).
# 11 (8-nov-2026): filers IFRS: pasivos por arrendamiento (LeaseLiabilities y sus partes corriente/no corriente).
# 12 (8-nov-2026): plan B: el último filing anual que companyfacts no trae se lee de su instancia XBRL (TSM 20-F 2025).
# 13 (9-nov-2026): IFRS: ProfitLoss/Equity solo pasan a atribuibles con señal positiva de minoritarios = 0;
#    sin ella se guardan como total (net_income_total / total_equity_total) y lo atribuible queda no verificable (CNQ).
# 14 (9-nov-2026): extensiones del emisor (sec_extension_facts: capex propio, FRE/DE de gestoras).
# 15 (9-nov-2026): inversiones a corto derivadas = CashCashEquivalentsAndShortTermInvestments − caja estricta del
#    MISMO filing y cierre, cuando no hay concepto explícito de inversiones a corto (ABCL: 540,1 − 120,1 = 420,0 M$).
# 16 (9-nov-2026): total_debt con deuda garantizada / no garantizada (SecuredLongTermDebt, UnsecuredLongTermDebt…)
#    como componentes sueltos, sin sumar además LongTermDebtCurrent (IBRX 3T 2026: N/D → 426,3 M$ + arrendamiento financiero).
# 17 (9-nov-2026): arrendamiento operativo total = no corriente + corriente del MISMO filing cuando el 10-Q no etiqueta
#    el total (META 3T 2026: 28.651 → 31.173 M$; antes solo la parte no corriente).
# 18 (9-nov-2026): plan C con linkbases embebidos en el .xsd o con otro nombre (índice del filing) y sin reutilizar
#    una N/D por fallo de descarga (BX 10-K 2025: FRE N/D → 5.737,5 M$; DE N/D → 7.882,2 M$).
# 19 (9-nov-2026): FRE/DE totales sin XBRL desde una tabla anual del HTML del MISMO informe anual
#    (filing_html_tables; BN 40-F 2025: DE N/D → 6.008 M$, FRE N/D → 2.995 M$).
# 20 (9-nov-2026): IFRS (20-F/40-F) sin DepreciationAndAmortisationExpense: el ajuste del estado de flujos
#    (AdjustmentsForDepreciationAndAmortisationExpense) y, si tampoco, DepreciationExpense + AmortisationExpense del
#    MISMO filing y periodo (TSM 20-F 2024: 653.610,5 + 9.186,1 = 662.796,6 M TWD; antes N/D y EBITDA «—»).
# 21 (9-nov-2026): US GAAP sin OperatingIncomeLoss: resultado operativo = antes de impuestos − NonoperatingIncomeExpense
#    del MISMO filing y periodo, solo si cuadra con ingresos − gastos operativos (o bruto − gastos operativos) del mismo
#    filing (ASTS 10-K 2025: −457,1 + 169,4 = −287,7 M$ = 70,9 − 358,6; antes N/D desde 2021 y EBITDA «—»).
# 22 (9-nov-2026): año fiscal de los informes anuales con la etiqueta del emisor (dei:DocumentFiscalYearFocus):
#    los que nombran el ejercicio por su año de inicio (cierre a finales de enero) ya no salen un año por delante
#    de su guía (Lowe's: cierre 30-ene-2026 FY2026 → FY2025, su «fiscal 2025»).
# 23 (9-nov-2026): IFRS (20-F/40-F) con activo y pasivo corriente, reservas, fondo de comercio, intangibles y SBC
#    estándar (CurrentAssets, CurrentLiabilities, RetainedEarnings, Goodwill, IntangibleAssetsOtherThanGoodwill,
#    AdjustmentsForSharebasedPayments): TSM y CNQ ya tienen Z de Altman y la señal de liquidez del F-score.
# 24: conceptos US GAAP incidentales sin métricas no bloquean estados IFRS.
# 25 (7-dic-2026): partidas no recurrentes etiquetadas (reestructuracion, deterioros, venta de negocio).
SEC_INGESTION_RULES_VERSION = 25

SEC_METRIC_MAP: list[tuple[str, list[str], str]] = [
    # Arrendadores (REIT): su ingreso principal es el del arrendamiento (ASC 842),
    # que NO entra en «revenue from contracts with customers» (ASC 606): sus
    # conceptos se añaden al recolectar (_revenue_concepts_for) y en la misma
    # presentación gana el mayor (LESSOR_REVENUE_CONCEPTS).
    ("revenue",           ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "RegulatedAndUnregulatedOperatingRevenue"],  "USD"),
    ("gross_profit",      ["GrossProfit"],                                                                          "USD"),
    ("operating_income",  ["OperatingIncomeLoss"],                                                                  "USD"),
    ("income_before_tax", ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomesticAndForeign"], "USD"),
    ("income_tax_expense", ["IncomeTaxExpenseBenefit"],                                                             "USD"),
    # beneficio del ejercicio TOTAL (dominante + minoritarios): solo para derivar el beneficio antes de impuestos
    ("net_income_total", ["ProfitLoss"],                                                                            "USD"),
    ("interest_expense",   ["InterestExpenseNonoperating", "InterestExpenseNonOperating", "InterestExpense", "InterestExpenseDebt", "InterestExpenseLongTermDebt", "InterestAndDebtExpense",
                            # Tag NETO no operativo: ULTIMO alias. CHTR dejo de
                            # usar InterestExpense en 2015 y el gasto viaja aqui
                            # en negativo (-2.532 M$ H1-2026); la puerta
                            # NET_EXPENSE_GATE_CONCEPTS solo lo admite como
                            # gasto (valor negativo) y lo guarda en positivo.
                            "InterestIncomeExpenseNonoperatingNet"],            "USD"),
    # Coste de la deuda REPORTADO por el emisor en el 10-K (unidad "pure" =
    # fraccion; CHTR 0,051 FY2025). El motor lo toma como
    # "reported_cost_of_debt" antes de derivarlo de gasto/deuda.
    ("cost_of_debt",       ["DebtWeightedAverageInterestRate"],                 "pure"),
    ("net_income",        ["NetIncomeLoss", "ProfitLoss"],                                                          "USD"),
    # «básico y diluido» en un único concepto: lo usan los emisores con pérdidas (sin dilución posible)
    ("eps_diluted",       ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"],                           "USD/share"),
    # PROMEDIO ponderado de acciones (un denominador de duracion). El saldo
    # puntual CommonStockSharesOutstanding es otra magnitud (un instantaneo) y
    # vive en su propia metrica: mezclarlos hacia que el saldo ganara el
    # colapso de aliases por `filed` mas reciente y se publicara como divisor
    # del DCF (fix FIX5-8).
    ("shares_diluted",    ["WeightedAverageNumberOfDilutedSharesOutstanding",
                           "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"],                               "shares"),
    ("shares_outstanding", ["CommonStockSharesOutstanding"],                                                         "shares"),
    # Fallback (WWW, 25/9): el tag combinado incluye caja
    # restringida -> deuda neta fresca pero algo optimista. Va el ULTIMO y es
    # prioridad por alcance (SCOPE_PRIORITY_METRICS): solo cubre los periodos
    # sin caja estricta, aunque el estado de flujos lo repita en un 10-K
    # posterior; esos periodos quedan anotados en
    # document.metadata_["cash_includes_restricted_periods"].
    ("cash_and_equivalents", ["CashAndCashEquivalentsAtCarryingValue",
                              "CashCashEquivalentsAndShortTermInvestments",
                              "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"], "USD"),
    # Inversiones financieras a corto plazo presentadas FUERA de la caja (PLTR:
    # MarketableSecuritiesCurrent 5.753 M frente a 1.424 M de caja, FY2025).
    # Alias de un mismo total, por orden de alcance. Va DETRAS de la caja: en
    # los periodos cuya caja salio del tag combinado
    # CashCashEquivalentsAndShortTermInvestments no se emite (ya va dentro).
    ("short_term_investments", ["ShortTermInvestments", "MarketableSecuritiesCurrent",
                                "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], "USD"),
    # Orden por alcance, NO por antiguedad: el tag combinado (largo + corto) es
    # el que representa "deuda total", y se coloco antes detras de
    # LongTermDebt, asi que la deuda neta salia sin la parte corriente. El
    # ganador lo decide el `filed` mas reciente del MISMO periodo, de modo que el
    # orden solo desempata cuando el emisor nunca presenta el tag combinado.
    ("total_debt",        list(TOTAL_DEBT_CONCEPTS), "USD"),
    # Annual health-screen inputs: keep current balances and noncurrent debt distinct.
    ("current_assets", ["AssetsCurrent"], "USD"),
    ("current_liabilities", ["LiabilitiesCurrent"], "USD"),
    ("long_term_debt", ["LongTermDebtNoncurrent"], "USD"),
    ("retained_earnings", ["RetainedEarningsAccumulatedDeficit"], "USD"),
    ("total_assets",      ["Assets"],                                                                               "USD"),
    ("total_liabilities", ["Liabilities"],                                                                          "USD"),
    # StockholdersEquity = patrimonio atribuible a la matriz; la variante
    # "IncludingPortionAttributableToNoncontrollingInterest" consolida los
    # intereses minoritarios. Son MAGNITUDES DISTINTAS: mezclarlas hacia que el
    # balance cuadre por la diferencia de NCI. Se usa la de la matriz; la otra
    # solo rellena huecos (SCOPE_PRIORITY_METRICS), aunque se presente despues.
    ("total_equity",      ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], "USD"),
    ("goodwill",          ["Goodwill"],                                                                              "USD"),
    # Componentes del NOI de un REIT (net operating income = ingresos por
    # arrendamiento - gastos operativos de los inmuebles - impuestos sobre
    # inmuebles). El NOI no es un concepto us-gaap: se DERIVA en el modelo
    # fundamental a partir de estos tres hechos reportados (Camden FY2024:
    # 1.543,8 - 365,7 - 193,1 = 985,0 M$).
    ("lease_income",      ["OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue"],            "USD"),
    ("property_operating_expense", ["DirectCostsOfLeasedAndRentedPropertyOrEquipment"],                            "USD"),
    ("real_estate_tax_expense", ["RealEstateTaxExpense"],                                                           "USD"),
    # Plusvalías por venta de inmuebles: se restan del beneficio para el FFO (NAREIT) de un REIT
    # (Camden FY2025: GainLossOnDispositionOfAssets 260,9 M$ → FFO = 384,5 + 611,0 − 260,9 = 734,6 M$).
    ("gain_on_sale_real_estate", ["GainsLossesOnSalesOfInvestmentRealEstate", "GainLossOnSaleOfProperties",
                                  "GainLossOnDispositionOfAssets", "GainLossOnDispositionOfAssets1"],             "USD"),
    # Partidas no recurrentes que el emisor ETIQUETA (no se infiere ninguna): cargos
    # de reestructuracion y deterioros (gasto, positivo) y plusvalia/minusvalia por
    # venta de un negocio (con signo). Las lee non_recurring_service.
    ("restructuring_charges", ["RestructuringCharges"],                                                              "USD"),
    ("goodwill_impairment", ["GoodwillImpairmentLoss"],                                                              "USD"),
    ("asset_impairment", ["AssetImpairmentCharges", "ImpairmentOfLongLivedAssetsHeldForUse"],                        "USD"),
    ("gain_on_sale_business", ["GainLossOnSaleOfBusiness", "GainLossOnDispositionOfBusiness"],                       "USD"),
    # Puente EV -> equity del DCF: patrimonio de minoritarios (NCI) y valor de
    # las preferentes. Saldos de balance (instantes).
    ("minority_interest", ["MinorityInterest"],                                                                     "USD"),
    # beneficio de los minoritarios: con él, la parte del accionista de los flujos consolidados (metodo-1)
    ("net_income_minority", ["NetIncomeLossAttributableToNoncontrollingInterest"],                                  "USD"),
    ("preferred_stock",   ["PreferredStockValue", "PreferredStockValueOutstanding"],                               "USD"),
    ("intangible_assets", SEC_INTANGIBLE_COMPONENTS,                                                                "USD"),
    ("operating_lease_liabilities", ["OperatingLeaseLiability", "OperatingLeaseLiabilityNoncurrent"],                "USD"),
    ("operating_cash_flow", ["NetCashProvidedByUsedInOperatingActivities"],                                         "USD"),
    ("capital_expenditure", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
                             "PaymentsToAcquireOtherPropertyPlantAndEquipment"],                                        "USD"),
    # Leases financieros nuevos del periodo (adiciones de RoU): complemento del capex en
    # efectivo para flujos de inversión tipo hyperscalers (distinción cash capex vs leases).
    ("finance_lease_additions", ["RightOfUseAssetObtainedInExchangeForFinanceLeaseLiability"], "USD"),
    # Orden = alcance, de más amplio a más estrecho (SCOPE_PRIORITY_METRICS):
    # ``Depreciation`` es solo la del inmovilizado material y únicamente
    # rellena un ejercicio sin D&A completa (UNH: 1.000 M frente a 4.361 M).
    ("depreciation_amortization", ["DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet",
                                   "DepreciationAndAmortization", "Depreciation"],                                                                  "USD"),
    # Signo CONTRARIO al del flujo de caja (+ = el circulante sube y consume
    # caja): _merge_for_metric lo niega para guardar el signo de FMP
    # changeInWorkingCapital (ver SEC_CASH_FLOW_SIGN_FLIPPED_METRICS).
    ("change_in_working_capital", ["IncreaseDecreaseInOperatingCapital"], "USD"),
    ("common_stock_repurchased", ["PaymentsForRepurchaseOfCommonStock", "StockRepurchasedDuringPeriodValue"], "USD"),
    ("common_stock_issued", ["ProceedsFromIssuanceOfCommonStock", "StockIssuedDuringPeriodValueNewIssues"], "USD"),
    ("shares_repurchased", ["StockRepurchasedDuringPeriodShares"], "shares"),
    ("stock_based_compensation", ["ShareBasedCompensation"], "USD"),
    ("dividends_paid",    ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],                                "USD"),
    ("acquisitions",      ["PaymentsToAcquireBusinessesNetOfCashAcquired", "PaymentsToAcquireBusinessesGross"],      "USD"),
    # Drivers obligatorios de los marcos de tesis que SI estan en us-gaap y no
    # se leian (la tesis los daba por ausentes con el dato en el 10-K):
    # - aseguradoras: primas devengadas netas (Chubb FY2025: 53.014 M$);
    # - espacio/defensa: cartera contratada = obligaciones de desempeno
    #   pendientes (ASC 606), que es la cifra que Rocket Lab publica como
    #   «backlog» (FY2025: 1.847,3 M$). Es un saldo (instantaneo).
    ("earned_premiums",   ["PremiumsEarnedNet"],                                                                    "USD"),
    ("backlog",           ["RevenueRemainingPerformanceObligation"],                                                "USD"),
]


# IFRS (ESEF) -> metricas internas. Mismo contrato que SEC con una diferencia
# que importa: aqui los snapshots no llevan fecha de presentacion, asi que no
# hay nada honesto con lo que ordenar dos tags y gana el primero declarado. Los
# tags que NO son alias sino partes disjuntas de un total (capex desagregado)
# se suman, y un total yaAgglomerado nunca se suma con sus propias partes; ver
# ESEF_PART_CONCEPTS y ESEF_SUPERSET_CONCEPTS. Solo conceptos verificados en
# los snapshots reales de los 6 emisores reviewed (24-25/9); ampliado 25/9 con
# componentes de deuda verificados en 105 emisores (27+ con
# CurrentFinancialLiabilities). Hueco honesto: shares_diluted (ninguno de los 6
# reviewed trae WeightedAverageNumberOfShares en base scope). EBITDA no es tag
# IFRS estandar: se deriva como operating_income + D&A en _derive_esef_metrics
# (no aplica a bancos sin beneficio operativo, p.ej. SAN).
# Emisores extranjeros que presentan a la SEC en IFRS (40-F canadienses como
# Brookfield BN, 20-F en IFRS): companyfacts trae SOLO la taxonomia
# ``ifrs-full`` y la lectura us-gaap los dejaba con 0 hechos y la tesis
# «sin datos suficientes» (27/10/2026). Misma estructura que SEC_METRIC_MAP
# y mismas reglas de admision (ancla de filing, 300-380 dias, fp=FY); solo
# cambian los conceptos. Se usa si el filer no trae hechos financieros mapeados en us-gaap.
# Semantica alineada con us-gaap: beneficio y patrimonio ATRIBUIBLES a la
# dominante (NetIncomeLoss/StockholdersEquity), nunca el total con
# minoritarios (ProfitLoss/Equity), que en un holding como BN es ~2,5x.
SEC_IFRS_DEBT_CONCEPTS = ("Borrowings",)
SEC_IFRS_METRIC_MAP: list[tuple[str, list[str], str]] = [
    ("revenue",           ["Revenue", "RevenueFromContractsWithCustomers"],                            "USD"),
    ("gross_profit",      ["GrossProfit"],                                                             "USD"),
    ("operating_income",  ["ProfitLossFromOperatingActivities"],                                       "USD"),
    ("income_before_tax", ["ProfitLossBeforeTax"],                                                     "USD"),
    ("income_tax_expense", ["IncomeTaxExpenseContinuingOperations"],                                   "USD"),
    # EBITDA por componentes (app.valuation.ebitda_components) cuando no hay resultado operativo etiquetado
    ("net_income_total", ["ProfitLoss"],                                                               "USD"),
    ("finance_income_cost", ["FinanceIncomeCost"],                                                     "USD"),
    ("interest_expense",  ["InterestExpense", "FinanceCosts"],                                         "USD"),
    ("net_income",        ["ProfitLossAttributableToOwnersOfParent"],                                  "USD"),
    ("eps_diluted",       ["DilutedEarningsLossPerShare"],                                             "USD/share"),
    # IAS 33: AdjustedWeightedAverageShares = media ponderada DILUIDA.
    ("shares_diluted",    ["AdjustedWeightedAverageShares"],                                           "shares"),
    ("total_assets",      ["Assets"],                                                                  "USD"),
    ("total_liabilities", ["Liabilities"],                                                             "USD"),
    ("total_equity",      ["EquityAttributableToOwnersOfParent"],                                      "USD"),
    # Balance y SBC con el concepto IFRS estándar (regla 23): sin ellos el F-score de Piotroski y la Z de Altman
    # de los 20-F/40-F quedaban sin liquidez ni fondo de maniobra (TSM, CNQ: «current_assets: N/D»).
    ("current_assets",    ["CurrentAssets"],                                                           "USD"),
    ("current_liabilities", ["CurrentLiabilities"],                                                    "USD"),
    ("retained_earnings", ["RetainedEarnings"],                                                        "USD"),
    ("goodwill",          ["Goodwill"],                                                                "USD"),
    ("intangible_assets", ["IntangibleAssetsOtherThanGoodwill"],                                       "USD"),
    # IFRS 2: el ajuste del estado de flujos (lo mismo que ShareBasedCompensation en US GAAP) y, si no, el gasto
    # con empleados de la nota (BN). CNQ 2025: 180 M CAD en los dos.
    ("stock_based_compensation", ["AdjustmentsForSharebasedPayments",
                                  "ExpenseFromSharebasedPaymentTransactionsWithEmployees"],           "USD"),
    # Minoritarios (IAS 1.54q / 81B): sin ellos el puente EV → capital no los restaba (BN, 40-F).
    ("minority_interest", ["NoncontrollingInterests"],                                                 "USD"),
    ("net_income_minority", ["ProfitLossAttributableToNoncontrollingInterests"],                       "USD"),
    # Pasivos por arrendamiento (NIIF 16): en un filer IFRS van en la deuda del EV
    # (su EBITDA ya excluye los alquileres). CNQ 2025: 373 + 2.733 = 3.106 M CAD;
    # BN solo etiqueta el total (LeaseLiabilities 9.201 M).
    ("lease_liabilities", ["LeaseLiabilities"],                                                         "USD"),
    ("lease_liabilities_current", ["CurrentLeaseLiabilities"],                                          "USD"),
    ("lease_liabilities_noncurrent", ["NoncurrentLeaseLiabilities"],                                    "USD"),
    ("cash_and_equivalents", ["CashAndCashEquivalents"],                                               "USD"),
    ("short_term_investments", ["ShorttermDepositsNotClassifiedAsCashEquivalents"],                     "USD"),
    ("operating_cash_flow", ["CashFlowsFromUsedInOperatingActivities"],                                "USD"),
    ("capital_expenditure", ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"],    "USD"),
    # Sin el total en la cuenta de resultados, el ajuste del estado de flujos (CNQ, BN lo etiquetan) y, detrás,
    # depreciación + amortización del MISMO filing (regla 20, with_derived_ifrs_depreciation_amortisation; TSM).
    ("depreciation_amortization", ["DepreciationAndAmortisationExpense",
                                   "AdjustmentsForDepreciationAndAmortisationExpense"],               "USD"),
    ("dividends_paid",    ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid"],          "USD"),
    ("acquisitions",      ["CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities"], "USD"),
    ("common_stock_repurchased", ["PaymentsToAcquireOrRedeemEntitysShares"],                            "USD"),
    # Deuda financiera total (IAS 32/IFRS 7: «Borrowings» = corriente + no corriente; CNQ FY2025:
    # 441 + 16.176 = 16.617 M CAD). Sin ella la deuda neta salía 0 con aviso.
    ("total_debt",        list(SEC_IFRS_DEBT_CONCEPTS),                                                "USD"),
]

# Conceptos de minoritarios (IAS 1.81B/54q). Que el filer no etiquete NINGUNO no prueba que no tenga
# minoritarios (#4775 lo daba por hecho: CNQ, 40-F, solo etiqueta ProfitLoss/Equity). ProfitLoss y Equity
# solo pasan a atribuibles con una señal POSITIVA de minoritarios = 0: el concepto NCI etiquetado a 0, o la
# línea atribuible a la dominante igual al total. Sin señal, el total se guarda como total
# (net_income_total / total_equity_total) y lo atribuible queda «no verificable».
# Con minoritarios (BN) el respaldo NO se activa: el total sería ~2,5x lo del accionista.
SEC_IFRS_NCI_CONCEPTS = (
    "ProfitLossAttributableToNoncontrollingInterests",
    "NoncontrollingInterests",
    "EquityAttributableToNoncontrollingInterests",
    "ComprehensiveIncomeAttributableToNoncontrollingInterests",
)
SEC_IFRS_NO_NCI_FALLBACKS = {"net_income": "ProfitLoss", "total_equity": "Equity"}
# Sin señal de minoritarios: el patrimonio total se guarda aparte (net_income_total ya está en el mapa).
SEC_IFRS_UNVERIFIED_TOTALS = [("total_equity_total", ["Equity"], "USD")]
ATTRIBUTABLE_UNVERIFIED = ("atribuible no verificable: el emisor solo etiqueta el total (ProfitLoss/Equity) y "
                           "ninguna señal (minoritarios etiquetados a 0 o línea atribuible a la dominante) "
                           "prueba que no haya minoritarios")


def _has_mapped_sec_facts(facts: dict[str, Any]) -> bool:
    """Una taxonomía US GAAP incidental no equivale a estados financieros.

    Solo decide si conservar US GAAP cuando hay IFRS alternativo. No mezcla
    taxonomías ni da prioridad a un ticker o a una fecha concreta.
    """
    return any(
        row.get("val") is not None
        for _metric, concepts, _unit in SEC_METRIC_MAP
        for concept in concepts
        for rows in ((facts.get(concept) or {}).get("units") or {}).values()
        for row in rows
    )


def _ifrs_annual_values(ifrs_facts: dict[str, Any], concept: str) -> dict[tuple[str, str], float]:
    """{(inicio, fin): valor} de los hechos anuales (FY) de un concepto IFRS, en cualquier unidad."""
    out: dict[tuple[str, str], float] = {}
    for rows in ((ifrs_facts.get(concept) or {}).get("units") or {}).values():
        for row in rows or []:
            if row.get("fp") == "FY" and row.get("start") and row.get("end") and row.get("val") is not None:
                out[(str(row["start"]), str(row["end"]))] = float(row["val"])
    return out


def _ifrs_concept_values(ifrs_facts: dict[str, Any], concept: str) -> list[float]:
    """Todos los valores de un concepto IFRS (flujo o saldo), en cualquier unidad."""
    return [float(row["val"]) for rows in ((ifrs_facts.get(concept) or {}).get("units") or {}).values()
            for row in rows or [] if row.get("val") is not None]


def _ifrs_parent_differs_from_total(ifrs_facts: dict[str, Any]) -> bool:
    """Hay minoritarios aunque no se etiqueten como tales: el beneficio atribuible a la dominante
    (ProfitLossAttributableToOwnersOfParent) difiere del total (ProfitLoss) en algún ejercicio común
    (BN 40-F FY2025: 1.307 M frente a 3.235 M). Entonces Equity también incluye minoritarios."""
    parent = _ifrs_annual_values(ifrs_facts, "ProfitLossAttributableToOwnersOfParent")
    total = _ifrs_annual_values(ifrs_facts, "ProfitLoss")
    return any(abs(parent[k] - total[k]) > 0.5 for k in parent.keys() & total.keys())


def ifrs_nci_signal(ifrs_facts: dict[str, Any]) -> tuple[str, str]:
    """(«nci», «cero» o «sin_senal», motivo): qué prueban los hechos IFRS del filer sobre sus minoritarios."""
    tagged = [c for c in SEC_IFRS_NCI_CONCEPTS if ifrs_facts.get(c)]
    if tagged:
        values = [v for c in tagged for v in _ifrs_concept_values(ifrs_facts, c)]
        if values and all(abs(v) <= 0.5 for v in values):
            return "cero", f"minoritarios etiquetados a 0 ({', '.join(tagged)})"
        return "nci", f"minoritarios etiquetados ({', '.join(tagged)})"
    if _ifrs_parent_differs_from_total(ifrs_facts):
        return "nci", "beneficio atribuible a la dominante distinto del total"
    parent = _ifrs_annual_values(ifrs_facts, "ProfitLossAttributableToOwnersOfParent")
    total = _ifrs_annual_values(ifrs_facts, "ProfitLoss")
    if parent.keys() & total.keys():
        return "cero", "beneficio atribuible a la dominante igual al total en todos los ejercicios comunes"
    return "sin_senal", ATTRIBUTABLE_UNVERIFIED


def sec_ifrs_metric_map_for(ifrs_facts: dict[str, Any]) -> list[tuple[str, list[str], str]]:
    """SEC_IFRS_METRIC_MAP para ESTE filer: ProfitLoss/Equity pasan a atribuibles solo con una señal
    positiva de minoritarios = 0; sin señal, el patrimonio total se guarda como total_equity_total."""
    signal, _why = ifrs_nci_signal(ifrs_facts)
    if signal == "nci":
        return SEC_IFRS_METRIC_MAP
    if signal == "sin_senal":
        return [*SEC_IFRS_METRIC_MAP, *SEC_IFRS_UNVERIFIED_TOTALS]
    return [(m, [*concepts, SEC_IFRS_NO_NCI_FALLBACKS[m]] if m in SEC_IFRS_NO_NCI_FALLBACKS else concepts, unit)
            for m, concepts, unit in SEC_IFRS_METRIC_MAP]


# Version de las REGLAS de ingesta ESEF; forma parte de la huella del
# snapshot (esef_snapshot_fingerprint). Hay que subirla cuando cambie
# cualquier regla que altere el resultado de reingerir el MISMO snapshot
# (ESEF_METRIC_MAP, fusion de alias, cuarentena, derivadas): sin subirla,
# un emisor cuyo snapshot no cambia nunca recogeria la regla nueva.
# 2 (8-nov-2026): ``acquisitions`` (CashFlowsUsedInObtainingControlOfSubsidiaries…) y recompras
# (PaymentsToAcquireOrRedeemEntitysShares).
# 3 (8-nov-2026): ``net_income`` = beneficio atribuible a la dominante (ProfitLoss solo de respaldo) y
# ``shares_diluted`` = AdjustedWeightedAverageShares cuando el emisor la etiqueta (sin derivar).
# 4 (8-nov-2026): ``net_income_total`` (ProfitLoss) y ``finance_income_cost`` (EBITDA por componentes).
# 5 (8-nov-2026): ``minority_interest`` (NoncontrollingInterests) y ``net_income_minority``.
# 6 (9-nov-2026): extensiones ancladas (xbrl_extension_map).
# 7 (11-nov-2026): activo y pasivo corriente y reservas (current_assets, …).
# 8 (11-nov-2026): deuda corriente desde ShorttermBorrowings + CurrentPortionOfLongtermBorrowings.
# 9 (11-nov-2026): remuneración en acciones (stock_based_compensation) con los mismos conceptos que el mapa IFRS
#    de los 20-F (AdjustmentsForSharebasedPayments, ExpenseFromSharebasedPaymentTransactionsWithEmployees).
# 10 (15-dic-2026): deuda ESEF completa: Borrowings (total y corriente/no corriente) y LeaseLiabilities (total)
#    entran en el mapa; total_debt suma borrowings + arrendamientos IFRS 16 cuando la base es borrowings,
#    net_debt se deriva (total_debt - caja, paridad SEC/FMP) y la cobertura por ejercicio queda en
#    document.metadata_["esef_debt_coverage"]. Sin esto ND/EBITDA no aplicaba a Europa pese a haber
#    deuda, caja y EBITDA en el mismo filing.
# 11 (19-dic-2026): el BPA basico ESEF se guarda como eps_basic; antes rellenaba eps_diluted en los
#    ejercicios sin BPA diluido y Finanzas lo pintaba como diluido mientras la dilucion solo tenia
#    acciones basicas derivadas (esef_shares ya separaba ambas vias).
ESEF_INGESTION_RULES_VERSION = 11  # v11 (19-dic-2026): BPA basico en eps_basic, nunca como eps_diluted

ESEF_METRIC_MAP: list[tuple[str, list[str], str]] = [
    # RevenueFromContractsWithCustomers: emisores que solo etiquetan la cifra
    # IFRS 15 (Basic-Fit FY2025: 1.420,5 M, sin ifrs-full:Revenue ese ano).
    # Va DETRAS: si el filing da Revenue, manda Revenue; si ambos discrepan en
    # un periodo, _merge_esef_periods lo rechaza como ambiguo.
    ("revenue",           ["ifrs-full:Revenue", "ifrs-full:RevenueFromInterest",
                           "ifrs-full:RevenueFromContractsWithCustomers"],                               "iso4217:EUR"),
    # Beneficio ATRIBUIBLE a la dominante primero (como en us-gaap y en el mapa IFRS de la SEC); el total con
    # minoritarios solo si el emisor no lo desglosa. Eurofins 2024: 367,6 M frente a 405,5 M; las acciones
    # derivadas (beneficio / BPA diluido) salían 194 M en vez de 176 M.
    ("net_income",        ["ifrs-full:ProfitLossAttributableToOwnersOfParent", "ifrs-full:ProfitLoss"],  "iso4217:EUR"),
    ("operating_income",  ["ifrs-full:ProfitLossFromOperatingActivities"],                               "iso4217:EUR"),
    ("gross_profit",      ["ifrs-full:GrossProfit"],                                                     "iso4217:EUR"),
    ("income_before_tax", ["ifrs-full:ProfitLossBeforeTax"],                                             "iso4217:EUR"),
    ("income_tax_expense", ["ifrs-full:IncomeTaxExpenseContinuingOperations"],                           "iso4217:EUR"),
    ("net_income_total", ["ifrs-full:ProfitLoss"],                                                        "iso4217:EUR"),
    ("finance_income_cost", ["ifrs-full:FinanceIncomeCost"],                                              "iso4217:EUR"),
    ("interest_expense",  ["ifrs-full:InterestExpense", "ifrs-full:FinanceCosts"],                       "iso4217:EUR"),
    ("depreciation_amortization", ["ifrs-full:DepreciationAndAmortisationExpense",
                                   "ifrs-full:AdjustmentsForDepreciationAndAmortisationExpense"],        "iso4217:EUR"),
    # BPA diluido y basico son magnitudes distintas (IAS 33): el basico no
    # rellena eps_diluted (paridad con SEC_IFRS_METRIC_MAP y esef_shares).
    ("eps_diluted",       ["ifrs-full:DilutedEarningsLossPerShare"],                                          "iso4217:EUR/xbrli:shares"),
    ("eps_basic",         ["ifrs-full:BasicEarningsLossPerShare"],                                            "iso4217:EUR/xbrli:shares"),
    ("total_assets",      ["ifrs-full:Assets"],                                                          "iso4217:EUR"),
    ("total_liabilities", ["ifrs-full:Liabilities"],                                                     "iso4217:EUR"),
    ("total_equity",      ["ifrs-full:EquityAttributableToOwnersOfParent", "ifrs-full:Equity"],          "iso4217:EUR"),
    # Balance corriente y reservas (los mismos conceptos que lee SEC_IFRS_METRIC_MAP para los 20-F/40-F): sin
    # ellos ningún emisor europeo tenía la señal de liquidez de Piotroski ni Altman Z'' (Intertek FY2025,
    # Eurofins FY2024 los etiquetan). Solo el total consolidado (sin dimensiones), nunca partes.
    ("current_assets",    ["ifrs-full:CurrentAssets"],                                                   "iso4217:EUR"),
    ("current_liabilities", ["ifrs-full:CurrentLiabilities"],                                            "iso4217:EUR"),
    ("retained_earnings", ["ifrs-full:RetainedEarnings"],                                                "iso4217:EUR"),
    ("minority_interest", ["ifrs-full:NoncontrollingInterests"],                                          "iso4217:EUR"),
    ("net_income_minority", ["ifrs-full:ProfitLossAttributableToNoncontrollingInterests"],                "iso4217:EUR"),
    ("cash_and_equivalents", ["ifrs-full:CashAndCashEquivalents"],                                       "iso4217:EUR"),
    # Depositos a plazo fuera de equivalentes de caja (IAS 7): el puente de la
    # deuda neta los resta solo si la deuda neta resuelta es deuda - caja.
    ("short_term_investments", ["ifrs-full:ShorttermDepositsNotClassifiedAsCashEquivalents"],          "iso4217:EUR"),
    # Componentes de deuda financiera (no alias: partes disjuntas del pasivo
    # financiero). total_debt se DERIVE como suma declarada en _derive_esef_metrics.
    # Prestamos/bonos como alias de los pasivos financieros: muchos emisores no
    # etiquetan Current/NoncurrentFinancialLiabilities y si sus prestamos
    # (Basic-Fit FY2025: 294,2 M corriente + 932,6 M no corriente). Solo los
    # conceptos TOTALES de cada plazo; nunca partes sueltas.
    # Sin total corriente etiquetado, sus dos partes disjuntas (ESEF_PART_CONCEPTS): préstamos a corto y la parte
    # corriente de la deuda a largo. Intertek FY2025 solo etiqueta ShorttermBorrowings (163,6 M£) y salía sin deuda.
    ("financial_liabilities_current", ["ifrs-full:CurrentFinancialLiabilities",
                                       "ifrs-full:CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings",
                                       "ifrs-full:ShorttermBorrowings",
                                       "ifrs-full:CurrentPortionOfLongtermBorrowings"],
                                                                                                        "iso4217:EUR"),
    ("financial_liabilities_noncurrent", ["ifrs-full:NoncurrentFinancialLiabilities",
                                          "ifrs-full:NoncurrentPortionOfNoncurrentBorrowings",
                                          "ifrs-full:LongtermBorrowings"],                              "iso4217:EUR"),
    ("lease_liabilities_current", ["ifrs-full:CurrentLeaseLiabilities"],                                  "iso4217:EUR"),
    ("lease_liabilities_noncurrent", ["ifrs-full:NoncurrentLeaseLiabilities"],                            "iso4217:EUR"),
    # Totales etiquetados por el emisor (paridad con SEC_IFRS_METRIC_MAP): quien solo etiqueta
    # Borrowings / LeaseLiabilities sin desglose corriente/no corriente quedaba sin deuda total.
    # borrowings_current/noncurrent se guardan aparte de financial_liabilities_* porque la
    # composición de total_debt depende de la base: sobre borrowings los arrendamientos IFRS 16
    # se SUMAN (son deuda con coste y el EBITDA post-IFRS 16 ya excluye el alquiler); sobre
    # Current/NoncurrentFinancialLiabilities NO, porque esa línea puede ya llevarlos dentro
    # según la presentación del emisor y sumarlos duplicaría. Ver _derive_esef_metrics.
    ("borrowings_total", ["ifrs-full:Borrowings"],                                                        "iso4217:EUR"),
    ("borrowings_current", ["ifrs-full:CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings",
                            "ifrs-full:ShorttermBorrowings",
                            "ifrs-full:CurrentPortionOfLongtermBorrowings"],                              "iso4217:EUR"),
    ("borrowings_noncurrent", ["ifrs-full:NoncurrentPortionOfNoncurrentBorrowings",
                               "ifrs-full:LongtermBorrowings"],                                           "iso4217:EUR"),
    ("lease_liabilities", ["ifrs-full:LeaseLiabilities"],                                                 "iso4217:EUR"),
    ("operating_cash_flow", ["ifrs-full:CashFlowsFromUsedInOperatingActivities"],                        "iso4217:EUR"),
    ("capital_expenditure", ["ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                             "ifrs-full:PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
                             # Concepto combinado estandar IFRS (PP&E + intangibles + otras no
                             # corrientes): lo usan emisores que no desagregan el capex, p.ej. REP.
                             "ifrs-full:PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwillInvestmentPropertyAndOtherNoncurrentAssets"],
                                                                                                        "iso4217:EUR"),
    ("dividends_paid",    ["ifrs-full:DividendsPaidClassifiedAsFinancingActivities"],                    "iso4217:EUR"),
    ("acquisitions",      ["ifrs-full:CashFlowsUsedInObtainingControlOfSubsidiariesOrOtherBusinessesClassifiedAsInvestingActivities"],
                                                                                                        "iso4217:EUR"),
    ("common_stock_repurchased", ["ifrs-full:PaymentsToAcquireOrRedeemEntitysShares"],                 "iso4217:EUR"),
    # Remuneración en acciones: los mismos conceptos y el mismo orden que SEC_IFRS_METRIC_MAP (20-F/40-F). Solo el
    # total consolidado sin dimensiones (los movimientos de patrimonio por componente, IncreaseDecreaseThrough…,
    # no son el gasto). Intertek FY2025: AdjustmentsForSharebasedPayments 24,3 M£. Un concepto propio que mezcla el
    # gasto con otros costes (Eurofins: SBC + costes de adquisición) no entra: no es la cifra.
    ("stock_based_compensation", ["ifrs-full:AdjustmentsForSharebasedPayments",
                                  "ifrs-full:ExpenseFromSharebasedPaymentTransactionsWithEmployees"],    "iso4217:EUR"),
]



_NAME_STOPWORDS = frozenset({
    "INC", "SA", "S.A", "NV", "N.V", "PLC", "COMPANY", "GROUP", "THE", "DE",
    "LA", "EL", "Y", "S", "A", "HOLDING", "HOLDINGS", "CORP", "CORPORATION",
    "LTD", "LIMITED", "PUBLIC", "SOCIEDAD", "ANONIMA", "AKTIENGESELLSCHAFT",
    "AG", "SE", "SPA", "S.P.A", "OYS", "AB", "ASA", "BV", "B.V", "(OTC)",
})


def _name_tokens(name: str | None) -> set[str]:
    """Tokens significativos de un nombre legal: mayusculas, SIN ACENTOS (la
    Company puede decir «Telefónica» y el filing «TELEFONICA SA»: sin plegar
    diacriticos la guardia bloquearia una identidad legitima), sin signos ni
    formas societarias (SA/NV/PLC/Inc...)."""
    import unicodedata

    if not name:
        return set()
    raw = "".join(
        c for c in unicodedata.normalize("NFKD", str(name).upper())
        if not unicodedata.combining(c)
    )
    for ch in ".,()/&-":
        raw = raw.replace(ch, " ")
    return {w for w in raw.split() if len(w) > 2 and w not in _NAME_STOPWORDS}


def _name_identity_ok(company_name: str | None, candidate_name: str | None) -> bool:
    """Prueba de identidad por nombre entre la Company y un nombre del emisor.

    Pasa si comparten >=2 tokens significativos, o si TODOS los tokens de la
    Company estan contenidos en el candidato (nombre corto legitimo:
    «Telefónica» dentro de «TELEFONICA SA», «Kerry Group plc» dentro de
    «KERRY GROUP PLC»). Un solo token compartido con tokens sueltos a ambos
    lados NO basta: «Kerry Logistics Network» comparte «KERRY» con
    «KERRY GROUP PLC» y es otra empresa (objecion del auditor, 2026-10-19).
    Sin tokens en alguno de los dos lados no hay prueba: mismatch."""
    a, b = _name_tokens(company_name), _name_tokens(candidate_name)
    if not a or not b:
        return False
    return len(a & b) >= 2 or a <= b

# ESEF: concepts that are disjoint PARTS of one total. A filer that discloses
# capex disaggregated reports PP&E and intangibles separately, and taking the
# first alias that reports leaves half the capex out: FCF that is too high and a
# DCF that is too generous. These are added up per period.
ESEF_PART_CONCEPTS: dict[str, list[str]] = {
    "capital_expenditure": [
        "ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
        "ifrs-full:PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
    ],
    # La taxonomía IFRS desglosa CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings en estas dos partes
    # disjuntas. El total etiquetado (o CurrentFinancialLiabilities) siempre manda; si falta una parte que el
    # emisor SÍ etiqueta en otro ejercicio, el periodo queda incompleto (N/D), nunca se toma la otra como total.
    "financial_liabilities_current": [
        "ifrs-full:ShorttermBorrowings",
        "ifrs-full:CurrentPortionOfLongtermBorrowings",
    ],
    # Las mismas dos partes disjuntas para la base borrowings de total_debt.
    "borrowings_current": [
        "ifrs-full:ShorttermBorrowings",
        "ifrs-full:CurrentPortionOfLongtermBorrowings",
    ],
}
# ESEF: concepts that ALREADY include the parts above. Summing a total with its
# own components is the double count this table prevents: a filer that tags the
# combined concept (REP) is taken at its word, and only filers that disclose
# the parts get them added up.
ESEF_SUPERSET_CONCEPTS: dict[str, list[str]] = {
    "capital_expenditure": [
        "ifrs-full:PurchaseOfPropertyPlantAndEquipmentIntangibleAssetsOtherThanGoodwill"
        "InvestmentPropertyAndOtherNoncurrentAssets",
    ],
}

# Metricas que la via FMP combina entre si (FCF = OCF + capex, margen = FCF /
# revenue, net debt = deuda - caja). Se indexan por (metrica, fiscal_year) en
# una sola lectura: cada par se resuelve dentro de SU ano, nunca tomando el
# "ultimo" de cada metrica por separado.
DERIVED_PAIR_METRICS: tuple[str, ...] = (
    "revenue",
    "operating_cash_flow",
    "capital_expenditure",
    "free_cash_flow",
    "fcf_margin",
    "total_debt",
    "cash_and_equivalents",
    "net_debt",
    "revenue_growth",
)


#: Concepto sintético (no existe en la taxonomía): inversiones a corto DERIVADAS del total combinado menos la caja.
DERIVED_SHORT_TERM_INVESTMENTS = "CashCashEquivalentsAndShortTermInvestmentsLessCashAndCashEquivalents"
_STRICT_CASH = "CashAndCashEquivalentsAtCarryingValue"
_COMBINED_CASH = "CashCashEquivalentsAndShortTermInvestments"


def _known_filing_accession(entry: dict[str, Any]) -> str | None:
    """Textual filing identity for derivation, never an unknown/missing marker."""
    accession = entry.get("accn")
    if not isinstance(accession, str) or not accession.strip():
        return None
    accession = accession.strip()
    if accession.lower() in {"none", "null", "unknown", "n/a", "n/d", "-"}:
        return None
    return accession


def with_derived_short_term_investments(
    facts: dict[str, Any], metric_map: list[tuple[str, list[str], str]],
) -> tuple[dict[str, Any], list[tuple[str, list[str], str]]]:
    """Inversiones a corto = total combinado caja + inversiones − caja estricta, cuando faltan como concepto.

    Muchos emisores presentan en el balance «Cash and cash equivalents» y «Marketable securities» con el
    subtotal ``CashCashEquivalentsAndShortTermInvestments``, pero etiquetan los valores con un concepto que
    no distingue corto de largo (``AvailableForSaleSecuritiesDebtSecurities``: ABCL 2T-2026, 420,0 M$ fuera de
    una caja de 120,1 M$). Esos 420 M$ son liquidez del runway. Regla general y conservadora:

    - solo con los DOS hechos en el MISMO filing (``accn`` conocido), cierre (``end``) y unidad;
    - solo para cierres sin ningún concepto explícito de la métrica (el explícito siempre gana);
    - solo si la diferencia es positiva (si el total es la propia caja, no hay inversiones que añadir).

    Devuelve una copia superficial de los hechos con el concepto sintético
    :data:`DERIVED_SHORT_TERM_INVESTMENTS` y el mapa con ese concepto AL FINAL de la lista de la métrica. Puro.
    """
    explicit: list[str] = []
    for metric, concepts, _unit in metric_map:
        if metric == "short_term_investments":
            explicit = [c for c in concepts if c != DERIVED_SHORT_TERM_INVESTMENTS]
    if not explicit or _COMBINED_CASH not in facts or _STRICT_CASH not in facts:
        return facts, metric_map
    covered = {str(e.get("end")) for c in explicit
               for entries in ((facts.get(c) or {}).get("units") or {}).values() for e in entries if isinstance(e, dict)}
    derived: dict[str, list[dict[str, Any]]] = {}
    for unit, combined in ((facts[_COMBINED_CASH] or {}).get("units") or {}).items():
        strict = {(_known_filing_accession(e), e.get("end")): e for e in ((facts[_STRICT_CASH] or {}).get("units") or {}).get(unit, [])
                  if isinstance(e, dict) and not e.get("start")}
        for e in combined:
            if not isinstance(e, dict) or e.get("start") or str(e.get("end")) in covered:
                continue
            accession = _known_filing_accession(e)
            if accession is None:
                continue
            cash = strict.get((accession, e.get("end")))
            total, part = _decimal(e.get("val")), _decimal(cash.get("val")) if cash else None
            if total is None or part is None or total - part <= 0:
                continue
            derived.setdefault(unit, []).append({**e, "val": float(total - part), "_derived_from": (
                f"{_COMBINED_CASH} {total} − {_STRICT_CASH} {part} (mismo filing {e.get('accn')})")})
    if not derived:
        return facts, metric_map
    out_facts = {**facts, DERIVED_SHORT_TERM_INVESTMENTS: {"units": derived}}
    out_map = [(m, [*cs, DERIVED_SHORT_TERM_INVESTMENTS] if m == "short_term_investments" else list(cs), u)
               for m, cs, u in metric_map]
    return out_facts, out_map


#: Concepto sintético (no existe en la taxonomía): pasivo por arrendamiento operativo TOTAL = no corriente + corriente.
DERIVED_OPERATING_LEASE_TOTAL = "OperatingLeaseLiabilityNoncurrentPlusCurrent"
_LEASE_TOTAL = "OperatingLeaseLiability"
_LEASE_NONCURRENT = "OperatingLeaseLiabilityNoncurrent"
_LEASE_CURRENT = "OperatingLeaseLiabilityCurrent"


def with_derived_operating_lease_total(
    facts: dict[str, Any], metric_map: list[tuple[str, list[str], str]],
) -> tuple[dict[str, Any], list[tuple[str, list[str], str]]]:
    """Pasivo por arrendamiento operativo total = no corriente + corriente del MISMO filing (regla 17).

    El 10-K etiqueta el total en la nota de arrendamientos (``OperatingLeaseLiability``), pero muchos 10-Q solo
    traen las dos líneas del balance: la no corriente (``OperatingLeaseLiabilityNoncurrent``) y la corriente
    (``OperatingLeaseLiabilityCurrent``). Con la no corriente como respaldo, el trimestre quedaba sin la parte
    corriente (META 3T 2026: 28.651 M$ frente a 28.651 + 2.522 = 31.173 M$; POOL: 231,1 frente a 351,9 M$), y el
    puente de la deuda neta restaba de menos. Regla general y conservadora:

    - solo con los DOS hechos en el MISMO filing (``accn`` conocido, no vacío ni marcador N/D),
      cierre (``end``) y unidad, y ambos ≥ 0;
    - solo para cierres sin el total explícito (el total presentado siempre gana);
    - sin la parte corriente etiquetada no se suma nada: queda la no corriente como hasta ahora.

    Devuelve una copia superficial con el concepto sintético :data:`DERIVED_OPERATING_LEASE_TOTAL` y el mapa con
    ese concepto JUSTO DETRÁS del total (antes de la no corriente sola). Puro.
    """
    if not any(m == "operating_lease_liabilities" and _LEASE_NONCURRENT in cs for m, cs, _u in metric_map):
        return facts, metric_map
    if _LEASE_NONCURRENT not in facts or _LEASE_CURRENT not in facts:
        return facts, metric_map
    covered = {str(e.get("end")) for entries in (((facts.get(_LEASE_TOTAL) or {}).get("units") or {}).values())
               for e in entries if isinstance(e, dict)}
    derived: dict[str, list[dict[str, Any]]] = {}

    for unit, noncurrent in ((facts[_LEASE_NONCURRENT] or {}).get("units") or {}).items():
        current = {(_known_filing_accession(e), e.get("end")): e for e in ((facts[_LEASE_CURRENT] or {}).get("units") or {}).get(unit, [])
                   if isinstance(e, dict) and not e.get("start")}
        for e in noncurrent:
            if not isinstance(e, dict) or e.get("start") or str(e.get("end")) in covered:
                continue
            accession = _known_filing_accession(e)
            if accession is None:
                continue
            cur = current.get((accession, e.get("end")))
            nc, cv = _decimal(e.get("val")), _decimal(cur.get("val")) if cur else None
            if nc is None or cv is None or nc < 0 or cv < 0:
                continue
            derived.setdefault(unit, []).append({**e, "val": float(nc + cv), "_derived_from": (
                f"{_LEASE_NONCURRENT} {nc} + {_LEASE_CURRENT} {cv} (mismo filing {e.get('accn')})")})
    if not derived:
        return facts, metric_map
    out_facts = {**facts, DERIVED_OPERATING_LEASE_TOTAL: {"units": derived}}
    out_map: list[tuple[str, list[str], str]] = []
    for m, cs, u in metric_map:
        if m == "operating_lease_liabilities" and DERIVED_OPERATING_LEASE_TOTAL not in cs:
            at = cs.index(_LEASE_NONCURRENT)
            cs = [*cs[:at], DERIVED_OPERATING_LEASE_TOTAL, *cs[at:]]
        out_map.append((m, list(cs), u))
    return out_facts, out_map


#: Concepto sintético (no existe en la taxonomía): amortizaciones totales IFRS = depreciación + amortización.
DERIVED_IFRS_DA = "DepreciationExpensePlusAmortisationExpense"
_IFRS_DA_TOTALS = ("DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense")
_IFRS_DEPRECIATION = "DepreciationExpense"
_IFRS_AMORTISATION = "AmortisationExpense"


def with_derived_ifrs_depreciation_amortisation(
    facts: dict[str, Any], metric_map: list[tuple[str, list[str], str]],
) -> tuple[dict[str, Any], list[tuple[str, list[str], str]]]:
    """Amortizaciones IFRS = ``DepreciationExpense`` + ``AmortisationExpense`` del MISMO filing (regla 20).

    Hay emisores IFRS que presentan a la SEC sin el total ``DepreciationAndAmortisationExpense`` ni el ajuste del
    estado de flujos: solo las dos partes de la nota de gastos por naturaleza (TSM 20-F 2024: depreciación
    653.610,5 + amortización 9.186,1 M TWD). Sin amortizaciones el EBITDA salía «—». Regla general y conservadora:

    - solo con los DOS hechos en el MISMO filing (``accn`` conocido), periodo (``start``–``end``) y unidad, ambos ≥ 0;
    - solo para periodos sin un total presentado (cualquiera de :data:`_IFRS_DA_TOTALS` gana siempre);
    - sin una de las dos partes no se suma nada (N/D como hasta ahora).

    Devuelve una copia superficial con :data:`DERIVED_IFRS_DA` y el mapa con ese concepto al FINAL de la lista de
    ``depreciation_amortization`` (detrás de los totales). Puro.
    """
    if not any(m == "depreciation_amortization" and _IFRS_DA_TOTALS[0] in cs for m, cs, _u in metric_map):
        return facts, metric_map
    if _IFRS_DEPRECIATION not in facts or _IFRS_AMORTISATION not in facts:
        return facts, metric_map
    covered = {(str(e.get("start")), str(e.get("end")))
               for concept in _IFRS_DA_TOTALS
               for entries in (((facts.get(concept) or {}).get("units") or {}).values())
               for e in entries if isinstance(e, dict)}
    derived: dict[str, list[dict[str, Any]]] = {}
    for unit, depreciation in ((facts[_IFRS_DEPRECIATION] or {}).get("units") or {}).items():
        amortisation = {(_known_filing_accession(e), e.get("start"), e.get("end")): e
                        for e in ((facts[_IFRS_AMORTISATION] or {}).get("units") or {}).get(unit, [])
                        if isinstance(e, dict) and e.get("start")}
        for e in depreciation:
            if not isinstance(e, dict) or not e.get("start") or (str(e.get("start")), str(e.get("end"))) in covered:
                continue
            accession = _known_filing_accession(e)
            if accession is None:
                continue
            am = amortisation.get((accession, e.get("start"), e.get("end")))
            dep, amv = _decimal(e.get("val")), _decimal(am.get("val")) if am else None
            if dep is None or amv is None or dep < 0 or amv < 0:
                continue
            derived.setdefault(unit, []).append({**e, "val": float(dep + amv), "_derived_from": (
                f"{_IFRS_DEPRECIATION} {dep} + {_IFRS_AMORTISATION} {amv} (mismo filing {e.get('accn')})")})
    if not derived:
        return facts, metric_map
    out_facts = {**facts, DERIVED_IFRS_DA: {"units": derived}}
    out_map = [(m, [*cs, DERIVED_IFRS_DA] if m == "depreciation_amortization" and DERIVED_IFRS_DA not in cs
                else list(cs), u) for m, cs, u in metric_map]
    return out_facts, out_map


#: Concepto sintético (no existe en la taxonomía): resultado operativo = antes de impuestos − resultado no operativo.
DERIVED_OPERATING_INCOME = "OperatingIncomeLossFromPretaxLessNonoperating"
_OPERATING_INCOME = "OperatingIncomeLoss"
_NONOPERATING = "NonoperatingIncomeExpense"
_OPERATING_COSTS = ("OperatingExpenses", "CostsAndExpenses", "OperatingCostsAndExpenses")
#: Holgura del cuadre: 0,5 % del resultado operativo o 0,5 M (redondeos de la presentación).
_OPERATING_CHECK_REL, _OPERATING_CHECK_ABS = Decimal("0.005"), Decimal("500000")


def with_derived_operating_income(
    facts: dict[str, Any], metric_map: list[tuple[str, list[str], str]],
) -> tuple[dict[str, Any], list[tuple[str, list[str], str]]]:
    """Resultado operativo de un 10-K/10-Q que no etiqueta ``OperatingIncomeLoss`` (regla 21).

    Hay emisores que presentan «Loss from operations» sin etiquetarlo: solo los ingresos, los gastos operativos,
    el resultado no operativo (``NonoperatingIncomeExpense``) y el beneficio antes de impuestos (ASTS desde 2021).
    Sin resultado operativo el EBITDA salía «—» en el Informe y la valoración tiraba de «antes de impuestos +
    gastos financieros», que mete el valor razonable de los warrants. Regla general y conservadora:

    - resultado operativo = antes de impuestos − ``NonoperatingIncomeExpense``, los dos del MISMO filing (``accn`` conocido), periodo
      (``start``–``end``) y unidad;
    - solo si CUADRA (±0,5 % o ±0,5 M) con ingresos − gastos operativos o con bruto − gastos operativos del mismo
      filing y periodo: dos caminos de la propia presentación que dan la misma cifra;
    - solo para periodos sin ``OperatingIncomeLoss`` presentado (el presentado gana siempre); si no cuadra, N/D.

    Devuelve una copia superficial con :data:`DERIVED_OPERATING_INCOME` al FINAL de ``operating_income``. Puro.
    """
    concepts = {m: list(cs) for m, cs, _u in metric_map}
    if _OPERATING_INCOME not in concepts.get("operating_income", []) or _NONOPERATING not in facts:
        return facts, metric_map

    def index(names: list[str] | tuple[str, ...]) -> dict[tuple[Any, Any, Any, str], Decimal]:
        out: dict[tuple[Any, Any, Any, str], Decimal] = {}
        for name in names:
            for unit, entries in (((facts.get(name) or {}).get("units")) or {}).items():
                for e in entries:
                    val = _decimal(e.get("val")) if isinstance(e, dict) and e.get("start") else None
                    accession = _known_filing_accession(e) if isinstance(e, dict) else None
                    if val is not None and accession is not None:
                        out.setdefault((accession, e.get("start"), e.get("end"), unit), val)
        return out

    # A presented total wins even when its accession is unavailable.
    covered = {(e.get("start"), e.get("end"))
               for entries in ((facts.get(_OPERATING_INCOME) or {}).get("units") or {}).values()
               for e in entries if isinstance(e, dict) and e.get("start") and _decimal(e.get("val")) is not None}
    nonop = index([_NONOPERATING])
    revenue, gross, costs = (index(concepts.get("revenue", [])), index(concepts.get("gross_profit", [])),
                             index(_OPERATING_COSTS))
    derived: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[Any, Any, Any, str]] = set()
    for name in concepts.get("income_before_tax", []):
        for unit, entries in (((facts.get(name) or {}).get("units")) or {}).items():
            for e in entries:
                if not isinstance(e, dict) or not e.get("start") or (e.get("start"), e.get("end")) in covered:
                    continue
                accession = _known_filing_accession(e)
                if accession is None:
                    continue
                key = (accession, e.get("start"), e.get("end"), unit)
                pretax, other = _decimal(e.get("val")), nonop.get(key)
                if key in seen or pretax is None or other is None or key not in costs:
                    continue
                operating = pretax - other
                tolerance = max(abs(operating) * _OPERATING_CHECK_REL, _OPERATING_CHECK_ABS)
                checks = [top - costs[key] for top in (revenue.get(key), gross.get(key)) if top is not None]
                if not any(abs(operating - check) <= tolerance for check in checks):
                    continue
                seen.add(key)
                derived.setdefault(unit, []).append({**e, "val": float(operating), "_derived_from": (
                    f"{name} {pretax} − {_NONOPERATING} {other}, cuadra con ingresos − gastos operativos "
                    f"(mismo filing {e.get('accn')})")})
    if not derived:
        return facts, metric_map
    out_facts = {**facts, DERIVED_OPERATING_INCOME: {"units": derived}}
    out_map = [(m, [*cs, DERIVED_OPERATING_INCOME] if m == "operating_income" and DERIVED_OPERATING_INCOME not in cs
                else list(cs), u) for m, cs, u in metric_map]
    return out_facts, out_map


SYNTHETIC_CONCEPTS = frozenset({DERIVED_SHORT_TERM_INVESTMENTS, DERIVED_OPERATING_LEASE_TOTAL, DERIVED_IFRS_DA,
                                DERIVED_OPERATING_INCOME})


def _synthetic(entry: dict[str, Any]) -> bool:
    """El hecho sale de una operación entre conceptos presentados (no está presentado tal cual)."""
    return entry.get("_concept") in SYNTHETIC_CONCEPTS


def _cash_includes_investments(concept_usage: dict[str, dict[str, Any]], end: str) -> bool:
    """True si la caja de ese cierre salio del tag combinado caja + inversiones.

    ``concept_usage["cash_and_equivalents"]`` guarda el concepto ganador por
    cierre (clave ``<end>`` anual o ``<end>:<fp>`` trimestral). Si fue
    CashCashEquivalentsAndShortTermInvestments, emitir ademas las inversiones a
    corto plazo de ese cierre haria que el puente de la deuda neta las restara
    dos veces.
    """
    combined = "CashCashEquivalentsAndShortTermInvestments"
    for key, concept in (concept_usage.get("cash_and_equivalents") or {}).items():
        if concept == combined and (key == end or str(key).startswith(f"{end}:")):
            return True
    return False


def is_summed_component(metric: str) -> bool:
    """True when a metric's concepts are disjoint PARTS of one total."""
    return metric in SUMMED_COMPONENT_METRICS


def _collapse_aliases(
    by_concept: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """One winner per period across concepts that are ALIASES of each other.

    Many filers migrate from one tag to another and freeze the old one in the
    past, so the same period arrives under two concepts. That is one fact
    reported twice, and the most recent ``filed`` is its current presentation
    (a recast included). These concepts are alternatives, never added up.
    """
    by_end: dict[str, dict[str, Any]] = {}
    for entries in by_concept.values():
        for entry in entries.values():
            end = str(entry.get("end") or "")
            current = by_end.get(end)
            if current is None or str(entry.get("filed") or "") > str(
                current.get("filed") or ""
            ):
                by_end[end] = entry
    return by_end


def _sum_disjoint_components(
    by_concept: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Add up per-period values of concepts that are parts of the same total.

    Takes the concepts APART on purpose. The previous shape was a flat
    ``{end: entry}`` map, which had already collapsed the parts of a period
    into a single winner before this function ever saw them, so a total like
    intangible assets stored whichever component was filed last and quietly
    dropped the other: the metric changed meaning between years and no amount
    of summing downstream could recover it.

    The merged row keeps the most recent ``filed`` for provenance and records
    every contributing concept in ``_components``, so the total stays auditable
    back to its parts instead of becoming an opaque number.
    """
    totals: dict[str, dict[str, Any]] = {}
    for concept, entries in by_concept.items():
        for end, entry in entries.items():
            value = _decimal(entry.get("val"))
            if value is None:
                continue
            bucket = totals.setdefault(
                end,
                {
                    "val": Decimal("0"),
                    "filed": "",
                    "end": end,
                    "_components": {},
                    "_latest": entry,
                },
            )
            bucket["val"] = bucket["val"] + value
            bucket["_components"][concept] = str(value)
            filed = str(entry.get("filed") or "")
            if filed > str(bucket["filed"]):
                bucket["filed"] = filed
                # The label of the merged row (`fp`, `accn`, `form`) comes from
                # the newest filing of the period, not from whichever part was
                # summed first.
                bucket["_latest"] = entry
    for key, bucket in list(totals.items()):
        latest = bucket.pop("_latest")
        merged = {**latest, **bucket}
        if len(merged["_components"]) == 1:
            merged["_concept"] = next(iter(merged["_components"]))
        else:
            merged["_concept"] = "+".join(sorted(merged["_components"]))
        merged["val"] = float(merged["val"])
        totals[key] = merged
    return totals


# Metrics whose concepts are NOT interchangeable aliases: each tag covers a
# different scope (combined short+long debt vs long-term only). For these the
# declared order is the scope priority, and `filed` only breaks ties inside one
# concept (a recast), never across concepts.
# Conceptos de DISTINTO alcance (no alias): por periodo gana el primero de la
# lista, que es el más amplio, aunque otro se presentara después. En la D&A,
# tratar ``Depreciation`` como alias de ``DepreciationAndAmortization`` dejaba
# ganar a la de PP&E sola cuando ambas venían en el mismo 10-K.
# El mismo defecto en cuatro métricas más, cuyos conceptos son magnitudes
# distintas ordenadas por preferencia: los estados repiten saldos de años
# previos (el de flujos, la caja con restringida; el de patrimonio, el total con
# minoritarios), así que para esos años ganaba el concepto de otro alcance por
# venir en un 10-K posterior y la serie cambiaba de significado entre años
# (FCX FY2023: patrimonio 27.310 M con minoritarios frente a 16.693 M de la
# matriz; ABNB FY2023: caja 12.667 M con fondos de clientes frente a 6.874 M;
# AAPL: arrendamiento no corriente en vez del total). Aquí el orden declarado
# es la prioridad y el resto solo rellena los periodos sin el preferido.
SCOPE_PRIORITY_METRICS = {
    "total_debt",
    "depreciation_amortization",
    "total_equity",
    "net_income",
    "cash_and_equivalents",
    "operating_lease_liabilities",
}

# Métricas cuyos conceptos están ANIDADOS (cada uno es parte del siguiente:
# ``Depreciation`` ⊂ ``DepreciationAndAmortization`` ⊂ ``…DepletionAnd…``).
# El orden por alcance no basta: hay emisores que etiquetan el concepto
# «amplio» en una línea parcial del mismo 10-K (Salesforce FY2025: DDA 1.000 M
# frente a 3.477 M de D&A en el estado de flujos; McDonald's 457 frente a
# 2.199 M). En UNA misma presentación el total de mayor alcance no puede ser
# menor que uno más estrecho, así que ahí gana el mayor importe. Entre
# presentaciones distintas sigue mandando el orden (un recast posterior más
# pequeño, p. ej. tras una escisión, no se cambia por la cifra vieja mayor).
NESTED_SCOPE_METRICS = frozenset({"depreciation_amortization"})
# Tolerancia para cifras redondeadas del texto («unos 2.500 M» frente a los
# 2.474 M exactos de la tabla): por debajo de ella no se cambia de concepto.
NESTED_SCOPE_TOLERANCE = Decimal("0.02")

# Tags us-gaap de deuda financiera (lado PASIVO) usados como evidencia para la
# derivada "net_debt = -caja" (EXEL, 19/10/2026): solo si NINGUNO tiene valor
# en los ultimos 5 ejercicios la ausencia de total_debt es probatoria ("sin
# deuda financiera reportada"). Si alguno tiene valor reciente (mapeado o no,
# p.ej. ShortTermBorrowings o convertibles fuera del alcance de total_debt),
# la ausencia es un posible hueco de mapeo y la deuda neta queda N/D (regla
# del auditor). Lista cerrada y deliberadamente SIN los tags de deuda como
# ACTIVO (DebtSecurities*, AvailableForSaleDebtSecurities*,
# PaymentsToAcquire*Debt, ProceedsFromSaleOf*Debt): son inversiones, no
# pasivo, y falsearian a emisores como EXEL que si los reportan. Verificado
# contra el companyfacts real de EXEL: su ultimo tag de pasivo es
# FinanceLeaseLiability* (2019-09-27) y su ultimo flujo de deuda
# RepaymentsOfLongTermDebt (2020-01-03), ambos fuera de la ventana.
DEBT_SIGNAL_CONCEPTS: frozenset[str] = frozenset({
    # alcance actual de total_debt (si estan recientes, total_debt existe y
    # esta via no se usa; se incluyen por fail-closed)
    "DebtLongtermAndShorttermCombinedAmount", "LongTermDebt",
    "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations",
    # saldos NO mapeados
    "LongTermDebtCurrent", "ShortTermBorrowings",
    "ConvertibleDebt", "ConvertibleDebtCurrent", "ConvertibleDebtNoncurrent",
    "ConvertibleNotesPayable", "ConvertibleNotesPayableCurrent",
    "ConvertibleNotesPayableNoncurrent",
    "NotesPayable", "NotesPayableCurrent", "NotesPayableNoncurrent",
    "LongTermNotesPayable", "LineOfCreditFacilityAmountOutstanding",
    "FinanceLeaseLiability", "FinanceLeaseLiabilityCurrent",
    "FinanceLeaseLiabilityNoncurrent",
    "CommercialPaper", "SecuredDebt", "UnsecuredDebt",
    "DebtInstrumentCarryingAmount", "BankOverdrafts",
    # flujos del periodo: no son saldo a la fecha, pero una emision o
    # amortizacion reciente es evidencia de que HUBO deuda cerca (prudencia)
    "RepaymentsOfDebt", "RepaymentsOfLongTermDebt", "RepaymentsOfConvertibleDebt",
    "RepaymentsOfShortTermDebt", "RepaymentsOfLinesOfCredit",
    "ProceedsFromIssuanceOfDebt", "ProceedsFromIssuanceOfLongTermDebt",
    "ProceedsFromShortTermDebt", "ProceedsFromConvertibleDebt",
    "ProceedsFromLinesOfCredit", "PaymentsOfDebtIssuanceCosts",
    # ifrs-full (40-F/20-F en IFRS, p. ej. BN): prestamos y su flujo. Sin
    # ellos un filer IFRS con deuda salia con deuda neta = -caja.
    "Borrowings", "LongtermBorrowings", "ShorttermBorrowings",
    "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings",
    "NoncurrentPortionOfNoncurrentBorrowings",
    "ProceedsFromBorrowingsClassifiedAsFinancingActivities",
    "RepaymentsOfBorrowingsClassifiedAsFinancingActivities",
})

# Ventana de evidencia (regla del auditor: "ultimos N ejercicios"): 5 anos
# anclados al ejercicio anual mas reciente de ESTA ingesta (nivel emisor, no
# por ano, para que la serie derivada sea consistente).
DEBT_SIGNAL_MAX_AGE_DAYS = 365 * 5


def _latest_debt_signal_end(us_gaap: dict[str, Any]) -> date | None:
    """Fecha (end) mas reciente con valor en cualquier tag de DEBT_SIGNAL_CONCEPTS.

    Escaneo bruto del companyfacts (sin filtro de forma/fp/unidad): cualquier
    valor reportado cuenta como evidencia de deuda financiera viva o reciente.
    """
    latest: date | None = None
    for concept in DEBT_SIGNAL_CONCEPTS:
        units = (us_gaap.get(concept) or {}).get("units") or {}
        for entries in units.values():
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                try:
                    end = date.fromisoformat(str(entry.get("end") or "")[:10])
                except ValueError:
                    continue
                if latest is None or end > latest:
                    latest = end
    return latest


def _collapse_by_scope(
    by_concept: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Per period, take the first concept in declared (widest-scope-first) order."""
    by_end: dict[str, dict[str, Any]] = {}
    for entries in by_concept.values():
        for end, entry in entries.items():
            by_end.setdefault(end, entry)
    return by_end


def widest_in_same_filing(
    by_concept: dict[str, dict[str, dict[str, Any]]],
    by_end: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Por periodo, el mayor importe entre los conceptos de la MISMA presentación.

    Parte del ganador por alcance (``by_end``) y solo lo cambia por otro
    concepto del mismo filing (mismo ``accn``; sin ``accn``, mismo ``filed``)
    cuyo valor absoluto lo supere en más de ``NESTED_SCOPE_TOLERANCE``.
    """
    out: dict[str, dict[str, Any]] = {}
    for end, winner in by_end.items():
        best = winner
        best_val = _decimal(best.get("val"))
        for entries in by_concept.values():
            other = entries.get(end)
            if other is None or other is best:
                continue
            if winner.get("accn") and other.get("accn"):
                same = other.get("accn") == winner.get("accn")
            else:
                same = str(other.get("filed") or "") == str(winner.get("filed") or "")
            other_val = _decimal(other.get("val"))
            if not same or other_val is None or best_val is None:
                continue
            if abs(other_val) > abs(best_val) * (1 + NESTED_SCOPE_TOLERANCE):
                best, best_val = other, other_val
        out[end] = best
    return out


def _compose_total_debt(
    by_concept: dict[str, dict[str, dict[str, Any]]],
    zero_notes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """total_debt por cierre segun la definicion explicita (ver TOTAL_DEBT_*).

    Regla B de veracidad (3-dic-2026, aprobado por Nico): un 0 declarado con
    evidencia de deuda en el MISMO cierre NUNCA se persiste. Cadena de
    fallback, en este orden: (1) otras etiquetas XBRL plausibles de deuda
    (los tags en 0 se descartan y la cadena habitual elige entre las
    positivas); (2) una cifra documentada con fuente real fuera de
    companyfacts no cabe en este paso: queda la interfaz (``zero_notes``
    declara el cierre y la evidencia) para que una fuente gratuita
    adicional la cubra; (3) hueco: el cierre no emite total_debt y el
    motivo queda en ``zero_notes``. Un 0 SIN evidencia contraria (empresa
    sin deuda) se persiste tal cual, sin marca.
    """
    ends: set[str] = set()
    for entries in by_concept.values():
        ends.update(entries)

    def pick(
        source: dict[str, dict[str, dict[str, Any]]],
        choices: tuple[tuple[str, tuple[str, ...]], ...],
        end: str,
    ) -> list[tuple[str, dict[str, Any]]]:
        for tag, extras in choices:
            entry = source.get(tag, {}).get(end)
            if entry is None or _decimal(entry.get("val")) is None:
                continue
            parts = [(tag, entry)]
            for extra in extras:
                other = source.get(extra, {}).get(end)
                if other is not None and _decimal(other.get("val")) is not None:
                    parts.append((extra, other))
            return parts
        return []

    def select_parts(
        source: dict[str, dict[str, dict[str, Any]]], end: str
    ) -> list[tuple[str, dict[str, Any]]]:
        parts: list[tuple[str, dict[str, Any]]] = []
        aggregate = source.get(TOTAL_DEBT_AGGREGATE, {}).get(end)
        if aggregate is not None and _decimal(aggregate.get("val")) is not None:
            parts = [(TOTAL_DEBT_AGGREGATE, aggregate)]
        else:
            term: list[tuple[str, dict[str, Any]]] = []
            leases_in = False
            for tag, extras, includes_leases in TOTAL_DEBT_TERM_CHOICES:
                term = pick(source, ((tag, extras),), end)
                if term:
                    leases_in = includes_leases
                    break
            if term:
                current_total = source.get(TOTAL_DEBT_CURRENT_TOTAL, {}).get(end)
                if (
                    len(term) == 1
                    and term[0][0] in TOTAL_DEBT_NONCURRENT_TERM_TAGS
                    and current_total is not None
                    and _decimal(current_total.get("val")) is not None
                ):
                    parts = term + [(TOTAL_DEBT_CURRENT_TOTAL, current_total)]
                else:
                    parts = term + pick(source, TOTAL_DEBT_SHORT_CHOICES, end)
                if not leases_in:
                    parts += pick(source, TOTAL_DEBT_LEASE_CHOICES, end)
            else:
                for group in TOTAL_DEBT_LOOSE_GROUPS:
                    if group == (("LongTermDebtCurrent", ()),) and any(
                            tag in TOTAL_DEBT_INCLUDES_CURRENT for tag, _ in parts):
                        continue
                    parts += pick(source, group, end)
                # Un arrendamiento financiero solo NO es la deuda de la
                # empresa (p.ej. F: 0,9 mil M frente a la deuda real de
                # Ford Credit): sin ninguna partida de deuda financiera no
                # se publica total_debt.
                lease_tags = {t for t, _ in TOTAL_DEBT_LEASE_CHOICES} | {
                    x for _, extra in TOTAL_DEBT_LEASE_CHOICES for x in extra
                }
                if not any(tag not in lease_tags for tag, _ in parts):
                    parts = pick(source, ((TOTAL_DEBT_LAST_RESORT, ()),), end)
        return parts

    def positive_debt_evidence(end: str) -> dict[str, str]:
        """Tags de deuda con valor > 0 en el cierre: contradicen un 0 declarado."""
        found: dict[str, str] = {}
        for tag in TOTAL_DEBT_CONCEPTS:
            entry = by_concept.get(tag, {}).get(end)
            value = entry is not None and _decimal(entry.get("val"))
            if value is not None and value > 0:
                found[tag] = str(value)
        return found

    out: dict[str, dict[str, Any]] = {}
    for end in ends:
        parts = select_parts(by_concept, end)
        if not parts:
            continue
        total = sum((cast(Decimal, _decimal(e["val"])) for _, e in parts), Decimal("0"))
        zero_ignored: list[str] = []
        if total == 0:
            evidence = positive_debt_evidence(end)
            if evidence:
                # Regla B: el 0 declarado es falso (hay deuda etiquetada en
                # el mismo cierre). (1) Descartar los tags en 0 y elegir
                # entre las etiquetas plausibles positivas; (3) si ni asi
                # hay cifra, hueco con motivo (zero_notes), nunca el 0.
                without_zeros: dict[str, dict[str, dict[str, Any]]] = {}
                for tag, entries in by_concept.items():
                    kept = dict(entries)
                    entry = kept.get(end)
                    value = entry is not None and _decimal(entry.get("val"))
                    if value is not None and value == 0:
                        zero_ignored.append(tag)
                        del kept[end]
                    without_zeros[tag] = kept
                parts = select_parts(without_zeros, end)
                if not parts:
                    if zero_notes is not None:
                        zero_notes[end] = {
                            "reason": "declared_zero_contradicted_but_no_positive_total",
                            "dropped_zero_tags": sorted(zero_ignored),
                            "positive_debt_evidence": evidence,
                        }
                    continue
                total = sum((cast(Decimal, _decimal(e["val"])) for _, e in parts), Decimal("0"))
                if zero_notes is not None:
                    zero_notes[end] = {
                        "reason": "declared_zero_contradicted_alternative_xbrl_used",
                        "dropped_zero_tags": sorted(zero_ignored),
                        "positive_debt_evidence": evidence,
                    }
        latest = max((e for _, e in parts), key=lambda e: str(e.get("filed") or ""))
        components = {tag: str(_decimal(e["val"])) for tag, e in parts}
        entry_out = {
            **latest,
            "val": float(total),
            "_concept": "+".join(sorted(components)),
            "_components": components,
        }
        if zero_ignored:
            entry_out["_declared_zero_ignored"] = sorted(zero_ignored)
        out[end] = entry_out
    return out


# Métricas cuyo concepto us-gaap llega con el signo contrario al del estado de
# flujos de caja. IncreaseDecreaseInOperatingCapital es + cuando el circulante
# operativo SUBE (caja consumida); el hecho se guarda en el signo de FMP
# changeInWorkingCapital (− = caja consumida), que es el que usan el
# beneficio del propietario (app/services/owner_earnings.py) y el FCFE.
SEC_CASH_FLOW_SIGN_FLIPPED_METRICS: frozenset[str] = frozenset({"change_in_working_capital"})


def _merge_for_metric(
    by_concept: dict[str, dict[str, dict[str, Any]]],
    metric: str,
    zero_notes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Merge concepts per period: summed when they are parts, else one winner."""
    if metric in SEC_CASH_FLOW_SIGN_FLIPPED_METRICS:
        return {
            end: _negate_entry(entry)
            for end, entry in _collapse_aliases(by_concept).items()
        }
    if is_summed_component(metric):
        return _sum_disjoint_components(by_concept)
    if metric == "total_debt" and by_concept and set(by_concept) <= set(SEC_IFRS_DEBT_CONCEPTS):
        return _collapse_aliases(by_concept)  # IFRS: «Borrowings» ya es el total (corriente + no corriente)
    if metric == "total_debt":
        return _compose_total_debt(by_concept, zero_notes)
    if metric == "revenue":
        return _revenue_with_lessor_income(by_concept)
    if metric in NESTED_SCOPE_METRICS:
        return widest_in_same_filing(by_concept, _collapse_by_scope(by_concept))
    if metric in SCOPE_PRIORITY_METRICS:
        return _collapse_by_scope(by_concept)
    return _collapse_aliases(by_concept)


# Ingresos por arrendamiento (ASC 842). Un arrendador (REIT) puede etiquetar
# solo una partida residual como «revenue from contracts with customers»
# (Camden 2025: 12,97 M) y su ingreso real como OperatingLeaseLeaseIncome
# (1.573,5 M). No se suman (pueden solaparse: el emisor no siempre lo
# desglosa); en la MISMA presentación gana el mayor, igual que la TIR
# (ingresos = máx(revenue, lease_income)).
LESSOR_REVENUE_CONCEPTS = ("OperatingLeaseLeaseIncome", "OperatingLeasesIncomeStatementLeaseRevenue")


def _revenue_with_lessor_income(
    by_concept: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    lessor = {c: e for c, e in by_concept.items() if c in LESSOR_REVENUE_CONCEPTS}
    other = {c: e for c, e in by_concept.items() if c not in LESSOR_REVENUE_CONCEPTS}
    base = _collapse_aliases(other)
    if not lessor:
        return base
    lease = _collapse_aliases(lessor)
    return widest_in_same_filing({"revenue": base, "lease": lease}, {**lease, **base})


async def _merge_latest_filing_instance(sec: Any, cik: str, facts_data: dict[str, Any]) -> dict[str, Any] | None:
    """Añade a ``facts_data`` los hechos del último filing anual que companyfacts no trae (ver
    ``connectors/sec_filing_instance``). Devuelve la procedencia, o None si no hacía falta o no se pudo:
    un fallo aquí nunca rompe la ingesta de companyfacts."""
    from app.services.connectors import sec_filing_instance as fin

    try:
        submissions = getattr(sec, "_last_submissions_payload", None) or await sec.submissions(cik)
        missing = fin.latest_annual_missing(submissions, fin.accessions_in(facts_data), set(ANNUAL_REPORT_FORMS))
        if missing is None:
            return None
        from app.services.connectors.sec import SECClient as _SEC

        url = _SEC.filing_document_url(cik, missing["accn"], fin.instance_name(missing["primary"]))
        xml, _ctype = await sec.filing_document(url)
        parsed = fin.parse_instance(xml, accn=missing["accn"], form=missing["form"], filed=missing["filed"],
                                    fiscal_year=int(str(missing["report"])[:4]))
        added = fin.merge_into(facts_data, parsed)
    except Exception:  # noqa: BLE001 - plan B: sin él, companyfacts sigue igual
        return None
    return {"accession": missing["accn"], "form": missing["form"], "report_date": missing["report"],
            "filed": missing["filed"], "url": url, "facts_added": added} if added else None


def _annual_filings_by_report_date(submissions: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Filings anuales con XBRL indexados por fecha de cierre (reportDate)."""
    recent = ((submissions or {}).get("filings") or {}).get("recent") or {}
    cols = ("form", "accessionNumber", "filingDate", "reportDate", "primaryDocument", "isXBRL")
    rows = zip(*(recent.get(c) or [] for c in cols), strict=False)
    out: dict[str, dict[str, Any]] = {}
    for form, accn, filed, report, primary, is_xbrl in rows:
        if form not in ANNUAL_REPORT_FORMS or not is_xbrl or not primary or not report:
            continue
        out.setdefault(
            str(report)[:10],
            {"form": form, "accn": accn, "filed": filed, "report": str(report)[:10], "primary": primary},
        )
    return out


async def _yfinance_total_debt_by_end(ticker: str) -> dict[str, Decimal]:
    """Total Debt del balance anual de yfinance, por cierre (YYYY-MM-DD). Vacío ante cualquier fallo."""

    def _fetch() -> dict[str, Decimal]:
        try:
            import yfinance as yf
        except ImportError:
            return {}
        try:
            balance = yf.Ticker(ticker).balance_sheet
            row = balance.loc["Total Debt"]
        except Exception:  # noqa: BLE001 - yfinance falla de muchas formas
            return {}
        out: dict[str, Decimal] = {}
        for col, raw in row.items():
            end = None
            try:
                end = col.date().isoformat() if hasattr(col, "date") else str(col)[:10]
            except Exception:  # noqa: BLE001 - columna sin fecha usable
                continue
            value = _decimal(raw)
            if value is None or not value.is_finite():
                continue
            out[end] = value
        return out

    try:
        return await asyncio.to_thread(_fetch)
    except Exception:  # noqa: BLE001 - fuente gratuita best-effort
        return {}


async def _recover_total_debt_gaps(
    sec: Any,
    cik: str,
    ticker: str,
    zero_notes: dict[str, dict[str, Any]],
    *,
    xbrl_unit_key: str,
) -> dict[str, dict[str, Any]]:
    """Regla B paso 2 (3-dic-2026, aprobado por Nico): cifra documentada con fuente gratuita ANTES que hueco.

    Para cada cierre cuyo 0 declarado quedó en hueco (``zero_notes`` con reason
    ``declared_zero_contradicted_but_no_positive_total``) intenta, EN ESTE ORDEN:
    (1) FMP balance-sheet ``totalDebt`` (el campo ya mapeado como total_debt en
    BALANCE_METRICS); (2) la instancia XBRL del filing anual de ese ejercicio
    (el plan B de ``_merge_latest_filing_instance``, dirigido al ejercicio del
    hueco); (3) el balance anual de yfinance (``Total Debt``). La primera cifra
    documentada gana y queda citada en la entrada (``_recovered_from``) y en
    ``zero_notes[end]["recovered_via"]``; si ninguna fuente la tiene, el cierre
    se queda en hueco con su motivo. Nunca se inventa una cifra y cada fuente
    falla por separado sin romper la ingesta.
    """
    gap_ends = sorted(
        end
        for end, note in zero_notes.items()
        if note.get("reason") == "declared_zero_contradicted_but_no_positive_total"
    )
    if not gap_ends:
        return {}
    recovered: dict[str, dict[str, Any]] = {}

    # (1) FMP balance-sheet totalDebt.
    fmp_rows: list[dict[str, Any]] = []
    try:
        fmp = FMPClient()
        if fmp.configured():
            fmp_rows = _rows(await fmp.balance_sheet(ticker, limit=10))
    except Exception:  # noqa: BLE001 - fuente gratuita best-effort
        fmp_rows = []
    for end in gap_ends:
        for row in fmp_rows:
            if str(row.get("date") or "")[:10] != end:
                continue
            value = _decimal(row.get("totalDebt"))
            if value is None or not value.is_finite() or value <= 0:
                continue
            recovered[end] = {
                "end": end,
                "val": float(value),
                "fp": "FY",
                "form": None,
                "filed": str(row.get("fillingDate") or row.get("date") or "")[:10] or None,
                "accn": None,
                "_concept": "fmp:totalDebt",
                "_recovered_from": {"source": "fmp_balance_sheet", "field": "totalDebt", "date": end},
                "_third_party_recovered": True,
            }
            break

    # (2) Instancia XBRL del filing anual del ejercicio en hueco (plan B dirigido).
    remaining = [end for end in gap_ends if end not in recovered]
    if remaining:
        try:
            from app.services.connectors import sec_filing_instance as fin

            submissions = getattr(sec, "_last_submissions_payload", None) or await sec.submissions(cik)
            filings = _annual_filings_by_report_date(submissions)
        except Exception:  # noqa: BLE001 - sin submissions no hay plan B dirigido
            filings = {}
        for end in remaining:
            filing = filings.get(end)
            if filing is None:
                continue
            try:
                url = SECClient.filing_document_url(cik, filing["accn"], fin.instance_name(filing["primary"]))
                xml, _ctype = await sec.filing_document(url)
                parsed = fin.parse_instance(
                    xml,
                    accn=filing["accn"],
                    form=filing["form"],
                    filed=filing["filed"],
                    fiscal_year=int(end[:4]),
                )
                by_concept = _collect_by_concept(
                    parsed.get("us-gaap", {}),
                    list(TOTAL_DEBT_CONCEPTS),
                    xbrl_unit_key,
                    forms=set(ANNUAL_REPORT_FORMS),
                    periods={"FY"},
                    min_span=None,
                    max_span=None,
                )
                entry = _compose_total_debt(by_concept).get(end)
                if entry is None:
                    continue
                entry["_concept"] = f"{entry['_concept']}@filing_instance"
                entry["_recovered_from"] = {
                    "source": "sec_filing_instance",
                    "accession": filing["accn"],
                    "form": filing["form"],
                    "url": url,
                }
                recovered[end] = entry
            except Exception:  # noqa: BLE001 - plan B dirigido: un fallo no rompe la ingesta
                continue

    # (3) Balance anual de yfinance.
    remaining = [end for end in gap_ends if end not in recovered]
    if remaining:
        yf_debt = await _yfinance_total_debt_by_end(ticker)
        for end in remaining:
            value = yf_debt.get(end)
            if value is None or value <= 0:
                continue
            recovered[end] = {
                "end": end,
                "val": float(value),
                "fp": "FY",
                "form": None,
                "filed": None,
                "accn": None,
                "_concept": "yfinance:TotalDebt",
                "_recovered_from": {"source": "yfinance_balance_sheet", "field": "Total Debt", "date": end},
                "_third_party_recovered": True,
            }

    for end, entry in recovered.items():
        zero_notes[end]["recovered_via"] = dict(entry["_recovered_from"])
    return recovered



def _negate_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Copia de la entrada con ``val`` cambiado de signo (el crudo no se toca)."""
    value = _decimal(entry.get("val"))
    if value is None:
        return entry
    return {**entry, "val": -value}


BANK_REVENUE_COMPONENTS = ("InterestIncomeExpenseNet", "NoninterestIncome")
BANK_REVENUE_CONCEPT = "InterestIncomeExpenseNet+NoninterestIncome"
# Emisores verificados de la decision de bancos (29/9) cuyo industry en el
# maestro no contiene "bank": MS = "Financial Services" (dato de prod).
BANK_REVENUE_TICKERS = {"BPOP", "MS", "WFC"}


def _compose_bank_revenue(
    us_gaap: dict[str, Any],
    *,
    forms: set[str],
    periods: set[str],
    min_span: int | None,
    max_span: int | None,
    annual_anchors: dict[str, str] | None = None,
    as_of: date | None = None,
) -> dict[str, dict[str, Any]]:
    """Revenue compuesto para bancos: intereses netos + ingresos no financieros.

    Los bancos (WFC, MS, BPOP...) no reportan un tag de revenue agregado: sus
    ingresos son la suma de ambos componentes (el "total net revenue" de sus
    10-K). Solo entra un periodo con AMBOS componentes presentes (fail
    closed: un componente ausente NO se imputa a cero - un subtotal parcial
    nunca se publica como revenue). El caller solo rellena periodos donde el
    merge de aliases no encontro nada: un tag agregado real siempre gana.
    La proveniencia viaja en `_concept` (se registra en
    xbrl_concept_by_metric_period como el resto de conceptos).
    """
    parts = _collect_by_concept(
        us_gaap,
        list(BANK_REVENUE_COMPONENTS),
        "USD",
        forms=forms,
        periods=periods,
        min_span=min_span,
        max_span=max_span,
        annual_anchors=annual_anchors,
        as_of=as_of,
    )
    interest = parts.get("InterestIncomeExpenseNet", {})
    noninterest = parts.get("NoninterestIncome", {})
    composed: dict[str, dict[str, Any]] = {}
    for end, interest_entry in interest.items():
        noninterest_entry = noninterest.get(end)
        if noninterest_entry is None:
            continue
        interest_val = _decimal(interest_entry.get("val"))
        noninterest_val = _decimal(noninterest_entry.get("val"))
        if interest_val is None or noninterest_val is None:
            continue
        composed[end] = {
            **interest_entry,
            "val": float(interest_val + noninterest_val),
            "_concept": BANK_REVENUE_CONCEPT,
        }
    return composed


# Tags de revenue por contrato que en un banco son un SUBTOTAL de comisiones
# (una parte de NoninterestIncome), nunca el total.
BANK_REVENUE_SUBTOTAL_TAGS = frozenset({
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
})


def _revenue_concepts_for(concepts: list[str], bank_like: bool) -> list[str]:
    """Candidatos a revenue de un emisor.

    En bancos los subtotales de comisiones salen ANTES de la recoleccion y
    el colapso de aliases: si se filtraran despues, un subtotal presentado
    mas tarde que un agregado real del mismo periodo ganaria el colapso por
    `filed` y el agregado se perderia. Fuera de bancos el tag de contrato
    ES el revenue total y no se toca nada.
    """
    if not bank_like:
        return [*concepts, *(c for c in LESSOR_REVENUE_CONCEPTS if c not in concepts)]
    return [c for c in concepts if c not in BANK_REVENUE_SUBTOTAL_TAGS]


def _is_bank_like(company: Any) -> bool:
    """Gate verificable de la composicion de revenue bancario.

    InterestIncomeExpenseNet + NoninterestIncome ES la definicion de
    ingresos ("total net revenue") solo para bancos/financieras; en un
    industrial esos tags serian un subtotal enganoso publicado como
    revenue. Se decide con el sector/industry del maestro de companias.
    """
    industry = str(getattr(company, "industry", "") or "").strip().lower()
    if any(k in industry for k in ("bank", "thrift", "savings", "capital markets")):
        return True
    # Lista verificada: los 3 bancos de la decision cuyo maestro no dice
    # "bank" en industry (MS figura como "Financial Services" en prod).
    return (
        str(getattr(company, "ticker", "") or "").strip().upper()
        in BANK_REVENUE_TICKERS
    )


def _quarters_from_ytd(
    by_end_q: dict[str, dict[str, Any]],
    ytd_by_end: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Trimestres de 3 meses derivados de acumulados YTD de 10-Q.

    Solo devuelve cierres que NO estan ya en ``by_end_q`` (un trimestre
    presentado gana). La fila derivada hereda accn/filed/concepto del
    acumulado mas reciente (el filing que la hace conocible) y lleva
    ``_derived_from_ytd`` para persistirse como no reportada.
    """
    rows: list[PeriodValue] = []
    for entry in [*by_end_q.values(), *ytd_by_end.values()]:
        val = _decimal(entry.get("val"))
        try:
            start = date.fromisoformat(str(entry.get("start")))
            end = date.fromisoformat(str(entry.get("end")))
        except (TypeError, ValueError):
            continue
        if val is None:
            continue
        rows.append(PeriodValue(start=start, end=end, value=val))
    derived: dict[str, dict[str, Any]] = {}
    for quarter in derive_quarters_from_ytd(rows):
        end = quarter.end.isoformat()
        source = ytd_by_end.get(end)
        if quarter.reported or end in by_end_q or source is None or quarter.start is None:
            continue
        derived[end] = {
            **source,
            "val": quarter.value,
            "start": quarter.start.isoformat(),
            "_derived_from_ytd": True,
        }
    return derived


# Tags netos con puerta de signo en la recogida: el SIGNO decide si el hecho
# es la metrica. ``InterestIncomeExpenseNonoperatingNet`` NEGATIVO es gasto
# financiero no operativo (se guarda en positivo, convencion de
# ``interest_expense``); POSITIVO es ingreso financiero neto y no es gasto:
# se descarta (sin dato = N/D; jamas se convierte un ingreso en gasto).
NET_EXPENSE_GATE_CONCEPTS = frozenset({"InterestIncomeExpenseNonoperatingNet"})


def _interest_expense_concepts_for(concepts: list[str], bank_like: bool) -> list[str]:
    """Candidatos a interest_expense de un emisor.

    En bancos el gasto por intereses es OPERATIVO (intereses de depositos,
    lado revenue): el tag neto NO operativo es un residuo marginal de otro
    alcance (MS: InterestExpense 42.051 M$ FY2023 frente a 109 M$ netos
    FY2025). Si entrara como alias ganaria los periodos recientes por
    `filed` con una cifra que no es el gasto financiero del banco, asi que
    para ``bank_like`` se excluye ANTES de la recoleccion (mismo motivo que
    los subtotales de comisiones en revenue): sus anos sin tag estricto
    quedan N/D, no se rellenan con el residuo.
    """
    if not bank_like:
        return concepts
    return [c for c in concepts if c not in NET_EXPENSE_GATE_CONCEPTS]


def _collect_by_concept(
    us_gaap: dict[str, Any],
    concepts: list[str],
    unit_key: str,
    *,
    forms: set[str],
    periods: set[str],
    min_span: int | None,
    max_span: int | None,
    annual_anchors: dict[str, str] | None = None,
    as_of: date | None = None,
    require_start: bool = False,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Newest ``filed`` fact per concept and period, before any merging.

    Keeping the concepts apart until the caller knows what they are (aliases or
    disjoint parts) is what lets `_collapse_aliases` and
    `_sum_disjoint_components` disagree on purpose instead of by accident.

    ``as_of`` is an information cut-off, not a fiscal filter: an entry whose
    ``filed`` date is after it was not public on that date and must not enter
    (FIX5-1). Without a cut-off nothing is date-filtered and the caller says so
    in the result.

    ``require_start`` keeps only flow facts: a duration metric like
    ``shares_diluted`` (a weighted average) reported as an instant is a
    different magnitude and must not enter as one (FIX5-8).
    """
    by_concept: dict[str, dict[str, dict[str, Any]]] = {}
    for concept in concepts:
        entries = us_gaap.get(concept, {}).get("units", {}).get(unit_key, [])
        for entry in entries:
            if entry.get("form") not in forms or entry.get("fp") not in periods:
                continue
            if as_of is not None and not _published_by(entry, as_of):
                continue
            if require_start and not entry.get("start"):
                continue
            # A flow fact (one WITH `start`) has to really span the period it
            # claims: `fp="FY"` does not guarantee an annual duration, and the
            # year-to-date and TTM variants clear a duration check too. Instant
            # facts (balance sheet, no `start`) are not duration-filtered.
            # An annual fact - flow OR instant - only enters anchored to its
            # own annual filing (F353): the entry's `accn` must resolve to a
            # 10-K (o variante) in submissions AND close on the same month
            # that filing declares on its cover. A TTM row inside a 10-K
            # fails the month check even though its accn is valid; a
            # coherent TTM series cannot move the anchor because the anchor
            # is a declared cover date, not a mode over facts. Fail closed
            # for every annual row: without a linkable anchor, no annual
            # fact enters (instant facts skip the duration check below, so
            # the anchor check must live outside it).
            if annual_anchors is not None:
                accn = str(entry.get("accn") or "")
                report_date = annual_anchors.get(accn)
                if not report_date:
                    continue
                entry_month = _normalized_fiscal_month(str(entry.get("end") or ""))
                if entry_month is None or entry_month != _normalized_fiscal_month(report_date):
                    continue
            start = entry.get("start")
            if start and min_span is not None and max_span is not None:
                # A flow fact (one WITH `start`) has to really span the
                # period it claims; instant facts have no duration to check.
                try:
                    span = (
                        date.fromisoformat(str(entry["end"]))
                        - date.fromisoformat(str(start))
                    ).days
                except (KeyError, TypeError, ValueError):
                    continue
                if not min_span <= span <= max_span:
                    continue
            if concept in NET_EXPENSE_GATE_CONCEPTS:
                value = _decimal(entry.get("val"))
                if value is None or value >= 0:
                    continue
                entry = {**entry, "val": -value}
            end = str(entry.get("end") or "")
            if not end:
                continue
            concept_entries = by_concept.setdefault(concept, {})
            current = concept_entries.get(end)
            if current is None or str(entry.get("filed") or "") > str(
                current.get("filed") or ""
            ):
                concept_entries[end] = {**entry, "_concept": concept}
    return by_concept


def _esef_period(entry: dict[str, Any]) -> str | None:
    """The period an ESEF fact belongs to, or None when it is not usable.

    A per-member breakdown is not the consolidated figure, and a flow fact
    only counts when it really spans the fiscal year it claims.
    """
    if entry.get("dims"):
        return None
    if "end" in entry and "start" in entry:
        try:
            span = (
                date.fromisoformat(str(entry["end"]))
                - date.fromisoformat(str(entry["start"]))
            ).days
        except (TypeError, ValueError):
            return None
        if not 300 <= span <= 380:
            return None
        return str(entry["end"])
    if "instant" in entry:
        return str(entry["instant"])
    return None


ESEF_DILUTED_SHARES_CONCEPT = "ifrs-full:AdjustedWeightedAverageShares"


def esef_tagged_diluted_shares(facts_data: dict[str, Any]) -> dict[str, Decimal]:
    """Media ponderada DILUIDA de acciones (IAS 33) por cierre, cuando el emisor la etiqueta sin dimensiones
    (Eurofins 2024: 194,5 M). Vacío si no la etiqueta: entonces se deriva como beneficio / BPA diluido."""
    periods, _cov = _merge_esef_periods(facts_data, [ESEF_DILUTED_SHARES_CONCEPT], "xbrli:shares", "shares_diluted")
    out: dict[str, Decimal] = {}
    for period, entry in periods.items():
        val = _decimal(entry.get("val"))
        if val is not None and val > 0:
            out[period] = val
    return out


def _esef_annual_ends(facts_data: dict[str, Any]) -> frozenset[str]:
    """Cierres de ejercicio del filing: fin de cada hecho de duracion anual."""
    ends: set[str] = set()
    for units in facts_data.values():
        if not isinstance(units, dict):
            continue
        for entries in units.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict) and "end" in entry and "start" in entry:
                    if _esef_period(entry) is not None:
                        ends.add(str(entry["end"]))
    return frozenset(ends)


def _opening_instant_as_closing(
    entry: dict[str, Any], period: str, annual_ends: frozenset[str]
) -> str | None:
    """Fecha de cierre para un instante de apertura puesto el dia siguiente al cierre.

    Algunos emisores ESEF etiquetan el saldo de apertura en el primer dia del
    ejercicio (contexto instant 2023-01-01, que xBRL-JSON serializa como
    «2023-01-02T00:00:00»). Es el MISMO saldo que el cierre del dia anterior,
    pero se guardaba como «2023-01-01:FY» junto al «2022-12-31:FY»: un balance
    duplicado con otra fecha que no empareja con la deuda o la caja del cierre.
    Devuelve el cierre (dia anterior) solo cuando ese dia es el fin de una
    duracion anual del propio filing y el instante no lo es; si no, None.
    """
    if "instant" not in entry or "end" in entry or period in annual_ends:
        return None
    try:
        previous = (date.fromisoformat(period) - timedelta(days=1)).isoformat()
    except ValueError:
        return None
    return previous if previous in annual_ends else None


def esef_extension_concepts(snapshot: dict[str, Any], facts_data: dict[str, Any]) -> dict[str, str]:
    """Métrica -> concepto de extensión resuelto en el snapshot (``extension_map`` de esef_live).

    Con signo contrario al estándar (``sign`` = -1) se usa una copia con el
    signo orientado, nunca el crudo. Una deuda propia que INCLUYE
    arrendamientos no se usa si el emisor también declara esos arrendamientos
    aparte: se contarían dos veces (queda N/D en ``extension_map``)."""
    out: dict[str, str] = {}
    for metric, mapping in (snapshot.get("extension_map") or {}).items():
        concept = (mapping or {}).get("concept")
        if not concept or mapping.get("status") == "N/D" or concept not in facts_data:
            continue
        if int(mapping.get("sign") or 1) == -1:
            facts_data[concept] = {
                unit: [{**e, "val": str(-(_decimal(e.get("val")) or Decimal(0)))} for e in entries]
                for unit, entries in facts_data[concept].items()
            }
        out[metric] = concept
    return out


def _merge_esef_periods(
    facts_data: dict[str, Any], concepts: list[str], unit: str, metric: str
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """One value per period for an ESEF metric, plus an explicit coverage record.

    A filer that disaggregates a total into disjoint parts has them added up, a
    filer that tags the combined total is taken at its word, and everything
    else keeps the first concept that reports the period: ESEF snapshots carry
    no filing date, so there is nothing honest to rank two aliases with beyond
    the order the concepts are declared in.

    Two failure modes of the sum are refused rather than published:

    * the same fact twice (same tag, same context, same value) used to be added
      twice - two snapshots of one filing read as double the capex. Identical
      duplicates collapse to one fact; two DIFFERENT values for the same tag
      and period cannot be ranked without a filing date, so the period is
      ambiguous and is rejected (a disclosed total for the period still wins);
    * a part that is missing for the period used to vanish silently, and the
      subtotal was published as the complete metric. A missing part is only
      declared when its absence can be affirmed - the filer DOES report that
      concept, just not for this period; a part the filer never reports can be
      zero or not applicable, and the sum is taken as complete.

    Returns the merged periods and a coverage record with the rejected
    (ambiguous) and incomplete (partial) periods, so the caller can state what
    was NOT published instead of letting it pass for the whole magnitude.
    """
    superset = ESEF_SUPERSET_CONCEPTS.get(metric, [])
    parts = ESEF_PART_CONCEPTS.get(metric, [])
    by_period: dict[str, dict[str, Any]] = {}
    part_facts: dict[str, dict[str, set[Decimal]]] = {}
    concepts_with_data: set[str] = set()
    annual_ends = _esef_annual_ends(facts_data)
    direct: list[tuple[str, str, dict[str, Any]]] = []
    shifted: list[tuple[str, str, dict[str, Any]]] = []
    for concept in concepts:
        for entry in facts_data.get(concept, {}).get(unit, []):
            period = _esef_period(entry)
            if period is None:
                continue
            closing = _opening_instant_as_closing(entry, period, annual_ends)
            if closing is None:
                direct.append((concept, period, entry))
            else:
                shifted.append((concept, closing, entry))
    # Un saldo de apertura etiquetado el dia SIGUIENTE al cierre (AENA FY2023:
    # caja en «2023-01-02T00:00:00» -> instante 2023-01-01) es el cierre del
    # ejercicio anterior: se publica con la fecha de ese cierre y solo si el
    # emisor no da el cierre directamente para ese concepto (el cierre manda).
    seen_direct = {(concept, period) for concept, period, _entry in direct}
    items = direct + [item for item in shifted if (item[0], item[1]) not in seen_direct]
    seen_shifted: set[tuple[str, str]] = set()
    for concept, period, entry in items:
        if (concept, period) not in seen_direct:
            if (concept, period) in seen_shifted:
                continue
            seen_shifted.add((concept, period))
        if concept in superset:
            by_period.setdefault(period, entry)
        elif concept in parts:
            value = _decimal(entry.get("val"))
            if value is None:
                continue
            concepts_with_data.add(concept)
            part_facts.setdefault(period, {}).setdefault(concept, set()).add(value)
        elif period not in by_period:
            by_period[period] = entry
    coverage: dict[str, Any] = {"ambiguous": {}, "partial": {}}
    for period, by_concept in part_facts.items():
        # A disclosed total always beats the sum of its parts: it is the only
        # statement of the whole magnitude, and it may include components the
        # parts do not itemise.
        if period in by_period:
            continue
        conflicts = {
            concept: sorted(str(value) for value in values)
            for concept, values in by_concept.items()
            if len(values) > 1
        }
        if conflicts:
            coverage["ambiguous"][period] = conflicts
            continue
        missing = sorted(concepts_with_data - set(by_concept))
        if missing:
            coverage["partial"][period] = missing
            continue
        by_period[period] = {
            "val": float(sum((next(iter(values)) for values in by_concept.values()), Decimal("0"))),
            "period": period,
            "_components": {
                concept: str(next(iter(values))) for concept, values in by_concept.items()
            },
        }
    return by_period, coverage


def _norm_symbol(value: object) -> str:
    """Normaliza la clase de acciones: BRK-B, BRK.B y BRK/B son el mismo emisor."""
    return re.sub(r"[.\-/ ]", "", str(value)).upper()


def _norm_date(value: Any) -> str | None:
    """Fecha ISO de un campo `date` (FMP): acepta ISO y epoch (segundos).

    FMP entrega el cierre del periodo como cadena ISO, pero hay filas (y
    snapshots) que lo entregan como epoch en segundos. Sin normalizar, la
    etiqueta de periodo salia `1767225600:FY` y ninguna puerta la reconocia
    como fecha. Un valor no parseable devuelve None: el caller decide si lo
    conserva tal cual para que la etiqueta siga inspeccionable.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    seconds: int | None = None
    if re.fullmatch(r"\d{9,12}(\.0+)?", text):
        seconds = int(float(text))
    elif re.fullmatch(r"\d{13}(\.0+)?", text):
        seconds = int(float(text)) // 1000
    if seconds is not None:
        try:
            return datetime.fromtimestamp(seconds, tz=UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _published_by(entry: dict[str, Any], as_of: date) -> bool:
    """True cuando el hecho YA era publico en `as_of` (fecha de filing).

    Fail closed: sin `filed` (o con uno ilegible) no se puede probar la
    publicacion, y un hecho sin fecha de publicacion nunca entra bajo un corte.
    """
    filed = str(entry.get("filed") or "").strip()
    if not filed:
        return False
    try:
        return date.fromisoformat(filed[:10]) <= as_of
    except ValueError:
        return False


def _publication_date(entry: dict[str, Any]) -> date | None:
    """Fecha de publicacion declarada por la fuente (`filed`), o None."""
    filed = str(entry.get("filed") or "").strip()
    if not filed:
        return None
    try:
        return date.fromisoformat(filed[:10])
    except ValueError:
        return None


def _latest_known_filed(*facts: Any) -> date | None:
    """Fecha de filing de una derivada: la mas tardia de sus entradas.

    Si alguna entrada no tiene ``filed`` no se puede probar cuando fue publica
    la derivada: NULL (el lector aplica entonces su retraso conservador).
    """
    dates = [getattr(fact, "filed", None) for fact in facts]
    if not dates or any(d is None for d in dates):
        return None
    return max(dates)


def _period(row: dict[str, Any]) -> tuple[str, int | None, str | None]:
    fiscal_year = row.get("calendarYear") or row.get("fiscalYear")
    fiscal_quarter = row.get("period")
    raw_date = row.get("date")
    # Se normaliza lo normalizable (epoch -> ISO) y lo no parseable se
    # conserva VERBATIM: una fecha imposible como `2025-99-99` debe llegar a
    # la etiqueta para que la puerta no_lookahead la señale como defecto, no
    # esfumarse en un `unknown` que ninguna puerta sabria acusar (FIX5-10).
    date_value = _norm_date(raw_date) or (str(raw_date).strip() if raw_date is not None else None)

    year_int: int | None = None
    if fiscal_year is not None:
        try:
            year_int = int(fiscal_year)
        except (TypeError, ValueError):
            year_int = None

    if date_value and fiscal_quarter:
        return f"{date_value}:{fiscal_quarter}", year_int, str(fiscal_quarter)
    if year_int and fiscal_quarter:
        return f"{year_int}:{fiscal_quarter}", year_int, str(fiscal_quarter)
    if date_value:
        return str(date_value), year_int, None
    return "unknown", year_int, str(fiscal_quarter) if fiscal_quarter else None


def _rows(payload: list | dict) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


async def _free_data_snapshot(ticker: str, cik: str) -> dict[str, Any]:
    """Snapshot best-effort de filings EDGAR (10-K/10-Q) + macro FRED.

    Nunca lanza excepciones: cada fuente falla por separado y sin clave FRED
    el macro simplemente queda en None.
    """
    snapshot: dict[str, Any] = {
        "status": "ok",
        "recent_filings": [],
        "macro": None,
    }
    try:
        snapshot["recent_filings"] = await sec_edgar_connector.recent_filings(
            cik, forms=("10-K", "10-Q"), limit=5
        )
    except Exception as exc:
        snapshot["recent_filings"] = []
        snapshot["filings_error"] = redact_secrets(str(exc))[:200]
    try:
        snapshot["macro"] = await fred_connector.latest_observation("cpi")
    except Exception as exc:  # pragma: no cover - red defensiva
        snapshot["macro"] = None
        snapshot["macro_error"] = redact_secrets(str(exc))[:200]
    return snapshot



def _annual_fiscal_year(end: str, modal_fy_month: str | None) -> int:
    """Ano fiscal de un cierre anual SEC. Es el ano del ``end`` salvo en los
    ejercicios de 52/53 semanas que cierran la primera semana de enero
    (EXEL: 2025-01-03 es el FY2024, 2026-01-02 el FY2025): ahi el cierre cae
    en el ano siguiente y el dato iba etiquetado un ano de mas."""
    end_date = date.fromisoformat(str(end)[:10])
    year = end_date.year
    if end_date.month == 1 and end_date.day <= 7:
        try:
            modal = int(modal_fy_month) if modal_fy_month else None
        except (TypeError, ValueError):
            modal = None
        if modal in (None, 12, 1):
            year -= 1
    return year


def _fiscal_quarter_from_end(end: str, modal_fy_month: str | None) -> str | None:
    """Trimestre fiscal derivado del cierre del periodo contra el mes modal de
    cierre de ejercicio. El `fp` de companyfacts es el periodo fiscal DE LA
    PRESENTACION, no del dato: las comparativas trimestrales dentro de un 10-Q
    heredan el fp de ese 10-Q (caso real AAPL: dividendos pagados en abril o
    julio etiquetados Q1 porque la copia mas reciente salio en el 10-Q de Q1),
    asi que no sirve para etiquetar. Meses desde el cierre modal redondeados a
    trimestres: el propio mes de cierre (y su drift de 52/53 semanas, +-1 mes)
    es Q4; +3 meses es Q1; +6, Q2; +9, Q3. None sin ancla modal."""
    if not modal_fy_month:
        return None
    try:
        month = date.fromisoformat(str(end)).month
        modal = int(modal_fy_month)
    except (TypeError, ValueError):
        return None
    quarter = round(((month - modal) % 12) / 3)
    if quarter == 0:
        quarter = 4
    return f"Q{quarter}"

def _normalized_fiscal_month(end: str) -> str | None:
    """Mes de cierre fiscal normalizado: los ejercicios de 52/53 semanas que
    cierran en la primera semana de un mes pertenecen convencionalmente al mes
    anterior (VFC cierra el sabado mas cercano al 31 de marzo: 2023-04-01,
    2024-03-30, 2025-03-29 son todos "marzo"). Sin esa normalizacion el drift
    cruzando un cambio de mes parte la moda y deja fuera ejercicios validos.
    """
    try:
        d = date.fromisoformat(str(end))
    except (TypeError, ValueError):
        return None
    month = d.month - 1 if d.day <= 7 else d.month
    return f"{month or 12:02d}"


def _current_fiscal_month_from_anchors(anchors: dict[str, str]) -> str | None:
    """Mes vigente de cierre de ejercicio segun los ~5 filings anuales mas
    recientes (sus reportDate normalizados). Solo etiqueta trimestres; la
    admision anual va por ancla de filing por hecho, nunca por esta moda."""
    if not anchors:
        return None
    recent = sorted(anchors.values(), reverse=True)[:5]
    months = [m for m in (_normalized_fiscal_month(d) for d in recent) if m]
    if not months:
        return None
    return Counter(months).most_common(1)[0][0]


def _modal_fiscal_end_month(us_gaap: dict[str, Any]) -> str | None:
    """Fallback de etiquetado trimestral cuando no hay submissions: la
    admision anual NUNCA usa esta moda (es envenenable con ruido TTM;
    F353 la sustituyo por anclas de filing). Mes modal de cierre de
    ejercicio a partir de los hechos de flujo
    anuales candidatos (300-380 dias, fp=FY, 10-K/20-F). Los acumulados TTM de
    ~365 dias que cierran en fin de trimestre (caso real AA/AAL: revenue
    2019-04-01 -> 2020-03-31 etiquetado FY) pasan el filtro de duracion, pero
    su mes de cierre es minoritario frente al del ejercicio real.

    F353: la moda se computa sobre la VENTANA RECIENTE (ultimos ~5 anos de
    cierres anuales), no sobre toda la historia. Emisores que cambian de
    calendario fiscal (casos reales 28/09/2026: BRT Sep->Dec, ZWS Mar->Dec,
    CSR Abr->Dec, JEF Dic->Nov, CMP Dic->Sep, EYPT/MYGN/LHX Jun->Dic, FOR
    Dic->Sep, VFC Dic->Mar/Abr) quedaban congelados en el ano del cambio
    porque la historia vieja ganaba la moda y el filtro rechazaba los
    ejercicios nuevos. La ventana reciente adopta el calendario actual; la
    historia solo desempata, asi la proteccion anti-TTM de F28 sigue
    vigente (los TTM no cambian de mes: el ejercicio real reciente sigue
    ganando la moda). Mes normalizado (primeros 7 dias = mes anterior) para
    absorber el drift de 52/53 semanas cruzando cambio de mes.
    Devuelve None si no hay candidatos de flujo (emisor sin historia anual).
    """
    pairs = _fiscal_annual_pairs(us_gaap)
    if not pairs:
        return None
    return _recent_fiscal_mode(pairs)


def _fiscal_annual_pairs(us_gaap: dict[str, Any]) -> list[tuple[str, str]]:
    """Pares (mes normalizado, end) de todos los hechos de flujo anuales
    candidatos (300-380 dias, fp=FY, 10-K/20-F) sobre todo SEC_METRIC_MAP."""
    pairs: list[tuple[str, str]] = []
    reporting_currency = _sec_reporting_currency(us_gaap)
    for _metric, concepts, unit in SEC_METRIC_MAP:
        unit_keys = _sec_unit_keys(unit, reporting_currency)
        if unit_keys is None:
            continue
        unit, xbrl_unit_key = unit_keys
        for concept in concepts:
            entries = us_gaap.get(concept, {}).get("units", {}).get(xbrl_unit_key, [])
            for e in entries:
                if e.get("fp") != "FY" or e.get("form") not in {"10-K", "20-F"}:
                    continue
                start = e.get("start")
                if not start:
                    continue
                try:
                    span = (date.fromisoformat(str(e["end"])) - date.fromisoformat(str(start))).days
                except (TypeError, ValueError):
                    continue
                if not 300 <= span <= 380:
                    continue
                end = str(e.get("end") or "")
                if len(end) < 7:
                    continue
                month = _normalized_fiscal_month(end)
                if month is not None:
                    pairs.append((month, end))
    return pairs


def _recent_fiscal_mode(pairs: list[tuple[str, str]]) -> str:
    """Moda sobre la ventana reciente (ultimos ~5 anos de cierres); a empate,
    el mes con el cierre mas reciente (el calendario vigente)."""
    max_year = max(int(end[:4]) for _month, end in pairs)
    counts_recent: Counter[str] = Counter()
    latest_end: dict[str, str] = {}
    for month, end in pairs:
        if end > latest_end.get(month, ""):
            latest_end[month] = end
        if int(end[:4]) >= max_year - 5:
            counts_recent[month] += 1
    pool = counts_recent or Counter(m for m, _e in pairs)
    return max(pool, key=lambda m: (pool[m], latest_end.get(m, "")))



def _esef_snapshot_fingerprint(snapshot: dict[str, Any]) -> str:
    """Huella de contenido de los hechos del snapshot ESEF (solo "facts":
    la envoltura - fetched_at, origen, fxo_id - cambia en cada lectura sin
    cambiar un solo hecho)."""
    canonical = json.dumps(
        snapshot.get("facts", {}), sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sec_payload_fingerprint(facts_data: dict[str, Any]) -> str:
    """Huella de contenido del payload companyfacts (canonico, no bytes:
    el orden de claves del JSON no cambia la huella)."""
    canonical = json.dumps(
        facts_data, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _queue_fact(
    db: Session, fact: FinancialFact | None = None, **fields: Any
) -> None:
    """Acumula un hecho para insercion EN LOTE (una executemany por tanda en
    vez de una sentencia por fila: medido con companyfacts reales, CHTR
    5-nov-2026, 765 INSERT por refresh). La tanda se vuelca con
    ``_flush_fact_buffer`` antes de cualquier lectura de hechos. Sin tenant
    en la sesion cae al ORM: el guardia de tenancy de database.py
    (before_flush) manda ahi y esta via no lo esquiva.

    Acepta los campos como kwargs o una instancia TRANSITORIA (p.ej. si el
    llamador aun la consulta en memoria): de la instancia solo se encolan
    las columnas con valor no None, igual que al pasar campos sueltos."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        db.add(fact if fact is not None else FinancialFact(**fields))
        return
    if fact is not None:
        fields = {
            attr.key: getattr(fact, attr.key)
            for attr in FinancialFact.__mapper__.column_attrs
            if getattr(fact, attr.key) is not None
        }
    buffer = db.info.setdefault("_fact_bulk_buffer", [])
    fields["tenant_id"] = tenant_id
    buffer.append(fields)


def _flush_fact_buffer(db: Session) -> None:
    """Vuelca la tanda acumulada en UNA insercion en lote. Los defaults de
    columna (created_at/updated_at) se aplican por fila igual que en ORM;
    no hay listeners por fila de FinancialFact que puedan saltarse."""
    rows = db.info.pop("_fact_bulk_buffer", None)
    if rows:
        db.execute(insert(FinancialFact), rows)
        # La tanda Core no pasa por la sesion: las filas viejas borradas con
        # DML Core (_replace_*_data) pueden seguir en el identity map y
        # sqlite REUSA rowids, asi que un SELECT ORM posterior podria
        # materializar el objeto viejo con el id reciclado (fantasma). Se
        # caducan los FinancialFact cacheados: la proxima lectura los trae
        # frescos de la base. En postgres (secuencias) no ocurre, pero la
        # caducidad es correcta en ambos.
        for instance in db.identity_map.values():
            if isinstance(instance, FinancialFact):
                db.expire(instance)


def _latest_filed_date(us_gaap: dict[str, Any]):
    """Fecha `filed` mas reciente de los hechos companyfacts, o None."""
    latest = None
    # Un filing repite su fecha en miles de hechos/conceptos. Validar cada
    # literal una vez por payload (tambien los invalidos), sin cache global.
    seen: set[str] = set()
    for concept in (us_gaap or {}).values():
        for entries in ((concept or {}).get("units") or {}).values():
            for entry in entries or []:
                raw = str((entry or {}).get("filed") or "")[:10]
                if raw in seen:
                    continue
                seen.add(raw)
                try:
                    parsed = date.fromisoformat(raw)
                except ValueError:
                    continue
                if latest is None or parsed > latest:
                    latest = parsed
    return latest


class FinancialIngestionService:
    """Normalize provider data into auditable financial facts."""

    async def refresh_from_fmp(
        self,
        db: Session,
        company: Company,
        client: FMPClient | None = None,
        # FMP free tier rejects limit>=6 on /stable statements with 402;
        # 5 periods is the deepest history the free key serves.
        limit: int = 5,
    ) -> dict[str, Any]:
        fmp = client or FMPClient()
        ticker = company.ticker.upper()

        income = _rows(await fmp.income_statement(ticker, limit=limit))
        balance = _rows(await fmp.balance_sheet(ticker, limit=limit))
        cash_flow = _rows(await fmp.cash_flow(ticker, limit=limit))
        ratios = _rows(await fmp.ratios(ticker, limit=limit))
        profile = _rows(await fmp.company_profile(ticker))

        document = self._source_document(db, company)
        self._replace_fmp_data(db, company, document)

        statements = 0
        facts = 0
        rows_rechazadas_por_symbol = 0
        filling_dates: list[date] = []
        seen_keys: set[tuple[str, str]] = set()
        for statement_type, rows, specs in [
            ("income", income, INCOME_METRICS),
            ("balance_sheet", balance, BALANCE_METRICS),
            ("cash_flow", cash_flow, CASH_FLOW_METRICS),
            ("ratios", ratios, RATIO_METRICS),
        ]:
            for row in rows:
                # Cada fila declara su emisor: una fila de OTRA sociedad en el
                # payload (el endpoint no siempre filtra) no puede atribuirse a
                # este ticker - contaminaria la serie y el crecimiento derivado
                # (FIX5-3). Una fila sin `symbol` no puede contradecirse y se
                # acepta como hasta ahora.
                if _norm_symbol(row.get("symbol") or ticker) != _norm_symbol(ticker):
                    rows_rechazadas_por_symbol += 1
                    continue
                statements += self._add_statement(
                    db=db,
                    company=company,
                    document=document,
                    statement_type=statement_type,
                    row=row,
                )
                facts += self._add_facts(
                    db=db,
                    company=company,
                    document=document,
                    row=row,
                    specs=specs,
                    seen=seen_keys,
                )
                filled = _norm_date(row.get("fillingDate"))
                if filled:
                    filling_dates.append(date.fromisoformat(filled))

        drop_shadowed_facts(db, company.id, document.id, tenant_condition(db))
        facts += self._add_derived_facts(db, company, document)
        facts += self._add_profile_facts(db, company, document, profile)
        await self._add_spot_price(db, company, fmp, ticker)
        if filling_dates:
            # FIX de la publicacion: los hechos apuntan a este documento y sin
            # fecha de publicacion el guard point-in-time nunca podia disparar
            # su eje de publicacion.
            document.published_at = datetime.combine(
                max(filling_dates), datetime.min.time(), tzinfo=UTC
            )

        document.metadata_ = {
            **(document.metadata_ or {}),
            "provider": "FMP",
            "last_refreshed_at": datetime.now(UTC).isoformat(),
            "income_rows": len(income),
            "balance_rows": len(balance),
            "cash_flow_rows": len(cash_flow),
            "ratio_rows": len(ratios),
        }
        db.commit()

        return {
            "status": "ingested",
            "ticker": ticker,
            "provider": "FMP",
            "source_document_id": document.id,
            "facts_imported": facts,
            "statements_imported": statements,
            "rows_rechazadas_por_symbol": rows_rechazadas_por_symbol,
            "latest_periods": self.latest_periods(db, company),
            "valuation_input_ready": self.valuation_input_ready(db, company),
        }

    async def refresh_from_sec(
        self,
        db: Session,
        company: Company,
        as_of: date | None = None,
    ) -> dict[str, Any]:
        """Ingesta de fundamentales SEC. ``as_of`` es un corte de INFORMACION:
        solo entra lo ya publicado (``filed``) en esa fecha. Con ``as_of=None``
        no se filtra por fecha y el resultado lo declara (FIX5-1)."""
        from app.services.connectors.sec_edgar import drain_mirror_serves

        drain_mirror_serves()  # marca el inicio de ESTA corrida
        sec = SECClient()
        ticker = company.ticker.upper()

        try:
            # El nombre de la ficha habilita el fallback por línea US para
            # listados locales de emisores 40-F/20-F (contraste de razón
            # social dentro de cik_for_ticker; fail closed sin él).
            cik = await sec.cik_for_ticker(
                ticker,
                entity_name=str(getattr(company, "name", "") or ""),
                exchange=str(getattr(company, "exchange", "") or ""),
            )
        except Exception as e:
            raise RuntimeError(f"SEC fetch failed: {e}") from e

        if not cik:
            raise RuntimeError(f"Sin CIK para {ticker}: este emisor no reporta a la SEC; usa la fuente de su mercado local (ESEF para emisores de la UE)")

        try:
            facts_data = await sec.company_facts(cik)
        except Exception as e:
            raise RuntimeError(f"SEC fetch failed: {e}") from e

        # La entidad del payload debe ser la que se resolvio para el ticker y la
        # que dice la ficha: `company_tickers.json` tiene entradas duplicadas
        # para el mismo ticker (tickers reutilizados tras un delisting) y un
        # manifest local desactualizado puede resolver el CIK de OTRO emisor.
        # Sin este contraste, los hechos de Apple acababan en la ficha de ABCD
        # con confidence=0.95 (FIX5-6). Fail closed: sin entidad que contrastar
        # (payload sin `cik` declarado, que la API real nunca produce) no hay
        # nada que falsificar y la ingesta sigue igual que antes.
        payload_cik = str(facts_data.get("cik") or "").strip()
        resolved_cik = str(cik).zfill(10)
        card_cik = str(getattr(company, "cik", "") or "").strip()
        if payload_cik:
            payload_cik = payload_cik.zfill(10)
            mismatches = []
            if payload_cik != resolved_cik:
                mismatches.append(f"CIK resuelto {resolved_cik}")
            if card_cik and payload_cik != card_cik.zfill(10):
                mismatches.append(f"CIK de la ficha {card_cik.zfill(10)}")
            if mismatches:
                raise RuntimeError(
                    f"CIK del payload {payload_cik} != {' y '.join(mismatches)} "
                    f"para {ticker}: entidad ambigua, no se atribuyen hechos de "
                    "otro emisor (fail closed)"
                )

        # Mismo ticker, otro emisor: fuera de EE. UU. el símbolo de EDGAR no
        # identifica a nadie (PRIM en BME y Perimeter Solutions en NYSE son
        # ambos «PRM»; sus 10-K acabaron en la ficha de PRIM y el DCF dio 198 €
        # con la acción a 12,30). Con listado extranjero la razón social de la
        # SEC tiene que casar con la de la ficha. Fail closed, y lo que un
        # refresco anterior atribuyó al homónimo (hechos de ESTE documento SEC
        # y el CIK de la ficha) se retira: nunca fue del emisor.
        identity_problem = sec_identity_mismatch(
            company_name=getattr(company, "name", None),
            exchange=getattr(company, "exchange", None),
            sec_entity_name=str(facts_data.get("entityName") or ""),
        )
        if identity_problem:
            self._retire_foreign_sec_data(db, company, ticker, resolved_cik)
            raise RuntimeError(
                f"SEC para {ticker}: {identity_problem}; no se atribuyen sus "
                "hechos (usa la fuente de su mercado local, p. ej. ESEF)"
            )

        # Reparar solo la identidad ausente, despues de las guardas anteriores
        # y antes del atajo unchanged. El ticker resuelto no basta para escribir
        # master: exigimos CIK numerico del propio payload y razon social compatible.
        # Sin commit adicional: persiste con el flujo normal del refresh.
        if (
            not card_cik
            and payload_cik.isascii()
            and payload_cik.isdigit()
            and len(payload_cik) == 10
            and int(payload_cik) > 0
            and payload_cik == resolved_cik
            and names_compatible(company.name or "", str(facts_data.get("entityName") or ""))
        ):
            company.cik = resolved_cik

        # Huella del payload + version de reglas: si nada cambio desde la
        # ultima ingesta completa, el recomputo seria identico (F353: la
        # misma importacion dos veces es idempotente) y se omite ENTERO: sin
        # pasadas de recoleccion, sin borrado/reescritura de hechos, sin
        # resync de chunks. Anclas/indice se verifican siempre: pueden cambiar
        # aunque companyfacts sea identico. Medido con
        # companyfacts reales (CHTR/TSLA/MSFT, 5-nov-2026): un refresh sin
        # cambios costaba ~800 sentencias (765 INSERT identicos) y ~21-33k
        # entradas XBRL reescaneadas por empresa; con la huella son 2 SELECT.
        # Un corte as_of NUNCA salta ni ESCRIBE la huella: su resultado es un
        # recorte deliberado de la historia, no el estado vigente, y ademas
        # INVALIDA la huella guardada (ver mas abajo) para que el siguiente
        # refresh completo reingiera.
        document = self._source_document_sec(db, company, ticker)
        payload_fingerprint = (
            f"{SEC_INGESTION_RULES_VERSION}:{_sec_payload_fingerprint(facts_data)}"
        )
        # Evidencia de calendario a nivel de filing (submissions). Fail
        # closed: sin anclas no entra NINGUN hecho anual (la cobertura
        # parcial queda visible en el resultado); los trimestres siguen su
        # flujo normal. Nunca se sustituye por una moda de hechos: esa moda
        # es envenenable con ruido TTM y una fecha de portada de 10-K no.
        try:
            annual_anchors = await sec.annual_report_anchors(cik)
        except Exception:  # noqa: BLE001 - fail closed anual, no romper trimestres
            annual_anchors = {}
        # Indice de filings del emisor para verificar el carril DEI: un hecho
        # de portada que cita un accession que el indice ya no lista no es
        # verificable y NO entra (regla de oro: OFICIAL solo si el indice lo
        # verifica). Fail closed: indice caido -> None -> no entra ningun DEI.
        try:
            index_accessions: set[str] | None = await sec.index_accessions(cik)
        except Exception:  # noqa: BLE001 - fail closed DEI, no romper lo demas
            index_accessions = None

        # Plan B: el último filing anual (10-K/20-F/40-F) que companyfacts no
        # trae se lee de su propia instancia XBRL en EDGAR (TSM: 20-F 2025 sin
        # un hecho IFRS en companyfacts). Solo valoración vigente (sin as_of);
        # reutiliza el índice submissions ya leído para las anclas.
        filing_instance = (
            await _merge_latest_filing_instance(sec, cik, facts_data) if as_of is None else None
        )
        if filing_instance:
            document.metadata_ = {**(document.metadata_ or {}), "sec_filing_instance": filing_instance}
            payload_fingerprint = (
                f"{SEC_INGESTION_RULES_VERSION}:{_sec_payload_fingerprint(facts_data)}"
            )
        anchor_fingerprint = _sec_payload_fingerprint({
            "anchors": dict(annual_anchors),
            "partial": bool(getattr(annual_anchors, "partial", False)),
            "source": getattr(annual_anchors, "source", "sec-submissions"),
            "note": getattr(annual_anchors, "note", None),
            "index_accessions": sorted(index_accessions) if index_accessions is not None else None,
        })
        # Transport provenance is part of shortcut eligibility, even when
        # mirror bytes and anchors match the last direct SEC refresh exactly.
        mirror_serves = drain_mirror_serves()
        if as_of is None and not mirror_serves and (document.metadata_ or {}).get(
            "sec_payload_fingerprint"
        ) == payload_fingerprint and (document.metadata_ or {}).get(
            "sec_anchor_fingerprint"
        ) == anchor_fingerprint:
            # Caller-owned pending rows still need the normal refresh flush.
            db.flush()
            return {
                "status": "unchanged",
                "ticker": ticker,
                "provider": "SEC",
                "source_document_id": document.id,
                "facts_imported": 0,
                "cik": cik,
                "as_of": None,
                "date_filter_applied": False,
                "conflicts": None,
                "free_data": None,
                "fy_periods": (document.metadata_ or {}).get("fy_periods") or [],
                "annual_anchored_filings": None,
                "annual_anchor_source": getattr(annual_anchors, "source", "sec-submissions"),
                "annual_anchor_partial": bool(getattr(annual_anchors, "partial", False)),
                "annual_anchor_note": getattr(annual_anchors, "note", None),
                "mirror": None,
                "unchanged": True,
            }

        # Drop a buffer left by a prior rolled-back ingestion.
        db.info.pop("_fact_bulk_buffer", None)

        us_gaap = facts_data.get("facts", {}).get("us-gaap", {})
        # Un concepto incidental US GAAP (p. ej. SharePrice histórico) no
        # oculta los estados IFRS. US GAAP con hechos financieros conserva
        # la prioridad; nunca se mezclan ambas taxonomías.
        metric_map = SEC_METRIC_MAP
        taxonomy = "us-gaap"
        if not _has_mapped_sec_facts(us_gaap) and facts_data.get("facts", {}).get("ifrs-full"):
            us_gaap = facts_data["facts"]["ifrs-full"]
            metric_map = sec_ifrs_metric_map_for(us_gaap)
            taxonomy = "ifrs-full"
        # Plan C: lo que el emisor etiqueta con conceptos PROPIOS (capex de CNQ,
        # FRE de KKR) no está en companyfacts; se lee del último anual y entra
        # al final de la lista de su métrica (el concepto estándar siempre
        # gana). Solo valoración vigente; sin red si la resolución del mismo
        # accession ya está en el documento. Un fallo nunca rompe la ingesta.
        if as_of is None:
            from app.services import sec_extension_facts

            try:
                extension_map = await sec_extension_facts.resolve_latest_filing(
                    sec, cik, company, facts_data, taxonomy, metric_map, set(ANNUAL_REPORT_FORMS),
                    cached=(document.metadata_ or {}).get("sec_extension_map"),
                )
            except Exception:  # noqa: BLE001 - plan C: sin él, companyfacts sigue igual
                extension_map = None
            if extension_map:
                metric_map = sec_extension_facts.apply_resolution(facts_data, taxonomy, metric_map, extension_map)
                us_gaap = facts_data["facts"][taxonomy]
                document.metadata_ = {
                    **(document.metadata_ or {}),
                    "sec_extension_map": {k: v for k, v in extension_map.items() if k != "reused"},
                }
        # Inversiones a corto que solo se leen como total combinado − caja (regla 15).
        us_gaap, metric_map = with_derived_short_term_investments(us_gaap, metric_map)
        # Arrendamiento operativo total de los 10-Q que solo etiquetan no corriente + corriente (regla 17).
        us_gaap, metric_map = with_derived_operating_lease_total(us_gaap, metric_map)
        # Amortizaciones IFRS como depreciación + amortización del mismo filing (regla 20).
        us_gaap, metric_map = with_derived_ifrs_depreciation_amortisation(us_gaap, metric_map)
        # Resultado operativo US GAAP sin OperatingIncomeLoss, con cuadre de dos caminos (regla 21).
        us_gaap, metric_map = with_derived_operating_income(us_gaap, metric_map)
        # Divisa de reporte del filer (10-K: USD; 20-F en US GAAP: CNY, TWD...).
        # Cada hecho monetario se guarda con ELLA como unidad.
        reporting_currency = _sec_reporting_currency(us_gaap)

        # published_at = presentacion mas reciente (campo `filed` de companyfacts)
        # para que la procedencia OFICIAL tenga fecha; nunca se inventa.
        latest_filed = _latest_filed_date(us_gaap)
        if latest_filed is not None and (
            document.published_at is None
            or document.published_at.date() < latest_filed
        ):
            document.published_at = datetime(
                latest_filed.year, latest_filed.month, latest_filed.day, tzinfo=UTC
            )

        facts_imported = 0
        cash_restricted_years: set[int] = set()
        concept_usage: dict[str, dict[str, Any]] = {}
        capital_provenance = dict((document.metadata_ or {}).get("capital_fact_provenance") or {})
        # La moda SOLO etiqueta trimestres (los 10-Q no declaran su cierre de
        # ejercicio por hecho); la admision anual va por ancla de filing.
        modal_fy_month = _current_fiscal_month_from_anchors(
            annual_anchors
        ) or _modal_fiscal_end_month(us_gaap)
        bank_like = _is_bank_like(company)
        # Etiqueta del ejercicio que usa el propio emisor (dei:DocumentFiscalYearFocus, campo `fy` de su
        # periodo propio en cada 10-K): 1 en los que nombran el ejercicio por su año de inicio (cierre a
        # finales de enero: «fiscal 2025» = cierre 30-ene-2026), 0 en el resto (regla 22).
        fy_label_offset = dei_label_offset(us_gaap)

        # Pre-computo anual (funciones puras sobre companyfacts), ANTES del
        # replace, para que el borrado sea selectivo por (metric, period):
        # solo se reescriben los ejercicios que este import re-autoriza
        # (un restatement machaca la cifra vieja) y se conservan los FY
        # validos que ya no son re-anclables (p.ej. calendario anterior
        # cuyos filings salieron de la ventana de submissions).
        annual_by_metric: dict[str, dict[str, dict[str, Any]]] = {}
        restated_fy_keys: list[tuple[str, str]] = []
        # Regla B: motivos de hueco de total_debt (0 declarado con evidencia de
        # deuda) por ambito; se persisten en la metadata del documento.
        zero_notes_annual: dict[str, dict[str, Any]] = {}
        zero_notes_quarterly: dict[str, dict[str, Any]] = {}
        zero_notes_ytd: dict[str, dict[str, Any]] = {}
        total_debt_unit_key: str | None = None
        for metric, concepts, unit in metric_map:
            unit_keys = _sec_unit_keys(unit, reporting_currency)
            if unit_keys is None:
                continue
            unit, xbrl_unit_key = unit_keys
            if metric == "revenue":
                metric_concepts = _revenue_concepts_for(concepts, bank_like)
            elif metric == "interest_expense":
                metric_concepts = _interest_expense_concepts_for(
                    concepts, bank_like
                )
            else:
                metric_concepts = concepts
            by_end = _merge_for_metric(
                _collect_by_concept(
                    us_gaap,
                    metric_concepts,
                    xbrl_unit_key,
                    forms=ANNUAL_REPORT_FORMS,
                    periods={"FY"},
                    min_span=300,
                    max_span=380,
                    annual_anchors=annual_anchors,
                    as_of=as_of,
                    require_start=metric in CAPITAL_FLOW_METRICS,
                ),
                metric,
                zero_notes_annual,
            )
            if metric == "total_debt":
                total_debt_unit_key = xbrl_unit_key
            if metric == "revenue" and bank_like:
                # Bancos: rellena solo los periodos sin tag agregado.
                for end, entry in _compose_bank_revenue(
                    us_gaap,
                    forms=ANNUAL_REPORT_FORMS,
                    periods={"FY"},
                    min_span=300,
                    max_span=380,
                    annual_anchors=annual_anchors,
                    as_of=as_of,
                ).items():
                    by_end.setdefault(end, entry)
            if by_end:
                # El cap se aplica AQUI, no en la insercion: las claves del
                # replace y el reporte de cobertura reflejan EXACTAMENTE lo
                # insertado. Lo que queda fuera del cap no se borra: si ya
                # estaba verificado en DB se preserva (borrarlo sin
                # reinsertarlo perderia historia valida).
                capped = dict(
                    sorted(by_end.items(), key=lambda kv: str(kv[0]), reverse=True)[:20]
                )
                annual_by_metric[metric] = capped
                restated_fy_keys.extend((metric, f"{end}:FY") for end in capped)

        # Regla B paso 2: cifra documentada con fuente gratuita (FMP, instancia
        # XBRL del filing, yfinance) antes que hueco. Solo valoración vigente:
        # FMP/yfinance son fotos actuales, anacrónicas en un corte as_of.
        if as_of is None and zero_notes_annual and total_debt_unit_key is not None:
            total_debt_recovered = await _recover_total_debt_gaps(
                sec,
                cik,
                ticker,
                zero_notes_annual,
                xbrl_unit_key=total_debt_unit_key,
            )
            if total_debt_recovered:
                td_recovered_ends = sorted(total_debt_recovered)
                annual_td = annual_by_metric.setdefault("total_debt", {})
                for end in td_recovered_ends:
                    annual_td[end] = total_debt_recovered[end]
                restated_fy_keys.extend(
                    ("total_debt", f"{end}:FY") for end in td_recovered_ends
                )

        # Historia trimestral: el import solo re-inserta los 12 trimestres mas
        # recientes por metrica, y _replace_sec_data borra todos los trimestres
        # del documento. Sin esta foto, cada refresh perdia en silencio los
        # trimestres que salen de la ventana (los FY ya se preservan, F353).
        prior_quarters = self._snapshot_sec_quarters(db, company, document)
        quarter_ends_by_metric: dict[str, set[str]] = {}
        quarter_unit_by_metric: dict[str, str] = {}

        self._replace_sec_data(
            db, company, document, restated_fy_keys=restated_fy_keys
        )

        for metric, concepts, unit in metric_map:
            unit_keys = _sec_unit_keys(unit, reporting_currency)
            if unit_keys is None:
                continue
            unit, xbrl_unit_key = unit_keys
            # --- Trimestres (10-Q): mismas reglas de fusion por `end` ---
            # fp Q1-Q4 + form 10-Q; flujo = 70-110 dias (trimestre real; los
            # acumulados YTD de ~180 dias y los TTM quedan fuera); instantaneos
            # (balance, sin start) pasan. fiscal_year queda NULL a proposito:
            # los consumidores anuales seleccionan por fiscal_year (y los que
            # ordenan por el usan nullslast), asi las filas :Qn nunca se
            # confunden con el ejercicio anual. period = "<end>:Q<n>". La
            # etiqueta <n> se deriva del cierre contra el mes modal de cierre
            # de ejercicio: el fp de companyfacts es el periodo fiscal DE LA
            # PRESENTACION (las comparativas heredan el fp del 10-Q que las
            # trae), no el del dato. Fallback a fp sin ancla modal.
            if metric == "revenue":
                metric_concepts_q = _revenue_concepts_for(concepts, bank_like)
            elif metric == "interest_expense":
                metric_concepts_q = _interest_expense_concepts_for(
                    concepts, bank_like
                )
            else:
                metric_concepts_q = concepts
            by_end_q = _merge_for_metric(
                _collect_by_concept(
                    us_gaap,
                    metric_concepts_q,
                    xbrl_unit_key,
                    forms={"10-Q"},
                    periods={"Q1", "Q2", "Q3", "Q4"},
                    min_span=70,
                    max_span=110,
                    as_of=as_of,
                    # FIX5-8: shares_diluted es un promedio ponderado (flujo).
                    # Sin ancla trimestral, un saldo instantaneo de portada
                    # entraba como '<fecha>:Qn' y el mismo trimestre acababa
                    # con dos filas shares_diluted.
                    require_start=metric == "shares_diluted" or metric in CAPITAL_FLOW_METRICS,
                ),
                metric,
                zero_notes_quarterly,
            )
            if metric == "revenue" and bank_like:
                for end, entry in _compose_bank_revenue(
                    us_gaap,
                    forms={"10-Q"},
                    periods={"Q1", "Q2", "Q3", "Q4"},
                    min_span=70,
                    max_span=110,
                    as_of=as_of,
                ).items():
                    by_end_q.setdefault(end, entry)
            if metric not in NON_ADDITIVE_FLOWS:
                # El estado de flujos de efectivo de un 10-Q suele venir SOLO
                # acumulado (3, 6 y 9 meses: AAPL, flujo operativo y capex),
                # asi que el filtro de 70-110 dias dejaba sin Q2/Q3. Se derivan
                # restando acumulados del mismo ejercicio: Q(t) = YTD(t) -
                # YTD(t-1). Un trimestre de 3 meses presentado siempre gana;
                # las filas derivadas van con is_reported=False (INFERIDO).
                ytd_by_end = _merge_for_metric(
                    _collect_by_concept(
                        us_gaap,
                        metric_concepts_q,
                        xbrl_unit_key,
                        forms={"10-Q"},
                        periods={"Q1", "Q2", "Q3", "Q4"},
                        min_span=150,
                        max_span=290,
                        as_of=as_of,
                        require_start=True,
                    ),
                    metric,
                    zero_notes_ytd,
                )
                for end, entry in _quarters_from_ytd(by_end_q, ytd_by_end).items():
                    by_end_q.setdefault(end, entry)
            if by_end_q:
                q_sorted = sorted(
                    by_end_q.values(), key=lambda e: str(e["end"]), reverse=True
                )[:12]
                for entry in q_sorted:
                    val = _decimal(entry.get("val"))
                    if val is None:
                        continue
                    if metric == "short_term_investments" and _cash_includes_investments(
                        concept_usage, str(entry["end"])
                    ):
                        continue
                    if metric == "capital_expenditure":
                        val = -val
                    fp = _fiscal_quarter_from_end(
                        str(entry["end"]), modal_fy_month
                    ) or str(entry["fp"])
                    derived_from_ytd = bool(entry.get("_derived_from_ytd"))
                    _queue_fact(
                        db,
                        **{
                            "company_id": company.id,
                            "metric": metric,
                            "value": val,
                            "unit": unit,
                            "period": f"{entry['end']}:{fp}",
                            "fiscal_year": None,
                            "fiscal_quarter": fp,
                            "source_id": document.id,
                            "source_type": "SEC",
                            "is_reported": not derived_from_ytd and not _synthetic(entry),
                            "confidence": Decimal("0.85") if derived_from_ytd or _synthetic(entry) else Decimal("0.9"),
                            "accession_number": entry.get("accn"),
                            "filed": _publication_date(entry),
                        }
                    )
                    # Misma proveniencia por periodo que el bucle anual:
                    # clave "<end>:<fp>" para no colisionar con el FY.
                    concept_usage.setdefault(metric, {})[
                        f"{entry['end']}:{fp}"
                    ] = entry.get("_concept")
                    if metric in CAPITAL_PROVENANCE_METRICS:
                        capital_provenance.setdefault(metric, {})[f"{entry['end']}:{fp}"] = {
                            "filed": entry.get("filed"), "concept": entry.get("_concept"),
                        }
                    facts_imported += 1
                    quarter_ends_by_metric.setdefault(metric, set()).add(
                        str(entry["end"])
                    )
                    quarter_unit_by_metric[metric] = unit
            # Los alias se FUSIONAN, no "gana el primero que informe": muchos
            # filers migraron de tag (Revenues -> SalesRevenueNet ->
            # RevenueFromContractWithCustomer...) y el tag antiguo queda
            # congelado en el pasado. Fusion por periodo (`end`) conservando
            # el `filed` mas reciente: mismo periodo bajo dos tags = una sola
            # vez, con su presentacion mas reciente (recast incluido).
            # OJO: `fy` es el ANIO DEL FILING, no el del periodo. Un 10-K de
            # FY2025 trae revenue de 2025, 2024 y 2023; el ano fiscal correcto
            # es el del `end`. Ante re-presentaciones del mismo periodo manda
            # el `filed` mas reciente, pero DENTRO de cada tag: comparar tags
            # distintos entre si es lo que descartaba una de las partes de
            # `intangible_assets` en vez de sumarlas.
            by_end = annual_by_metric.get(metric) or {}
            if by_end:
                # Ya capeado en el pre-computo (~2 eras completas); la
                # cobertura real queda en fy_periods del resultado.
                annual_sorted = sorted(
                    by_end.values(), key=lambda e: str(e["end"]), reverse=True
                )
                for entry in annual_sorted:
                    val = _decimal(entry.get("val"))
                    if val is None:
                        continue
                    if metric == "short_term_investments" and _cash_includes_investments(
                        concept_usage, str(entry["end"])
                    ):
                        continue
                    if metric == "capital_expenditure":
                        val = -val
                    if (
                        metric == "cash_and_equivalents"
                        and entry.get("_concept")
                        == "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"
                    ):
                        cash_restricted_years.add(_annual_fiscal_year(str(entry["end"]), modal_fy_month) - fy_label_offset)
                    _queue_fact(
                        db,
                        **{
                            "company_id": company.id,
                            "metric": metric,
                            "value": val,
                            "unit": unit,
                            "period": f"{entry['end']}:FY",
                            "fiscal_year": _annual_fiscal_year(str(entry["end"]), modal_fy_month) - fy_label_offset,
                            "fiscal_quarter": "FY",
                            "source_id": document.id,
                            "source_type": "SEC",
                            "is_reported": not _synthetic(entry)
                            and not entry.get("_third_party_recovered"),
                            "confidence": (
                                Decimal("0.9")
                                if _synthetic(entry)
                                else (
                                    Decimal("0.85")
                                    if entry.get("_third_party_recovered")
                                    else Decimal("0.95")
                                )
                            ),
                            "accession_number": entry.get("accn"),
                            "filed": _publication_date(entry),
                        }
                    )
                    # Record which XBRL concept produced the value. Several
                    # metrics accept alternative tags with different scopes, so
                    # without this the definition of a series can change between
                    # years with nothing in the database saying so. The map is
                    # written to the document below (FinancialFact has no
                    # free-form column, and this is per-run provenance).
                    concept_usage.setdefault(metric, {})[str(entry["end"])] = entry.get(
                        "_concept"
                    )
                    if metric in CAPITAL_PROVENANCE_METRICS:
                        capital_provenance.setdefault(metric, {})[f"{entry['end']}:FY"] = {
                            "filed": entry.get("filed"), "concept": entry.get("_concept"),
                        }
                    facts_imported += 1

        facts_imported += self._restore_sec_quarters(
            db,
            company,
            document,
            prior_quarters,
            quarter_ends_by_metric,
            quarter_unit_by_metric,
        )

        # --- dei:EntityCommonStockSharesOutstanding (portada 10-K/10-Q) ---
        # El saldo de acciones en circulacion lo reporta todo emisor SEC en la
        # PORTADA del filing (namespace dei), no necesariamente como hecho
        # us-gaap: sin esta pasada empresas con todo reportado (caso real UNH)
        # salian N/D en dilucion. Son instantes de portada: su `end` es la
        # fecha "as of" de la portada, NO el cierre fiscal - por eso NO pasan
        # el anclaje anual (su mes nunca es el del cierre) y se guardan con
        # fiscal_year/fiscal_quarter NULL y sufijo :DEI (re-autorizados en cada
        # refresh por la regla fiscal_quarter IS NULL de _replace_sec_data).
        # Multi-clase (META, GOOGL, BRK.B, ASTS): la SEC no consolida las
        # clases en companyfacts (van por dimension); esas clases entran por
        # el carril per-clase, no por aqui.
        dei = facts_data.get("facts", {}).get("dei", {}) or {}
        ecso_entries = (
            dei.get("EntityCommonStockSharesOutstanding", {})
            .get("units", {})
            .get("shares", [])
        )
        ecso_by_end: dict[str, dict[str, Any]] = {}
        for entry in ecso_entries:
            if entry.get("form") not in SHARES_OUTSTANDING_FORMS:
                continue
            # Verificacion contra el indice (no el anclaje anual: el `end` de
            # portada nunca casa con el cierre fiscal). Sin el accn listado en
            # submissions el hecho de portada no es verificable: no entra.
            if index_accessions is None or entry.get("accn") not in index_accessions:
                continue
            if as_of is not None and not _published_by(entry, as_of):
                continue
            end = str(entry.get("end") or "")
            if not end:
                continue
            current = ecso_by_end.get(end)
            if current is None or str(entry.get("filed") or "") > str(
                current.get("filed") or ""
            ):
                ecso_by_end[end] = entry
        for end in sorted(ecso_by_end, reverse=True):
            entry = ecso_by_end[end]
            val = _decimal(entry.get("val"))
            if val is None or val <= 0:
                continue
            period = f"{end}:DEI"
            # El concepto us-gaap ya informo este mismo saldo con el mismo
            # `end` (mismo filing): no duplicar la fila.
            existing = annual_by_metric.get("shares_outstanding", {})
            if end in existing:
                continue
            _queue_fact(
                db,
                **{
                    "company_id": company.id,
                    "metric": "shares_outstanding",
                    "value": val,
                    "unit": "shares",
                    "period": period,
                    "fiscal_year": None,
                    "fiscal_quarter": None,
                    "source_id": document.id,
                    "source_type": "SEC",
                    "is_reported": True,
                    "confidence": Decimal("0.95"),
                    "accession_number": entry.get("accn"),
                    "filed": _publication_date(entry),
                }
            )
            concept_usage.setdefault("shares_outstanding", {})[period] = (
                "dei:EntityCommonStockSharesOutstanding"
            )
            capital_provenance.setdefault("shares_outstanding", {})[period] = {
                "filed": entry.get("filed"),
                "concept": "dei:EntityCommonStockSharesOutstanding",
            }
            facts_imported += 1

        if concept_usage:
            existing_meta = dict(document.metadata_ or {})
            existing_meta["xbrl_concept_by_metric_period"] = concept_usage
            existing_meta["capital_fact_provenance"] = capital_provenance
            # Taxonomia leida (us-gaap o ifrs-full): procedencia del concepto.
            existing_meta["xbrl_taxonomy"] = taxonomy
            document.metadata_ = existing_meta

        # La tanda en lote tiene que estar EN LA BASE antes de cualquier
        # lectura de hechos (shadows, derivadas, conflictos, chunks).
        _flush_fact_buffer(db)
        drop_shadowed_facts(db, company.id, document.id, tenant_condition(db))
        if fy_label_offset:
            # Los ejercicios SEC conservados de imports anteriores (fuera de la ventana re-anclable) pasan
            # a la misma etiqueta: dos cierres distintos no pueden compartir año fiscal.
            for fact in db.scalars(select(FinancialFact).where(
                    FinancialFact.company_id == company.id, FinancialFact.source_type == "SEC",
                    FinancialFact.fiscal_quarter == "FY", FinancialFact.fiscal_year.is_not(None),
                    tenant_condition(db))):
                want = _annual_fiscal_year(str(fact.period)[:10], modal_fy_month) - fy_label_offset
                if fact.fiscal_year != want:
                    fact.fiscal_year = want
            db.flush()

        if cash_restricted_years:
            document.metadata_ = {
                **(document.metadata_ or {}),
                # Nota de cobertura: estos ejercicios usan caja + caja
                # restringida (el emisor dejo de reportar caja estricta).
                # La deuda neta derivada es ligeramente optimista en ellos.
                "cash_includes_restricted_periods": sorted(cash_restricted_years),
            }
        facts_imported += self._derive_sec_metrics(
            db, company, document, debt_signal_latest_end=_latest_debt_signal_end(us_gaap)
        )

        conflicts: list[str] = []
        sec_facts = list(
            db.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id == company.id,
                    FinancialFact.source_type == "SEC",
                )
            )
        )
        # Batch: every FMP fact for the company once, matched in Python
        # instead of one query per SEC fact.
        fmp_by_key = {
            (fact.metric, fact.period): fact
            for fact in db.scalars(
                select(FinancialFact).where(
                    FinancialFact.company_id == company.id,
                    FinancialFact.source_type == "FMP",
                )
            ).all()
        }
        for sec_fact in sec_facts:
            fmp_fact = fmp_by_key.get((sec_fact.metric, sec_fact.period))
            if fmp_fact is not None:
                sec_val = float(sec_fact.value)
                fmp_val = float(fmp_fact.value)
                diff = abs(sec_val - fmp_val) / max(abs(fmp_val), 1)
                if diff > 0.05:
                    pct = round(diff * 100, 1)
                    conflicts.append(
                        f"{sec_fact.metric}:{sec_fact.period} FMP={int(fmp_val)} SEC={int(sec_val)} diff={pct}%"
                    )

        # Una muestra representativa por lote, nunca una llamada por hecho.
        # La anomalía es solo una bandera; no toca las cifras ingestadas.
        jev_anomaly = None
        if conflicts:
            # nosemgrep: gerarai-broad-except-pass -- marca opcional de Jev (best-effort); la ingesta sigue
            try:
                from app.services.jev_gates import ANOMALY_CRITERIA, mark_only
                jev_anomaly = mark_only("data_anomaly", "\n".join(conflicts[:8]),
                    "Mark possible source discrepancies for human review; do not correct values.",
                    ANOMALY_CRITERIA)
            except Exception:  # noqa: BLE001
                pass
        document.metadata_ = {
            **(document.metadata_ or {}),
            "provider": "SEC",
            "cik": cik,
            "last_refreshed_at": datetime.now(UTC).isoformat(),
            "conflicts": conflicts,
            # Regla B: el motivo de cada hueco de total_debt (y la fuente que
            # lo cubrió, si la hubo) viaja en el documento, nunca se pierde.
            # La clave se escribe SIEMPRE: una nota vieja de una corrida
            # anterior no puede sobrevivir atribuida a esta.
            "sec_total_debt_zero_notes": {
                scope: notes
                for scope, notes in (
                    ("FY", zero_notes_annual),
                    ("Q", zero_notes_quarterly),
                    ("YTD", zero_notes_ytd),
                )
                if notes
            }
            or None,
            **({"jev_anomaly": jev_anomaly} if jev_anomaly else {}),
        }
        # Hook gratuito best-effort (EDGAR 10-K/10-Q + FRED): una llamada que
        # nunca rompe el flujo principal de ingesta.
        try:
            free_data = await _free_data_snapshot(ticker, cik)
        except Exception:
            free_data = {"status": "unavailable", "recent_filings": [], "macro": None}
        document.metadata_ = {**(document.metadata_ or {}), "free_data": free_data}
        # Chunks RAG desde los hechos persistidos (ver refresh_from_esef).
        fy_periods = sorted({period for _m, period in restated_fy_keys}, reverse=True)
        # Procedencia de transporte: si algo se sirvio del mirror HF (ban de
        # IP), queda declarado con la fecha de sync del mirror.
        mirror_serves.extend(drain_mirror_serves())
        mirror_info = None
        if mirror_serves:
            mirror_info = {
                "documents": len(mirror_serves),
                "synced_at": mirror_serves[-1].get("synced_at"),
            }
        # "mirror" se escribe SIEMPRE (null cuando esta corrida fue SEC
        # directo): una clave vieja de una corrida con fallback no puede
        # sobrevivir y atribuir al mirror una ingesta directa.
        # La huella SOLO se gana una ingesta completa y DIRECTA (as_of=None
        # y sin mirror HF): un corte as_of deja un recorte de la historia en
        # disco y el mirror puede ir parcial o desfasado; ambos INVALIDAN la
        # huella previa - el siguiente refresh completo y directo tiene que
        # reingerir, no saltar (y asi la procedencia "mirror" se reescribe
        # SIEMPRE, regla FIX: la metadata no puede sobrevivir de una corrida
        # con fallback).
        metadata = dict(document.metadata_ or {})
        if as_of is None and mirror_info is None:
            metadata["sec_payload_fingerprint"] = payload_fingerprint
            metadata["sec_anchor_fingerprint"] = anchor_fingerprint
        else:
            metadata.pop("sec_payload_fingerprint", None)
            metadata.pop("sec_anchor_fingerprint", None)
        document.metadata_ = {
            **metadata,
            "fy_periods": fy_periods,
            "mirror": mirror_info,
        }
        sync_company_fact_chunks(db, company)
        db.commit()

        return {
            "status": "ingested",
            "ticker": ticker,
            "provider": "SEC",
            "source_document_id": document.id,
            "facts_imported": facts_imported,
            "cik": cik,
            # Corte de informacion aplicado (FIX5-1). Con as_of=None el filtro
            # de fecha NO se aplico y el consumidor lo ve aqui.
            "as_of": as_of.isoformat() if as_of else None,
            "date_filter_applied": as_of is not None,
            "conflicts": conflicts,
            "free_data": free_data,
            "fy_periods": fy_periods,
            "annual_anchored_filings": len(annual_anchors),
            # Procedencia del listado de filings que ancla los FY: si vino del
            # fallback EFTS es PARCIAL (sin historico completo) y el consumidor
            # lo ve aqui. No cambia ningun valor financiero.
            "annual_anchor_source": getattr(annual_anchors, "source", "sec-submissions"),
            "annual_anchor_partial": bool(getattr(annual_anchors, "partial", False)),
            "annual_anchor_note": (
                "Anclas anuales desde EDGAR full-text search: cobertura parcial, "
                "sin historico completo de filings."
                if getattr(annual_anchors, "partial", False)
                else None
            ),
            # None cuando no hubo fallback: el consumidor ve la fuente real.
            "mirror": mirror_info,
        }

    async def refresh_from_esef(
        self, db: Session, company: Company, *, commit: bool = True
    ) -> dict[str, Any]:
        """Fundamentales anuales IFRS desde el snapshot ESEF local (build_esef_snapshots).

        Solo hechos consolidados (entry["dims"] == []: los desgloses por miembro
        NUNCA se leen como total consolidado). Duraciones anuales (300-380 dias)
        para magnitudes de flujo; instantes para balance. Alias fusionados por
        periodo: gana el primer alias que informa el periodo, nunca se suman.

        Guardia de identidad: Company es GLOBAL y los tickers no son unicos a
        nivel mundial; un ticker reciclado o compartido (caso real 2026-10-19:
        KRKNF = Kraken Robotics CA ligado por error a Kerry Group IE) escribiria
        los hechos de UN EMISOR bajo OTRA Company. Si el nombre de la Company y
        el entity_name del snapshot no comparten ningun token significativo, se
        rechaza la escritura (company_mismatch): N/D honesto, nunca hechos
        cruzados.

        Sin snapshot local (cualquier emisor fuera del IBEX revisado: BFIT.AS,
        nov 2026) se consulta filings.xbrl.org en vivo por LEI
        (``app.services.esef_live``): mismo snapshot, misma ruta de mapeo. La
        identidad la prueba el ISIN via GLEIF (o el nombre legal, acotado a la
        jurisdiccion, si no hay ISIN). La divisa de los hechos es la de
        presentacion del filing, no EUR fijo.

        ``commit=False`` deja la escritura en la transaccion del caller (la
        tesis corre en un SAVEPOINT): solo flush.
        """
        ticker = company.ticker.upper()
        snapshot = esef_connector.read_esef_snapshot(ticker)
        if snapshot is None:
            from app.services import esef_live

            if not esef_live.live_lookup_enabled():
                raise RuntimeError(
                    f"Sin snapshot ESEF local para {ticker} (consulta en vivo a filings.xbrl.org desactivada)"
                )
            snapshot, reason = await esef_live.fetch_live_snapshot(company)
            if snapshot is None:
                raise RuntimeError(f"Sin ESEF para {ticker}: {reason}")
        live_identity = snapshot.get("identity") if snapshot.get("origin") == "live" else None
        # Multi-package snapshots now preserve incompatible presentations in
        # an archive instead of silently blending them. Their current facts
        # may be narrower; reject BEFORE source creation/deletion/commit.
        if snapshot.get("requires_presentation_review"):
            raise RuntimeError(
                "esef_presentation_review_required: snapshot preserves separate "
                "filing presentations; automatic history replacement is blocked"
            )
        from app.services.esef_issuer_mapping import (
            reviewed_isins_for_ticker,
            reviewed_names_for_ticker,
        )

        # Carril ISIN (prueba fuerte): la Company captura ISIN del Flex de
        # IBKR; si ambos lados lo tienen, manda el ISIN sobre el nombre.
        reviewed_isins = reviewed_isins_for_ticker(ticker)
        company_isin = (company.isin or "").strip().upper()
        if isinstance(live_identity, dict) and live_identity.get("method") == "isin_gleif":
            # El LEI salio del ISIN de la Company (o de su listado revisado)
            # en GLEIF: la identidad ya esta probada por el registro ISIN->LEI.
            if company_isin and company_isin != str(live_identity.get("isin") or "").upper():
                raise RuntimeError(
                    "company_mismatch: el ISIN de la Company "
                    f"{company_isin} no es el usado para resolver el LEI "
                    f"{snapshot.get('lei')}: no se escriben hechos de una entidad bajo otra"
                )
        elif company_isin and reviewed_isins:
            if company_isin not in reviewed_isins:
                raise RuntimeError(
                    "company_mismatch: ISIN de la Company "
                    f"{company_isin} no esta entre los ISINs reviewed "
                    f"{sorted(reviewed_isins)} para {ticker} "
                    f"({snapshot.get('entity_name')!r}): no se escriben "
                    "hechos de una entidad bajo otra"
                )
        else:
            candidates = reviewed_names_for_ticker(ticker) | {
                n for n in [snapshot.get("entity_name")] if n
            }
            if not any(_name_identity_ok(company.name, n) for n in candidates):
                raise RuntimeError(
                    "company_mismatch: la Company "
                    f"{company.name!r} no acredita identidad con el emisor ESEF "
                    f"{snapshot.get('entity_name')!r} ({snapshot.get('lei')}): "
                    "no se escriben hechos de una entidad bajo otra"
                )

        # Huella de los hechos del snapshot + version de reglas: si nada
        # cambio desde la ultima ingesta, el recomputo seria identico y se
        # omite ENTERO: sin borrado/reescritura de hechos, sin derivadas ni
        # resync de chunks. ESEF no tiene cortes as_of ni mirror: toda
        # ingesta completada gana la huella.
        document = self._source_document_esef(db, company, ticker, snapshot)
        snapshot_fingerprint = (
            f"{ESEF_INGESTION_RULES_VERSION}:{_esef_snapshot_fingerprint(snapshot)}"
        )
        if snapshot.get("extension_map"):
            snapshot_fingerprint += ":" + _esef_snapshot_fingerprint({"facts": snapshot["extension_map"]})[:16]
        if (document.metadata_ or {}).get("esef_snapshot_fingerprint") == (
            snapshot_fingerprint
        ):
            return {
                "status": "unchanged",
                "ticker": ticker,
                "provider": "ESEF",
                "source_document_id": document.id,
                "facts_imported": 0,
                "lei": snapshot.get("lei"),
                "period_end": snapshot.get("period_end"),
                "latest_periods": self.latest_periods(db, company),
                "valuation_input_ready": self.valuation_input_ready(db, company),
                "unchanged": True,
            }

        from app.services.esef_fact_quarantine import reviewed_eps_conflict

        # Reviewed issuer conflicts stay in the source snapshot, but are not
        # eligible inputs for new facts or derivatives. No guessed rescaling.
        facts_data = {
            concept: {
                unit: [entry for entry in entries if not reviewed_eps_conflict(
                    str(snapshot.get("lei") or ""),
                    str(entry.get("end") or entry.get("instant") or ""),
                    concept, entry.get("val"),
                )]
                for unit, entries in units.items()
            }
            for concept, units in snapshot.get("facts", {}).items()
        }
        self._replace_esef_data(db, company, document)
        facts_imported = 0

        from app.services.esef_live import reporting_currency

        ccy = reporting_currency(facts_data)
        esef_coverage: dict[str, Any] = {}
        extension_concepts = esef_extension_concepts(snapshot, facts_data)
        for metric, concepts, map_unit in ESEF_METRIC_MAP:
            unit = map_unit.replace("iso4217:EUR", f"iso4217:{ccy}")
            if metric in extension_concepts:
                # Concepto propio anclado (xbrl_extension_map): al final, el estándar gana.
                concepts = [*concepts, extension_concepts[metric]]
            by_period, coverage = _merge_esef_periods(facts_data, concepts, unit, metric)
            if coverage["ambiguous"] or coverage["partial"]:
                esef_coverage[metric] = coverage
            for period_date in sorted(by_period, reverse=True)[:10]:
                val = _decimal(by_period[period_date].get("val"))
                if val is None:
                    continue
                if metric == "capital_expenditure":
                    val = -val
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric=metric,
                    value=val,
                    unit=f"{ccy}/share" if unit.endswith("/xbrli:shares") else ccy,
                    period=f"{period_date}:FY",
                    fiscal_year=_annual_fiscal_year(period_date, None),
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="ESEF",
                    is_reported=True,
                    confidence=Decimal("0.95"),
                )
                facts_imported += 1

        # la sesion de ingestion usa autoflush=False y la tanda bulk no la
        # ve db.flush: se vuelca ANTES de que drop_shadowed_facts lea hechos
        _flush_fact_buffer(db)
        drop_shadowed_facts(db, company.id, document.id, tenant_condition(db))
        facts_imported += self._derive_esef_metrics(db, company, document)
        facts_imported += self._import_esef_shares(db, company, document, facts_data, currency=ccy)

        document.metadata_ = {
            **(document.metadata_ or {}),
            "provider": "ESEF",
            "lei": snapshot.get("lei"),
            "entity_name": snapshot.get("entity_name"),
            "period_end": snapshot.get("period_end"),
            "fxo_id": snapshot.get("fxo_id"),
            "snapshot_fetched_at": snapshot.get("fetched_at"),
            "esef_coverage": esef_coverage,
            **({"extension_map": snapshot["extension_map"]} if snapshot.get("extension_map") else {}),
            "reporting_currency": ccy,
            "origin": snapshot.get("origin") or "local_snapshot",
            "esef_snapshot_fingerprint": snapshot_fingerprint,
            **({"source": snapshot["source"]} if snapshot.get("source") else {}),
            # Por ejercicio: URL del documento oficial, fecha de deposito y
            # sha256 (indice xbrl.org o NSM de la FCA): hechos citables.
            **({"filing_sources": snapshot["filing_sources"]} if snapshot.get("filing_sources") else {}),
            **({"identity": live_identity} if live_identity else {}),
            "last_refreshed_at": datetime.now(UTC).isoformat(),
        }
        # Chunks RAG desde los hechos persistidos (documento parseado no existe:
        # el snapshot es XBRL, no texto). Sin esto rebuild_tenant no indexa nada.
        sync_company_fact_chunks(db, company)
        if commit:
            db.commit()
        else:
            db.flush()

        return {
            "status": "ingested",
            "ticker": ticker,
            "provider": "ESEF",
            "source_document_id": document.id,
            "facts_imported": facts_imported,
            "lei": snapshot.get("lei"),
            "period_end": snapshot.get("period_end"),
            "latest_periods": self.latest_periods(db, company),
            "valuation_input_ready": self.valuation_input_ready(db, company),
        }

    def latest_periods(self, db: Session, company: Company) -> dict[str, str | None]:
        periods: dict[str, str | None] = {}
        for metric in ["revenue", "free_cash_flow", "net_debt", "shares_diluted"]:
            fact = self.latest_fact(db, company, metric)
            periods[metric] = fact.period if fact else None
        return periods

    def valuation_input_ready(self, db: Session, company: Company) -> bool:
        return all(
            self.latest_fact(db, company, metric)
            for metric in ["revenue", "free_cash_flow", "shares_diluted"]
        )

    def latest_fact(self, db: Session, company: Company, metric: str) -> FinancialFact | None:
        """Latest fact for a metric, preferring the authoritative source.

        Ordering by ``created_at`` alone meant whichever provider was ingested
        last owned the metric: after a ``refresh_from_fmp`` on top of SEC, the
        DCF anchor could be the vendor's revenue while the primary filing sat
        ignored, with nothing in the trace saying so. The priority makes the
        choice deterministic and the provenance auditable.
        """
        rows = list(
            db.scalars(
                select(FinancialFact)
                .where(FinancialFact.company_id == company.id, FinancialFact.metric == metric)
                .order_by(
                    FinancialFact.fiscal_year.desc().nullslast(),
                    FinancialFact.created_at.desc(),
                    FinancialFact.id.desc(),
                )
            ).all()
        )
        if not rows:
            return None
        latest_year = rows[0].fiscal_year
        candidates = [row for row in rows if row.fiscal_year == latest_year]
        return min(
            candidates,
            key=lambda row: (SOURCE_PRIORITY.get(row.source_type or "", 50), row.id),
        )

    def _source_document(self, db: Session, company: Company) -> Document:
        return get_or_create_source_document(
            db,
            company,
            title=f"FMP normalized financials - {company.ticker}",
            source_type="FMP",
            source_url=f"https://financialmodelingprep.com/financial-summary/{company.ticker}",
            metadata={"provider": "FMP", "normalized": True},
        )

    def _replace_fmp_data(self, db: Session, company: Company, document: Document) -> None:
        tenant_id = db.info.get("tenant_id")
        fact_tenant = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        statement_tenant = (
            FinancialStatement.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialStatement.tenant_id.is_(None)
        )
        delete_financial_facts(
            db,
            FinancialFact.company_id == company.id,
            FinancialFact.source_type == "FMP",
            fact_tenant,
        )
        db.execute(
            delete(FinancialStatement).where(
                FinancialStatement.company_id == company.id,
                FinancialStatement.source_id == document.id,
                statement_tenant,
            )
        )
        db.flush()

    def _derive_sec_metrics(
        self,
        db: Session,
        company: Company,
        document: Document,
        debt_signal_latest_end: date | None = None,
    ) -> int:
        """Metricas derivadas del XBRL bruto (la SEC publica componentes, no
        derivadas; FMP si las trae): FCF = OCF + capex (capex ya negativo),
        margen FCF, crecimiento de revenue y deuda neta, por ano fiscal.
        Sin ellas el snapshot de valoracion queda insufficient_data.

        Deuda neta sin concepto de deuda: si el ejercicio no tiene NINGUN
        hecho total_debt pero el balance completo consta (caja, activos y
        pasivos del mismo ano) Y el emisor no muestra ningun tag de deuda
        financiera con valor en los ultimos 5 ejercicios
        (DEBT_SIGNAL_CONCEPTS, evidencia positiva), la deuda neta se deriva
        como -caja con la etiqueta "calculada; sin deuda financiera
        reportada (ausencia de concepto, no un cero reportado)" en
        document.metadata_ y en el claim de la tesis. Con señal de deuda
        reciente o sin balance completo no se infiere nada: N/D. El LLM
        nunca aporta la cifra: toda derivada nace de hechos reportados con
        fuente."""
        by_metric: dict[str, dict[int, FinancialFact]] = {}
        for fact in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.source_type == "SEC",
                FinancialFact.is_reported.is_(True),
            )
        ):
            if fact.fiscal_year is not None:
                by_metric.setdefault(fact.metric, {})[fact.fiscal_year] = fact

        def year_fact(metric: str, year: int) -> FinancialFact | None:
            return by_metric.get(metric, {}).get(year)

        derived = 0
        no_financial_debt_periods: dict[str, str] = {}
        # Evidencia positiva para "sin deuda financiera": ningun tag de deuda
        # (DEBT_SIGNAL_CONCEPTS) con valor en los ultimos 5 ejercicios, contado
        # desde el ejercicio anual mas reciente de esta ingesta (nivel emisor).
        # Con señal reciente la ausencia de total_debt puede ser un hueco de
        # mapeo (ShortTermBorrowings, convertibles, leases...) y la deuda neta
        # queda N/D, nunca -caja (regla del auditor, 19/10/2026).
        latest_annual_end: date | None = None
        for metric_facts in by_metric.values():
            for fact in metric_facts.values():
                try:
                    end = date.fromisoformat(str(fact.period).split(":")[0])
                except ValueError:
                    continue
                if latest_annual_end is None or end > latest_annual_end:
                    latest_annual_end = end
        debt_signal_recent = (
            debt_signal_latest_end is not None
            and latest_annual_end is not None
            and (latest_annual_end - debt_signal_latest_end).days
            <= DEBT_SIGNAL_MAX_AGE_DAYS
        )
        # roe y book_value_growth solo se derivan para motores que los usan
        # como INPUT PROPIO (insurer/bank, P/B-ROE). Derivarlas para toda
        # empresa las haria visibles como alias de dividend_growth en el motor
        # DDM/FCFE (ddm_fcfe.py no filtra is_reported) y cambiaria valoraciones
        # ya publicadas de pagadores de dividendos con un dato que no pedian.
        from app.valuation.engines.registry import resolve_engine_key

        derives_equity_ratios = resolve_engine_key(company) in ("insurer", "bank")
        years = sorted({y for metric_facts in by_metric.values() for y in metric_facts})
        for year in years:
            ocf = year_fact("operating_cash_flow", year)
            capex = year_fact("capital_expenditure", year)
            revenue = year_fact("revenue", year)
            debt = year_fact("total_debt", year)
            cash = year_fact("cash_and_equivalents", year)
            assets = year_fact("total_assets", year)
            liabilities = year_fact("total_liabilities", year)
            equity = year_fact("total_equity", year) if derives_equity_ratios else None
            prev_equity = year_fact("total_equity", year - 1) if derives_equity_ratios else None
            net_income = year_fact("net_income", year) if derives_equity_ratios else None

            # ROE = beneficio neto / patrimonio medio del ejercicio y
            # crecimiento del valor contable (YoY): inputs del motor de
            # aseguradoras/bancos (P/B-ROE). Derivadas de hechos reportados,
            # is_reported=False; sin las dos puntas del periodo no hay dato.
            if net_income is not None and equity is not None and prev_equity is not None:
                avg_equity = (equity.value + prev_equity.value) / 2
                if avg_equity > 0:
                    _queue_fact(
                        db,
                        company_id=company.id,
                        metric="roe",
                        value=net_income.value / avg_equity,
                        unit="decimal",
                        period=equity.period,
                        fiscal_year=year,
                        fiscal_quarter="FY",
                        source_id=document.id,
                        source_type="SEC",
                        is_reported=False,
                        confidence=Decimal("0.85"),
                    )
                    derived += 1
            if equity is not None and prev_equity is not None and prev_equity.value > 0:
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="book_value_growth",
                    value=(equity.value / prev_equity.value) - 1,
                    unit="decimal",
                    period=equity.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1

            fcf_value: Any = None
            if ocf is not None and capex is not None:
                fcf_value = ocf.value + capex.value
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="free_cash_flow",
                    value=fcf_value,
                    # Misma divisa que sus componentes (CNY en un 20-F de BABA).
                    unit=ocf.unit,
                    period=ocf.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                    # Derivada: conocible cuando lo fueron AMBAS entradas.
                    filed=_latest_known_filed(ocf, capex),
                )
                derived += 1
            if (
                fcf_value is not None
                and revenue is not None
                and revenue.value > 0
            ):
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="fcf_margin",
                    value=fcf_value / revenue.value,
                    unit="decimal",
                    period=revenue.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1
            previous_revenue = year_fact("revenue", year - 1)
            if (
                revenue is not None
                and previous_revenue is not None
                and previous_revenue.value > 0
            ):
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="revenue_growth",
                    value=(revenue.value / previous_revenue.value) - 1,
                    unit="decimal",
                    period=revenue.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1
            if debt is not None and cash is not None:
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="net_debt",
                    value=debt.value - cash.value,
                    unit=debt.unit,
                    period=debt.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1
            elif (
                debt is None
                and cash is not None
                and assets is not None
                and liabilities is not None
                and not debt_signal_recent
            ):
                # Emisor que ya no reporta NINGUN concepto de deuda financiera
                # en su 10-K (EXEL, 19/10/2026: pago su deuda; el ultimo tag
                # LongTermDebt* es FY2017). Con el balance completo presente
                # (activos y pasivos del mismo ejercicio), la ausencia del
                # concepto significa "sin deuda financiera" y la deuda neta
                # se deriva como -caja. NO es un cero reportado: la fila
                # lleva is_reported=False, confidence rebajada y la etiqueta
                # queda en document.metadata_["net_debt_no_financial_debt_periods"].
                # Sin balance completo no hay inferencia: N/D (no se crea fila).
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="net_debt",
                    value=-cash.value,
                    unit=cash.unit,
                    period=cash.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="SEC",
                    is_reported=False,
                    confidence=Decimal("0.80"),
                )
                derived += 1
                no_financial_debt_periods[cash.period] = (
                    "calculada; sin deuda financiera reportada en el 10-K del "
                    f"periodo {cash.period} (ausencia de concepto, no un cero reportado)"
                )
        if no_financial_debt_periods:
            existing = dict(
                (document.metadata_ or {}).get("net_debt_no_financial_debt_periods") or {}
            )
            existing.update(no_financial_debt_periods)
            document.metadata_ = {
                **(document.metadata_ or {}),
                "net_debt_no_financial_debt_periods": existing,
            }
        _flush_fact_buffer(db)
        db.flush()
        return derived

    def _import_esef_shares(
        self,
        db: Session,
        company: Company,
        document: Document,
        facts_data: dict[str, Any],
        *,
        currency: str = "EUR",
    ) -> int:
        """Acciones medias derivadas del propio filing ESEF (app.services.esef_shares).

        Sin esta derivacion NINGUN emisor ESEF tiene acciones medias (0/105
        etiquetan WeightedAverageNumberOf*Shares en base scope, medido
        2026-10-29) y el DCF queda bloqueado en el input requerido
        ``shares_diluted``. Dos vias separadas (revision del piloto):
        ``shares_diluted`` SOLO desde BPA diluido (con senal
        ``numerator_adjustment_risk`` cuando el basico difiere mas alla del
        redondeo: posibles convertibles/preferentes en el numerador), y el
        fallback con BPA basico bajo la metrica informativa
        ``shares_basic_derived``, que el DCF NO acepta porque la
        equivalencia con acciones diluidas no se puede acreditar sin un BPA
        diluido igual. Formula, cotas y descartes quedan en metadata del
        documento fuente; toda cifra es is_reported=False (derivada y
        aproximada, nunca oficial).
        """
        from app.services import esef_shares

        profit_periods, _ = _merge_esef_periods(
            facts_data, [esef_shares.ATTRIBUTABLE_PROFIT_CONCEPT],
            esef_shares.PROFIT_UNIT.replace("EUR", currency), "net_income_attributable",
        )
        diluted_periods, _ = _merge_esef_periods(
            facts_data, [esef_shares.DILUTED_EPS_CONCEPT],
            esef_shares.EPS_UNIT.replace("EUR", currency), "eps_diluted",
        )
        basic_periods, _ = _merge_esef_periods(
            facts_data, [esef_shares.BASIC_EPS_CONCEPT],
            esef_shares.EPS_UNIT.replace("EUR", currency), "eps_basic",
        )
        diluted, basic, skipped = esef_shares.derive_shares(
            profit_periods, diluted_periods, basic_periods
        )
        imported = 0
        # Lo que el emisor etiqueta manda: IAS 33 «AdjustedWeightedAverageShares» (media ponderada
        # diluida) se publica tal cual y la derivación beneficio / BPA solo cubre los ejercicios sin ella.
        tagged = esef_tagged_diluted_shares(facts_data)
        for period, shares in sorted(tagged.items()):
            _queue_fact(
                db,
                company_id=company.id,
                metric=esef_shares.DILUTED_METRIC,
                value=shares,
                unit="shares",
                period=f"{period}:FY",
                fiscal_year=_annual_fiscal_year(period, None),
                fiscal_quarter="FY",
                source_id=document.id,
                source_type="ESEF",
                is_reported=True,
                confidence=Decimal("0.95"),
            )
            imported += 1
        diluted = [d for d in diluted if d.period not in tagged]
        for item in diluted:
            _queue_fact(
                db,
                company_id=company.id,
                metric=esef_shares.DILUTED_METRIC,
                value=item.shares,
                unit="shares",
                period=f"{item.period}:FY",
                fiscal_year=_annual_fiscal_year(item.period, None),
                fiscal_quarter="FY",
                source_id=document.id,
                source_type="ESEF",
                is_reported=False,
                confidence=Decimal("0.6") if item.numerator_adjustment_risk else Decimal("0.7"),
            )
            imported += 1
        for item in basic:
            _queue_fact(
                db,
                company_id=company.id,
                metric=esef_shares.BASIC_METRIC,
                value=item.shares,
                unit="shares",
                period=f"{item.period}:FY",
                fiscal_year=_annual_fiscal_year(item.period, None),
                fiscal_quarter="FY",
                source_id=document.id,
                source_type="ESEF",
                is_reported=False,
                confidence=Decimal("0.6"),
            )
            imported += 1
        document.metadata_ = {
            **(document.metadata_ or {}),
            "esef_shares": {
                "formula": esef_shares.DERIVATION_FORMULA,
                "diluted_metric": esef_shares.DILUTED_METRIC,
                "basic_metric": esef_shares.BASIC_METRIC,
                "dcf_accepts": esef_shares.DILUTED_METRIC,
                "approximate": True,
                "derived": [
                    {
                        "period": d.period,
                        "lane": d.lane,
                        "shares": str(d.shares),
                        "profit": str(d.profit),
                        "eps": str(d.eps),
                        "eps_decimals": d.eps_decimals,
                        "rel_error_bound": f"{d.rel_error_bound:.4%}",
                        "numerator_adjustment_risk": d.numerator_adjustment_risk,
                    }
                    for d in diluted + basic
                ],
                "skipped": [
                    {"period": s.period, "lane": s.lane, "reason": s.reason}
                    for s in skipped
                ],
            },
        }
        _flush_fact_buffer(db)
        db.flush()
        return imported

    def _derive_esef_metrics(self, db: Session, company: Company, document: Document) -> int:
        """Metricas derivadas de los hechos ESEF, mismo contrato que
        _derive_sec_metrics: FCF = OCF + capex (capex ya negativo), margenes
        (bruto, operativo, neto, FCF), crecimiento de revenue, tipo impositivo
        efectivo y EBITDA = EBIT + D&A.

        Deuda (v10): total_debt se compone SOLO con componentes completos del
        mismo cierre y divisa, en este orden de base:
        1. borrowings (corriente + no corriente, o el total Borrowings)
           + arrendamientos IFRS 16 (LeaseLiabilities o corriente + no
           corriente): deuda con coste, coherente con un EBITDA que ya
           excluye el alquiler. Si el emisor etiqueta arrendamientos en
           otros ejercicios pero no en este, el ejercicio queda incompleto
           (no se supone 0 ni se publica la base sola como total); si nunca
           los etiqueta, la base se publica y la cobertura lo declara.
        2. financial_liabilities corriente + no corriente, SIN sumar
           arrendamientos: esa línea puede ya llevarlos dentro según la
           presentación del emisor y sumarlos duplicaría.
        Sin base completa no hay total_debt (nunca un parcial como total).
        net_debt = total_debt - caja del mismo cierre (paridad SEC/FMP;
        sin ella ND/EBITDA no aplicaba a Europa pese a haber EBITDA).
        La composición y lo que falta por ejercicio quedan en
        document.metadata_["esef_debt_coverage"].
        is_reported=False: derivadas, nunca presentadas como reportadas."""
        by_metric: dict[str, dict[int, FinancialFact]] = {}
        for fact in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.source_type == "ESEF",
                FinancialFact.is_reported.is_(True),
            )
        ):
            if fact.fiscal_year is not None:
                by_metric.setdefault(fact.metric, {})[fact.fiscal_year] = fact

        def year_fact(metric: str, year: int) -> FinancialFact | None:
            return by_metric.get(metric, {}).get(year)

        def add_ratio(metric: str, numerator: FinancialFact, denominator: FinancialFact) -> int:
            if denominator.value is None or denominator.value <= 0:
                return 0
            _queue_fact(
                db,
                company_id=company.id,
                metric=metric,
                value=numerator.value / denominator.value,
                unit="decimal",
                period=numerator.period,
                fiscal_year=numerator.fiscal_year,
                fiscal_quarter="FY",
                source_id=document.id,
                source_type="ESEF",
                is_reported=False,
                confidence=Decimal("0.85"),
            )
            return 1

        def coherent(facts: list[FinancialFact | None]) -> bool:
            """Mismo cierre y misma divisa: sin eso la suma no es un dato."""
            present = [f for f in facts if f is not None]
            return (
                len(present) == len(facts)
                and len({f.period for f in present}) == 1
                and len({f.unit for f in present}) == 1
            )

        def queue_derived(
            metric: str, value: Decimal, anchor: FinancialFact, year: int
        ) -> None:
            _queue_fact(
                db,
                company_id=company.id,
                metric=metric,
                value=value,
                unit=anchor.unit or "EUR",
                period=anchor.period,
                fiscal_year=year,
                fiscal_quarter="FY",
                source_id=document.id,
                source_type="ESEF",
                is_reported=False,
                confidence=Decimal("0.85"),
            )

        derived = 0
        debt_coverage: dict[str, Any] = {}
        # ¿Etiqueta el emisor arrendamientos en ALGÚN ejercicio? Si sí, su
        # ausencia en un ejercicio concreto es un hueco, no un cero.
        leases_ever_reported = any(
            by_metric.get(metric)
            for metric in (
                "lease_liabilities",
                "lease_liabilities_current",
                "lease_liabilities_noncurrent",
            )
        )
        years = sorted({y for metric_facts in by_metric.values() for y in metric_facts})
        for year in years:
            ocf = year_fact("operating_cash_flow", year)
            capex = year_fact("capital_expenditure", year)
            revenue = year_fact("revenue", year)
            net_income = year_fact("net_income", year)
            gross_profit = year_fact("gross_profit", year)
            operating_income = year_fact("operating_income", year)
            income_before_tax = year_fact("income_before_tax", year)
            income_tax_expense = year_fact("income_tax_expense", year)
            depreciation = year_fact("depreciation_amortization", year)
            fl_current = year_fact("financial_liabilities_current", year)
            fl_noncurrent = year_fact("financial_liabilities_noncurrent", year)
            cash = year_fact("cash_and_equivalents", year)

            # Arrendamientos del ejercicio: total etiquetado o suma de sus
            # dos partes; una sola parte es cobertura parcial, nunca el total.
            lease_total = year_fact("lease_liabilities", year)
            lease_current = year_fact("lease_liabilities_current", year)
            lease_noncurrent = year_fact("lease_liabilities_noncurrent", year)
            lease_value: Decimal | None = None
            lease_components: list[str] = []
            if lease_total is not None:
                lease_value = lease_total.value
                lease_components = ["lease_liabilities"]
            elif coherent([lease_current, lease_noncurrent]):
                assert lease_current is not None and lease_noncurrent is not None
                lease_value = lease_current.value + lease_noncurrent.value
                lease_components = [
                    "lease_liabilities_current",
                    "lease_liabilities_noncurrent",
                ]
                queue_derived("lease_liabilities", lease_value, lease_current, year)
                derived += 1
            lease_partial = lease_value is None and (
                lease_current is not None or lease_noncurrent is not None
            )

            # Base borrowings: desglose corriente/no corriente o total.
            bor_current = year_fact("borrowings_current", year)
            bor_noncurrent = year_fact("borrowings_noncurrent", year)
            bor_total = year_fact("borrowings_total", year)
            borrowings_value: Decimal | None = None
            borrowings_components: list[str] = []
            borrowings_anchor: FinancialFact | None = None
            if coherent([bor_current, bor_noncurrent]):
                assert bor_current is not None and bor_noncurrent is not None
                borrowings_value = bor_current.value + bor_noncurrent.value
                borrowings_components = ["borrowings_current", "borrowings_noncurrent"]
                borrowings_anchor = bor_current
            elif bor_total is not None:
                borrowings_value = bor_total.value
                borrowings_components = ["borrowings_total"]
                borrowings_anchor = bor_total

            fl_value: Decimal | None = None
            if coherent([fl_current, fl_noncurrent]):
                assert fl_current is not None and fl_noncurrent is not None
                fl_value = fl_current.value + fl_noncurrent.value

            total_debt_value: Decimal | None = None
            total_debt_anchor: FinancialFact | None = None
            coverage: dict[str, Any] = {"components": [], "missing": []}
            if (
                borrowings_value is not None
                and borrowings_anchor is not None
                and lease_value is not None
                and coherent(
                    [borrowings_anchor, lease_total or lease_current]
                )
            ):
                total_debt_value = borrowings_value + lease_value
                total_debt_anchor = borrowings_anchor
                coverage = {
                    "basis": "borrowings+lease_liabilities",
                    "components": borrowings_components + lease_components,
                    "missing": [],
                    "leases_included": True,
                }
            elif fl_value is not None and fl_current is not None:
                total_debt_value = fl_value
                total_debt_anchor = fl_current
                coverage = {
                    "basis": "financial_liabilities",
                    "components": [
                        "financial_liabilities_current",
                        "financial_liabilities_noncurrent",
                    ],
                    "missing": [],
                    # No se suman: la línea de pasivos financieros puede ya
                    # llevarlos dentro; quedan como hecho separado.
                    "leases_included": "unknown_may_be_inside_financial_liabilities",
                    "lease_liabilities": (
                        str(lease_value) if lease_value is not None else None
                    ),
                }
            elif (
                borrowings_value is not None
                and borrowings_anchor is not None
                and not leases_ever_reported
            ):
                total_debt_value = borrowings_value
                total_debt_anchor = borrowings_anchor
                coverage = {
                    "basis": "borrowings",
                    "components": borrowings_components,
                    "missing": [],
                    "leases_included": False,
                    "leases": "not_reported_by_issuer",
                }
            else:
                missing: list[str] = []
                if borrowings_value is None and fl_value is None:
                    if bor_current is None and fl_current is None:
                        missing.append("borrowings_current/financial_liabilities_current")
                    if bor_noncurrent is None and fl_noncurrent is None:
                        missing.append(
                            "borrowings_noncurrent/financial_liabilities_noncurrent"
                        )
                    if not missing:
                        missing.append("coherent_current_and_noncurrent_components")
                if borrowings_value is not None and lease_value is not None:
                    missing.append("borrowings_and_lease_same_close_and_currency")
                if borrowings_value is not None and lease_value is None:
                    missing.append(
                        "lease_liabilities_partial_component"
                        if lease_partial
                        else "lease_liabilities"
                    )
                coverage = {
                    "basis": None,
                    "components": borrowings_components,
                    "missing": missing,
                    "leases_included": False,
                }

            if total_debt_value is not None and total_debt_anchor is not None:
                queue_derived("total_debt", total_debt_value, total_debt_anchor, year)
                derived += 1
                coverage["total_debt"] = str(total_debt_value)
                if cash is not None and coherent([total_debt_anchor, cash]):
                    queue_derived(
                        "net_debt",
                        total_debt_value - cash.value,
                        total_debt_anchor,
                        year,
                    )
                    derived += 1
                    coverage["net_debt"] = str(total_debt_value - cash.value)
                    coverage["net_debt_basis"] = "total_debt-cash_and_equivalents"
                else:
                    coverage["net_debt"] = None
                    coverage["missing"] = [
                        *coverage["missing"],
                        "cash_and_equivalents_same_close",
                    ]
            debt_coverage[str(year)] = coverage

            fcf: FinancialFact | None = None
            if ocf is not None and capex is not None:
                fcf = FinancialFact(
                    company_id=company.id,
                    metric="free_cash_flow",
                    value=ocf.value + capex.value,
                    unit=ocf.unit or "EUR",
                    period=ocf.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="ESEF",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                _queue_fact(db, fcf)
                derived += 1
            if fcf is not None and revenue is not None and revenue.value > 0:
                derived += add_ratio("fcf_margin", fcf, revenue)
            previous_revenue = year_fact("revenue", year - 1)
            if (
                revenue is not None
                and previous_revenue is not None
                and previous_revenue.value > 0
            ):
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="revenue_growth",
                    value=(revenue.value / previous_revenue.value) - 1,
                    unit="decimal",
                    period=revenue.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="ESEF",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1
            if revenue is not None and revenue.value > 0:
                if gross_profit is not None:
                    derived += add_ratio("gross_margin", gross_profit, revenue)
                if operating_income is not None:
                    derived += add_ratio("operating_margin", operating_income, revenue)
                if net_income is not None:
                    derived += add_ratio("net_margin", net_income, revenue)
            if (
                income_tax_expense is not None
                and income_before_tax is not None
                and income_before_tax.value > 0
            ):
                derived += add_ratio("effective_tax_rate", income_tax_expense, income_before_tax)
            if operating_income is not None and depreciation is not None:
                _queue_fact(
                    db,
                    company_id=company.id,
                    metric="ebitda",
                    value=operating_income.value + depreciation.value,
                    unit=operating_income.unit or "EUR",
                    period=operating_income.period,
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_id=document.id,
                    source_type="ESEF",
                    is_reported=False,
                    confidence=Decimal("0.85"),
                )
                derived += 1
        if debt_coverage:
            document.metadata_ = {
                **(document.metadata_ or {}),
                "esef_debt_coverage": debt_coverage,
            }
        _flush_fact_buffer(db)
        db.flush()
        return derived

    def _retire_foreign_sec_data(
        self, db: Session, company: Company, ticker: str, foreign_cik: str
    ) -> None:
        """Retira lo que la ingesta SEC atribuyó a la ficha desde OTRO emisor.

        Solo los hechos de los documentos SEC de esta ficha en el tenant
        actual (los de otras fuentes, documentos o tenants no se tocan; las
        correcciones humanas aprobadas sobreviven, ver delete_financial_facts)
        y el CIK de la ficha si es del homónimo. Se confirma aquí porque
        el llamador recibe una excepción y puede deshacer la sesión.

        Cubre ambos documentos SEC por ticker: «SEC XBRL facts - T» (camino
        refresh/sec) y «SEC XBRL companyfacts - T» (camino tesis, aditivo):
        los dos nacen de resolver el ticker pelado contra EDGAR y pueden
        arrastrar hechos del homónimo (AI/C3.ai, PRM/Perimeter en prod,
        3-dic-2026). El documento queda como contenedor vacío; lo que
        contamina son los hechos.
        """
        # Comparación en mayúsculas: la ficha puede guardar el ticker en
        # minúscula (el modelo no lo normaliza; solo las altas por API lo
        # hacen) y el documento del camino tesis se tituló con ese ticker tal
        # cual (reserva del auditor 3 sobre #6472).
        ticker_upper = (ticker or "").strip().upper()
        documents = db.scalars(
            select(Document).where(
                Document.company_id == company.id,
                Document.source_type == "SEC",
                func.upper(Document.title).in_(
                    (
                        f"SEC XBRL FACTS - {ticker_upper}",
                        f"SEC XBRL COMPANYFACTS - {ticker_upper}",
                    )
                ),
            )
        ).all()
        for document in documents:
            delete_financial_facts(
                db,
                FinancialFact.company_id == company.id,
                FinancialFact.source_id == document.id,
                tenant_condition(db),
            )
        card_cik = str(getattr(company, "cik", "") or "").strip()
        if card_cik and card_cik.zfill(10) == str(foreign_cik).zfill(10):
            company.cik = None
            db.add(company)
        db.commit()

    def _source_document_sec(self, db: Session, company: Company, ticker: str) -> Document:
        return get_or_create_source_document(
            db,
            company,
            title=f"SEC XBRL facts - {ticker}",
            source_type="SEC",
            source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&ticker={ticker}&type=10-K",
            metadata={"provider": "SEC", "normalized": True},
        )

    def _source_document_esef(
        self, db: Session, company: Company, ticker: str, snapshot: dict[str, Any]
    ) -> Document:
        # A normalized snapshot has no verified filing URL. Keep its LEI,
        # filing id and hash in metadata, never fabricate a clickable URL
        # (el helper anula una URL guardada no enlazable al reutilizar).
        return get_or_create_source_document(
            db,
            company,
            title=f"ESEF XBRL facts - {ticker}",
            source_type="ESEF",
            source_url=None,
            metadata={"provider": "ESEF", "normalized": True},
            scrub_unlinkable_url=True,
        )

    def _replace_esef_data(self, db: Session, company: Company, document: Document) -> None:
        """Delete only the facts THIS document wrote (see ``_replace_sec_data``)."""
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        delete_financial_facts(
            db,
            FinancialFact.company_id == company.id,
            FinancialFact.source_id == document.id,
            tenant_filter,
        )

    def _snapshot_sec_quarters(
        self, db: Session, company: Company, document: Document
    ) -> list[dict[str, Any]]:
        """Foto de los trimestres SEC ya verificados que escribio ESTE documento.

        Solo filas ancladas a un filing (``accession_number``): las derivadas
        (FCF, margenes...) no la llevan y se recalculan en cada import.
        """
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        rows = db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.source_id == document.id,
                tenant_filter,
                FinancialFact.fiscal_quarter.in_(("Q1", "Q2", "Q3", "Q4")),
                FinancialFact.accession_number.is_not(None),
            )
        ).all()
        return [
            {
                "metric": r.metric,
                "value": r.value,
                "unit": r.unit,
                "period": r.period,
                "fiscal_year": r.fiscal_year,
                "fiscal_quarter": r.fiscal_quarter,
                "is_reported": r.is_reported,
                "is_adjusted": r.is_adjusted,
                "confidence": r.confidence,
                "accession_number": r.accession_number,
                "filed": r.filed,
            }
            for r in rows
        ]

    def _restore_sec_quarters(
        self,
        db: Session,
        company: Company,
        document: Document,
        prior: list[dict[str, Any]],
        new_ends_by_metric: dict[str, set[str]],
        new_unit_by_metric: dict[str, str],
    ) -> int:
        """Re-inserta trimestres verificados que quedaron FUERA de la ventana.

        Solo se restauran filas mas antiguas que el trimestre mas antiguo que
        el import actual re-escribio para esa metrica: lo que cae DENTRO de la
        ventana y el import no devolvio (p.ej. SEC lo retiro o lo corrigio)
        no resucita, y una fila nunca pisa a la nueva. Si la unidad cambio
        (otra moneda de reporte) no se mezcla con la serie nueva. Se conservan
        valor, accession y fecha de filing originales.
        """
        restored = 0
        for row in prior:
            new_ends = new_ends_by_metric.get(row["metric"])
            if not new_ends:
                continue
            if new_unit_by_metric.get(row["metric"]) != row["unit"]:
                continue
            end = str(row["period"]).split(":", 1)[0]
            if end >= min(new_ends):
                continue
            db.add(
                FinancialFact(
                    company_id=company.id,
                    source_id=document.id,
                    source_type="SEC",
                    **row,
                )
            )
            restored += 1
        if restored:
            db.flush()
        return restored

    def _replace_sec_data(
        self,
        db: Session,
        company: Company,
        document: Document,
        *,
        restated_fy_keys: list[tuple[str, str]] | None = None,
    ) -> None:
        """Delete only the facts THIS document re-authors.

        The filter used to be ``source_type == "SEC"``, which is not an
        ownership boundary: ``kpi_extraction_service.approve()`` writes
        human-approved canonical facts carrying the ingested document's
        ``source_type``, and ``thesis_evidence_service`` writes evidence facts
        with its own document. A fundamentals refresh therefore deleted
        reviewer-approved values with no trace, and left the two services
        fighting over the same rows.

        The delete is selective (F353): quarterly rows are always re-authored
        by the new import, but an annual FY row is only deleted when the new
        import re-authors that exact ``(metric, period)`` - so a restated
        figure overwrites the old one, while valid FY rows the new import
        cannot re-anchor (e.g. a previous fiscal calendar whose filings fell
        out of the submissions window) are preserved with values and
        provenance intact. Facts from other documents, sources or tenants
        are never touched. Running the same import twice is idempotent:
        the same keys are deleted and re-inserted.
        """
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        conditions = [
            FinancialFact.fiscal_quarter != "FY",
            FinancialFact.fiscal_quarter.is_(None),
            # Las derivadas (FCF, margenes, crecimiento, deuda neta) se
            # recalculan en cada import a partir de las reportadas - nuevas
            # y preservadas - asi que siempre se re-autorizan; sin esta
            # condicion un segundo refresh las duplicaria.
            FinancialFact.is_reported.is_(False),
        ]
        if restated_fy_keys:
            conditions.append(
                tuple_(FinancialFact.metric, FinancialFact.period).in_(restated_fy_keys)
            )
        delete_financial_facts(
            db,
            FinancialFact.company_id == company.id,
            FinancialFact.source_id == document.id,
            tenant_filter,
            or_(*conditions),
        )
        db.flush()

    def _add_statement(
        self,
        db: Session,
        company: Company,
        document: Document,
        statement_type: str,
        row: dict[str, Any],
    ) -> int:
        period, fiscal_year, fiscal_quarter = _period(row)
        db.add(
            FinancialStatement(
                company_id=company.id,
                statement_type=statement_type,
                period=period,
                fiscal_year=fiscal_year,
                fiscal_quarter=fiscal_quarter,
                source_id=document.id,
                facts=row,
            )
        )
        return 1

    def _drop_stale_derived(
        self, db: Session, company: Company, metric: str, period: str
    ) -> None:
        """Colapsa la capa de servicio en (metrica, periodo).

        `FinancialFact` no tiene UNIQUE en (company_id, metric, period) (la
        restriccion vive en `entities.py` + migraciones, fuera de este fix), asi
        que la base no puede defenderse sola: sin este borrado, una derivada
        vieja de OTRO proveedor (o de una corrida anterior) convive con la fila
        nueva y el mismo periodo acaba con dos `fcf_margin` de valores
        distintos (FIX5-4/FIX5-7). Se borra lo derivado (is_reported=False) de
        la clave: la fila reportada que acaba de entrar la sustituye.
        """
        tenant_id = db.info.get("tenant_id")
        tenant_filter = (
            FinancialFact.tenant_id == tenant_id
            if tenant_id is not None
            else FinancialFact.tenant_id.is_(None)
        )
        # delete_financial_facts: un DELETE crudo revienta con FK NO ACTION en
        # Postgres si el hecho ya esta referenciado (ver fact_deletion.py).
        delete_financial_facts(
            db,
            FinancialFact.company_id == company.id,
            FinancialFact.metric == metric,
            FinancialFact.period == period,
            FinancialFact.is_reported.is_(False),
            tenant_filter,
        )

    def _add_facts(
        self,
        db: Session,
        company: Company,
        document: Document,
        row: dict[str, Any],
        specs: list[MetricSpec],
        seen: set[tuple[str, str]] | None = None,
    ) -> int:
        period, fiscal_year, fiscal_quarter = _period(row)
        # FMP declara la divisa de cada estado en ``reportedCurrency`` (BABA:
        # CNY, Toyota: JPY). Antes todo se guardaba como USD y la valoracion
        # comparaba un DCF en yuanes con un precio en dolares (~7x).
        reported_currency = _iso_currency(row.get("reportedCurrency"))
        count = 0
        for metric, fmp_key, template_unit in specs:
            value = _decimal(row.get(fmp_key))
            if value is None:
                continue
            unit = _with_reporting_currency(template_unit, reported_currency)
            # Deduplicacion explicita por (metrica, periodo): dos filas del
            # payload que declaran la misma magnitud para el mismo periodo son
            # UN hecho (o un duplicado sucio del proveedor), nunca dos filas
            # (FIX5-4). Sin UNIQUE en la tabla, el colapso es responsabilidad
            # del servicio.
            if seen is not None:
                key = (metric, period)
                if key in seen:
                    continue
                seen.add(key)
            self._drop_stale_derived(db, company, metric, period)
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric=metric,
                    value=value,
                    unit=unit,
                    period=period,
                    fiscal_year=fiscal_year,
                    fiscal_quarter=fiscal_quarter,
                    source_id=document.id,
                    source_type="FMP",
                    is_reported=True,
                    confidence=Decimal("0.90"),
                )
            )
            count += 1
        return count

    def _add_derived_facts(self, db: Session, company: Company, document: Document) -> int:
        """Derivadas FMP ancladas a un unico ejercicio por par de componentes.

        Resolver cada metrica con ``latest_fact`` y despues combinarlas mezclaba
        ejercicios: OCF de FY2024 con capex de FY2025, o deuda de un ano contra
        caja del siguiente. Una deuda neta asi fabricada entra en el puente de
        equity del DCF (EV - net_debt) como valor que no consta en ningun
        Balance, y el margen sale de un FCF de un ano dividido por revenue de
        otro. Aqui cada par se resuelve dentro de su mismo ``fiscal_year`` (el
        criterio de _derive_sec_metrics) y, si a ese ano le falta uno de sus
        dos componentes, no se persiste nada: la ausencia es el estado honesto
        y el motor DCF ya la trata como ``missing`` en vez de estimar.
        """

        def ownership(fact: FinancialFact) -> tuple[int, int]:
            """Misma prioridad que latest_fact: la fuente mas autoritativa gana
            el (metrica, ano) y, a igualdad de fuente, la fila ya persistida."""
            return (SOURCE_PRIORITY.get(fact.source_type or "", 50), fact.id)

        by_metric: dict[str, dict[int, FinancialFact]] = {}
        for fact in db.scalars(
            select(FinancialFact).where(
                FinancialFact.company_id == company.id,
                FinancialFact.metric.in_(DERIVED_PAIR_METRICS),
                FinancialFact.source_type == "FMP",
                FinancialFact.fiscal_quarter == "FY",
            )
        ):
            if fact.fiscal_year is None:
                continue
            current = by_metric.setdefault(fact.metric, {}).get(fact.fiscal_year)
            if current is None or ownership(fact) < ownership(current):
                by_metric[fact.metric][fact.fiscal_year] = fact

        def year_fact(metric: str, year: int) -> FinancialFact | None:
            return by_metric.get(metric, {}).get(year)

        def already_derived(metric: str, year: int) -> bool:
            return year_fact(metric, year) is not None

        count = 0
        years = sorted({year for metric_facts in by_metric.values() for year in metric_facts})
        for year in years:
            revenue = year_fact("revenue", year)
            fcf = year_fact("free_cash_flow", year)
            if fcf is None:
                ocf = year_fact("operating_cash_flow", year)
                capex = year_fact("capital_expenditure", year)
                if ocf is not None and capex is not None and ocf.unit == capex.unit:
                    fcf = self._add_derived_fact(
                        db,
                        company,
                        document,
                        "free_cash_flow",
                        ocf.value + capex.value,
                        ocf.unit,
                        ocf.period,
                        year,
                        ocf.fiscal_quarter,
                    )
                    count += 1
            if (
                fcf is not None
                and revenue is not None
                and revenue.value > 0
                # Un margen con FCF y revenue en divisas distintas no es un dato.
                and fcf.unit == revenue.unit
                and not already_derived("fcf_margin", year)
            ):
                count += 1
                self._add_derived_fact(
                    db,
                    company,
                    document,
                    "fcf_margin",
                    fcf.value / revenue.value,
                    "decimal",
                    revenue.period,
                    year,
                    revenue.fiscal_quarter,
                )
            # El crecimiento se ancla al ano anterior EXACTO: comparar con el
            # ultimo revenue ingested (puede ser el de hace dos ejercicios) y
            # etiquetarlo FY<este> seria enunciar un dato que no existe.
            previous_revenue = year_fact("revenue", year - 1)
            if (
                revenue is not None
                and previous_revenue is not None
                and previous_revenue.value > 0
                and not already_derived("revenue_growth", year)
            ):
                count += 1
                self._add_derived_fact(
                    db,
                    company,
                    document,
                    "revenue_growth",
                    revenue.value / previous_revenue.value - Decimal("1"),
                    "decimal",
                    revenue.period,
                    year,
                    revenue.fiscal_quarter,
                )
            debt = year_fact("total_debt", year)
            cash = year_fact("cash_and_equivalents", year)
            if (
                debt is not None
                and cash is not None
                and debt.unit == cash.unit
                and not already_derived("net_debt", year)
            ):
                count += 1
                self._add_derived_fact(
                    db,
                    company,
                    document,
                    "net_debt",
                    debt.value - cash.value,
                    debt.unit,
                    debt.period,
                    year,
                    debt.fiscal_quarter,
                )
        db.flush()
        return count

    def _add_derived_fact(
        self,
        db: Session,
        company: Company,
        document: Document,
        metric: str,
        value: Decimal,
        unit: str,
        period: str,
        fiscal_year: int | None,
        fiscal_quarter: str | None,
    ) -> FinancialFact:
        """Anade la derivada y la DEVUELVE: el caller encadena derivadas (FCF ->
        margen) y necesita la fila sin releerla de la base."""
        fact = FinancialFact(
            company_id=company.id,
            metric=metric,
            value=value,
            unit=unit,
            period=period,
            fiscal_year=fiscal_year,
            fiscal_quarter=fiscal_quarter,
            source_id=document.id,
            source_type="FMP",
            is_reported=False,
            is_adjusted=True,
            confidence=Decimal("0.85"),
        )
        db.add(fact)
        return fact

    async def _add_spot_price(
        self,
        db: Session,
        company: Company,
        fmp: FMPClient,
        ticker: str,
    ) -> None:
        # Barra diaria desde /quote: fecha y volumen REALES de la cotizacion.
        # Antes se tomaba profile[0].price fechado con el dia de la ingesta:
        # un refresh financiero en fin de semana fabricaba una barra del
        # sabado/domingo con el ultimo cierre conocido. Sin timestamp del
        # proveedor no hay fecha honesta, asi que no se escribe nada.
        # Misma guarda de identidad que el refresco de mercado: FMP resuelve
        # el ticker pelado en bolsas americanas y para un listado no-US
        # devuelve el gemelo o el ADR en USD. Sin guarda, esa foto entraba
        # en market_prices y la alerta evaluaba otra serie (74 del ADR)
        # mientras la ficha mostraba el cierre oficial del listado (25).
        if not bare_ticker_spot_allowed(ticker, company.exchange, company.currency):
            return
        try:
            payload = await fmp.quote(ticker)
        except Exception:  # noqa: BLE001 - best-effort: la quote no bloquea la ingesta financiera
            return
        item = payload[0] if isinstance(payload, list) and payload else None
        if not isinstance(item, dict):
            return
        if not spot_symbol_matches(item.get("symbol"), ticker):
            return
        price = _decimal(item.get("price"))
        if price is None or price <= 0:
            return
        # Fallar cerrado ante payload malformado: un timestamp o volumen
        # invalidos no deben tumbar el refresh financiero tras importar facts.
        # Fecha de sesion regular US, como en el refresco de mercado: la
        # fecha UTC fechaba manana toda foto posterior a las 19:00 ET y
        # aceptaba premarket/overnight como precio de la sesion del dia.
        from app.services.us_market_session import regular_session_date

        try:
            timestamp = int(item.get("timestamp") or 0)
            quote_date = regular_session_date(timestamp) if timestamp > 0 else None
        except (TypeError, ValueError, OverflowError, OSError):
            quote_date = None
        if quote_date is None or quote_date > datetime.now(UTC).date():
            return
        try:
            volume = int(item["volume"]) if item.get("volume") is not None else None
        except (TypeError, ValueError):
            volume = None
        existing = db.scalar(
            select(MarketPrice).where(MarketPrice.company_id == company.id, MarketPrice.date == quote_date)
        )
        if existing:
            if preserves_daily_bar(existing):
                return
            if existing.quote_currency != (item.get("currency") or None):
                price = (
                    price_in_currency(price, quote_currency=item.get("currency"),
                                      target_currency=existing.quote_currency, company=company)
                    if existing.quote_currency and item.get("currency") else None
                )
                if price is None:
                    return
            update_spot_price(db, existing, price=price, source="FMP", volume=volume,
                              quote_currency=existing.quote_currency)
            return
        # Una quote spot no es una barra ajustada: adj_close queda NULL en vez
        # de copiar close, que afirmaria un ajuste nunca realizado y
        # corromperia total-return/beta/Sharpe sobre splits o dividendos.
        db.add(
            MarketPrice(
                company_id=company.id,
                date=quote_date,
                open=price,
                high=price,
                low=price,
                close=price,
                adj_close=None,
                volume=volume,
                source="FMP",
                quote_currency=item.get("currency") or None,
            )
        )

    def _add_profile_facts(
        self,
        db: Session,
        company: Company,
        document: Document,
        profile: list[dict[str, Any]],
    ) -> int:
        if not profile:
            return 0
        row = profile[0]
        period = datetime.now(UTC).date().isoformat()
        # mktCap va en la divisa de COTIZACION del perfil, no en USD. Si esa
        # divisa es una subunidad (GBp, ZAc, ILA) no se sabe si FMP la expresa
        # en peniques o en libras: no se guarda (ausencia honesta).
        raw_quote_currency = str(row.get("currency") or "").strip()
        quote_currency = (
            None
            if raw_quote_currency in {"GBp", "GBX", "ZAc", "ZAC", "ILA", "ILa"}
            else _iso_currency(raw_quote_currency) or "USD"
        )
        count = 0
        for metric, field, unit in [
            ("beta", "beta", "decimal"),
            ("market_cap", "mktCap", quote_currency),
        ]:
            if unit is None:
                continue
            value = _decimal(row.get(field))
            if value is None:
                continue
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric=metric,
                    value=value,
                    unit=unit,
                    period=period,
                    source_id=document.id,
                    source_type="FMP_profile",
                    is_reported=True,
                    is_adjusted=False,
                    confidence=Decimal("0.75"),
                )
            )
            count += 1
        return count
