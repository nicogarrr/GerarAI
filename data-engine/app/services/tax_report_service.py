"""Fiscal-year tax computation for the private portfolio.

The report follows Spanish IRPF conventions:

- Realized gains/losses use FIFO lot accounting on sells (required by law for
  homogeneous securities). Each buy lot's unit cost includes acquisition fees;
  a deferred wash-sale loss is added separately to preserve that basis. FX
  conversion of securities gains uses the sale-date FX rate once. Later
  currency disposal is separate; purchase-date FX does not change that gain.
- Dividends are grouped by company and converted at the payment date rate.
- Withholding is matched from cash transactions whose type contains
  "withholding" / "tax" (IBKR reports gross dividend and withheld tax as
  separate CashTransaction rows in the same statement).
- Wash-sale (art. 33.5.f/g LIRPF): a realized loss is NOT computable when
  homogeneous shares are repurchased before or after the sale within the
  applicable window (two months for covered listings, a year for other values) AND those shares remain in the portfolio after
  the sale (Manual Renta 2025, cap. 11, apdo. E: "dichos valores continúan
  en el patrimonio del contribuyente tras la transmisión"; if nothing
  remains, "la pérdida patrimonial podrá imputarse íntegramente").
  Backward repurchases follow the Manual's proportionality: recompra =
  min(remanente tras la venta, comprado en los 2 meses previos), with the
  Manual's single-purchase exception (only one buy op in the prior window
  and zero holdings at its start → no limitation; the initial purchase
  itself is not a repurchase). The blocked loss is absorbed FIFO onto the
  oldest surviving in-window lots' cost basis, so it surfaces when those
  lots are sold. Forward (posterior) repurchases are also taken into
  account ("deben tenerse en cuenta las compras posteriores"),
  blocking proportionally up to the posterior buy quantity; the Manual gives no
  explicit posterior prorrata, so this is a documented interpretation.
  Losses whose forward window extends beyond the available data are
  reported as provisionally computable and flagged per sale and in the
  summary. The convention is labeled in the report
  (wash_sale_rule per declared listing, wash_sale_basis = "manual-aeat-2025")
  and applies only to this Spanish IRPF report.
  ORIENTATIVO: this report is a working paper ("orientativo, no apto para
  declarar") until signed off by a colegiado fiscal adviser. See
  summary.fiscal_disclaimer.
  Limitation: the Company listing label is not independent proof of
  admission or homogeneity across venues. Unknown or ambiguous listings are
  compared under both windows and held for classification if the result can change.
"""

from __future__ import annotations

import re
from collections import deque
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import Integer, extract, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import tenant_filters
from app.models import (
    Company,
    CorporateAction,
    FxConversion,
    Position,
    TaxReport,
    Tenant,
    Transaction,
)
from app.services.currency_ledger import (
    ANALOGY_LABEL,
    COMPUTED,
    CRITERION,
    INCOMPLETE,
    SOURCES,
    Conversion,
    CurrencyLot,
    Outflow,
    compute_currency_ledger,
    lots_from_sales,
)
from app.services.portfolio_fx_service import (
    MAX_FX_AGE_DAYS,
    TAX_CURRENCY,
    PortfolioFXService,
    rate_not_older_than,
)
from app.services.portfolio_ledger_service import PortfolioLedgerService, trade_price_fallbacks
from app.services.position_value import position_base_value
from app.services.tax_irpf_filing import (
    CARRYFORWARD_WINDOW_YEARS,
    SPECIAL_PAYMENT_TOKENS,
    UNKNOWN_COUNTRY,
    build_casillas,
    build_double_taxation,
    build_interest,
    build_loss_compensation,
    integrate_savings_base,
)
from app.services.tax_report_fingerprint import data_fingerprint
from app.services.tax_report_versioning import SECURITIES_FX_CRITERION, WASH_SALE_CRITERION, report_versioning
from app.services.tax_repurchase import (
    LISTED_REPURCHASE_RULE,
    LISTED_REPURCHASE_WINDOW,
    UNLISTED_REPURCHASE_WINDOW,
    declared_repurchase_rule,
    is_wash_sale_observation,
    repurchase_window,
)
from app.valuation.currency import normalize_currency

FIFO_METHOD = "fifo"
AVERAGE_METHOD = "average"

# Spanish IRPF wash-sale convention (art. 33.5.f LIRPF, listed securities),
# developed by Manual Renta 2025 cap. 11 apdo. E (procedimiento de recompra):
# homogeneous shares acquired within two months before or after a loss sale
# block the loss only while they remain in the portfolio after the sale,
# proportionally (min(remanente, comprado previo)), absorbed FIFO.
WASH_SALE_RULE_ID = LISTED_REPURCHASE_RULE
WASH_SALE_BASIS = "manual-aeat-2025"
WASH_SALE_WINDOW = LISTED_REPURCHASE_WINDOW

# Working-paper label: the figures follow the Manual's procedure but the
# ledger has no ISIN/listing proof and no external-broker coverage, so the
# report must be presented as orientativo until a fiscal adviser signs off.
FISCAL_DISCLAIMER = (
    "Informe orientativo, no apto para declarar sin la validación de un "
    "asesor fiscal: wash-sale según procedimiento del Manual AEAT 2025 "
    "(arts. 33.5.f y g LIRPF, proporcionalidad y FIFO); sin ISIN/cotización ni "
    "cobertura multibróker verificadas."
)

DIVIDEND_ACTIONS = {"dividend", "div", "cash_dividend", "withholding"}
def _execution_time(transaction) -> str:
    """HHMMSS de la ejecución si el ledger la trae, si no cadena vacía."""
    payload = transaction.raw_payload if isinstance(transaction.raw_payload, dict) else {}
    raw = str(payload.get("dateTime") or "")
    for sep in (";", " ", "T"):
        if sep in raw:
            digits = "".join(ch for ch in raw.split(sep, 1)[1] if ch.isdigit())
            if len(digits) >= 4:
                return digits[:6].ljust(6, "0")
    return ""


def _fx_time(conversion) -> str:
    """HHMMSS de un cambio de divisa: dateTime del Flex o, si no, tradeTime."""
    found = _execution_time(conversion)
    if found:
        return found
    payload = conversion.raw_payload if isinstance(conversion.raw_payload, dict) else {}
    digits = "".join(ch for ch in str(payload.get("tradeTime") or "") if ch.isdigit())
    return digits[:6].ljust(6, "0") if len(digits) >= 4 else ""


def _fifo_sort_key(transaction) -> tuple:
    action = _action_key(transaction.action)
    return (
        transaction.trade_date,
        _execution_time(transaction),
        0 if action in BUY_ACTIONS else 1,
        transaction.id or 0,
    )


#: ``MAX_FX_AGE_DAYS`` y la resolución con ventana viven en
#: ``portfolio_fx_service`` (fuente única). Se re-exportan aquí porque chat y
#: tests históricos los importan desde este módulo.
_rate_not_older_than = rate_not_older_than


def _defer_base(lot: dict, take: Decimal, sale: dict) -> None:
    """Difiere la pérdida bloqueada (wash-sale) también en divisa base.

    Conserva trazabilidad del importe de la pérdida al cambio de su venta.
    El cálculo DGT de una venta posterior usa el diferido nativo y lo convierte
    al cambio de esa venta posterior, no suma dos tramos FX históricos.
    deferred_base puede ser None y no sustituye esa base nativa.
    """
    if sale.get("loss_unknown"):
        # Pérdida de una venta descubierta: se calculó con coste cero en el
        # exceso, así que no es una cifra. El lote que la absorbe queda con
        # base (y diferido) desconocidos, nunca con un importe inventado.
        lot["deferred_unknown"] = True
        lot["deferred_base"] = None
        return
    if lot["deferred_base"] is None:
        return
    if sale["loss_per_share_base"] is None:
        lot["deferred_base"] = None
        return
    lot["deferred_base"] += take * sale["loss_per_share_base"]


def _defer_loss(lot: dict, take: Decimal, sale: dict) -> None:
    """Bloquea la pérdida sin sumar importes de unidades monetarias distintas."""
    native_loss = sale["loss_per_share"]
    if native_loss and _currency_unit_label(lot["currency"]) != sale["currency_unit"]:
        # La recompra cuenta para el bloqueo de la venta original. Para el
        # lote receptor no inventamos una conversión: se revisa al transmitirlo.
        lot["deferred_mixed_currency"] = True
        lot["deferred_base"] = None
    else:
        lot["deferred"] += take * native_loss
    _defer_base(lot, take, sale)


SELL_ACTIONS = {"sell", "sold"}
BUY_ACTIONS = {"buy", "bot", "b"}

#: Movimientos de caja del ledger: nunca denominados en acciones. La forma
#: canonica de la fila es el IMPORTE en ``price`` con ``quantity`` 0 o 1
#: (``quantity=0`` es legitimo para caja; el importador IBKR escribe
#: ``quantity=1, price=amount``). Antes el informe fiscal leia
#: ``price or quantity`` y el resto de consumidores multiplicaban
#: ``quantity * price``: una entrada manual ``{"dividend", 100, 0.25}`` (= 25)
#: se declaraba como 0,25 en la declaration y como 25,00 en el XIRR, un
#: error de 100x en una cifra que acaba en un impreso fiscal.
CASH_LEDGER_ACTIONS = frozenset(
    {"dividend", "div", "cash_dividend", "withholding", "interest", "fee", "cash_misc"}
)
#: Cantidades admitidas en una fila de caja bajo la convencion canonica.
CASH_UNIT_QUANTITIES = (Decimal("0"), Decimal("1"))


def _release_deferred(lot: dict, take: Decimal) -> Decimal:
    """Saca del lote la parte del diferido que corresponde a ``take`` acciones.

    El diferido (pérdida bloqueada por la regla de los dos meses) viaja con
    las acciones del lote y sale a prorrata cuando se venden. Se lleva en dos
    importes que se consumen en la misma proporción:

    - ``deferred``: en la divisa del valor. Es el que entra en el coste de la
      venta (y de ahí en euros al cambio de ESA venta, criterio DGT). Se
      devuelve para sumarlo al coste nativo.
    - ``deferred_base``: la misma pérdida en euros al cambio de la venta que
      la originó (``_defer_base``). No entra en el coste de la venta; queda en
      los lotes restantes para ``sale_simulation``. None = desconocido y sigue
      desconocido.

    Debe llamarse ANTES de restar ``take`` de ``lot["qty"]``.
    """
    qty = lot["qty"]
    if qty <= 0:
        return Decimal("0")
    if lot["deferred_base"] is not None and lot["deferred_base"] > 0:
        lot["deferred_base"] -= lot["deferred_base"] * take / qty
    released = Decimal("0")
    if lot["deferred"] > 0:
        released = lot["deferred"] * take / qty
        lot["deferred"] -= released
    return released


def _action_key(action: str | None) -> str:
    """Acción normalizada: una fila histórica « dividend » es un dividendo.

    Sin el strip, el informe fiscal la detectaba por el substring
    «dividend» pero ``is_cash_action`` decía que no era caja, así que una
    fila ambigua (quantity fuera de {0, 1}) entraba en los agregados sin
    marca de revisión.
    """
    return (action or "").strip().lower()


_MINOR_LABELS = {"GBP": "GBp", "ZAR": "ZAc", "ILS": "ILA"}


def _currency_unit_label(currency: str | None) -> str:
    """Unidad monetaria comparable: «usd» y «USD» son la misma divisa.

    Comparar el texto crudo marcaba mixed_currency (resultado N/D) en una
    venta USD contra un lote «usd» histórico, y sumaba dos cubos nativos
    para la misma divisa. La subunidad NO se funde con la principal:
    GBp/GBX (peniques) sigue distinta de GBP (libras), con etiqueta única.
    """
    major, divisor = normalize_currency(currency or TAX_CURRENCY)
    if major is None:
        return (currency or TAX_CURRENCY).strip().upper()
    if divisor and divisor != 1:
        return _MINOR_LABELS.get(major, f"{major}/{divisor}")
    return major


def is_cash_action(action: str | None) -> bool:
    """True si la accion es un movimiento de caja (no buy/sell)."""
    return _action_key(action) in CASH_LEDGER_ACTIONS


def cash_amount(transaction) -> Decimal:
    """Importe de un movimiento de caja, con la convencion unica del ledger.

    El importe vive en ``price``; ``quantity`` es 0 o 1 y NO multiplica. Se
    comparan con ``is not None`` y no por verdad: un dividendo de ``0,00``
    es un dividendo de cero, no un dividendo de ``quantity``. Si ``price``
    viniera a None (fila historica corrupta) se cae a ``quantity`` antes que
    declarar un 0 inventado.

    Helper COMPARTIDO con ``portfolio_intelligence_service`` (``_xirr`` y la
    atribucion de dividendos) para que el informe fiscal y la atribucion no
    puedan discrepar sobre el mismo movimiento de caja.
    """
    price = getattr(transaction, "price", None)
    raw = price if price is not None else getattr(transaction, "quantity", None)
    if raw is None:
        return Decimal("0")
    try:
        amount = Decimal(str(raw))
    except (ArithmeticError, ValueError):
        # Fila corrupta (texto/NaN en una columna numérica histórica): NaN
        # como centinela de «desconocido»; cash_quantity_is_canonical la
        # marca ambigua y ningún agregado la declara como cifra.
        return Decimal("NaN")
    return amount if amount.is_finite() else Decimal("NaN")


# Claves que solo escribe el importador Flex de IBKR (``dict(element.attrib)``).
# El CSV canonico (``source: ibkr_csv``) no entra: su signo lo escribe el usuario.
_BROKER_PAYLOAD_KEYS = ("type", "trxID", "transactionID", "accountId")


def is_broker_signed_cash_row(transaction) -> bool:
    """True si la fila viene de IBKR, que firma la caja desde la cuenta.

    IBKR publica la retencion como importe NEGATIVO y su reversion como
    POSITIVO; la entrada manual guarda la retencion en positivo.
    """
    payload = getattr(transaction, "raw_payload", None) or {}
    if not isinstance(payload, dict):
        return False
    return any(key in payload for key in _BROKER_PAYLOAD_KEYS)


def withholding_cost(transaction) -> Decimal:
    """Retencion soportada por la fila, con signo: >0 retenido, <0 devuelto.

    Filas de IBKR: coste = -importe, asi una reversion (+15) resta en vez de
    sumar otra retencion. Resto (entrada manual, historico sin origen): el
    valor absoluto, como hasta ahora.

    Helper COMPARTIDO con ``portfolio_intelligence_service._xirr``.
    """
    amount = cash_amount(transaction)
    if is_broker_signed_cash_row(transaction):
        return -amount
    return abs(amount)


def cash_quantity_is_canonical(transaction) -> bool:
    """False si la fila de caja rompe la convencion (quantity fuera de {0, 1}).

    Una fila asi es ambigua: 25 unidades a 0,25 (importe 6,25) o un dividendo
    de 25 mal escrito. Se acepta el importe de ``price`` pero la fila se
    marca para revision en vez de declararse en silencio.
    """
    if not cash_amount(transaction).is_finite():
        return False
    quantity = getattr(transaction, "quantity", None)
    if quantity is None:
        return True
    try:
        parsed = Decimal(str(quantity))
    except (ArithmeticError, ValueError):
        return False
    return parsed.is_finite() and parsed in CASH_UNIT_QUANTITIES


def _money(value: Decimal | None) -> float | None:
    if value is None or not value.is_finite():
        return None
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _asset_kind(transaction) -> str:
    """Tipo fiscal del valor según el extracto: 'etf', 'accion' o 'desconocido'.

    Solo se afirma ETF con identificación positiva del bróker
    (assetCategory=FUND o subCategory=ETF/ETN, mismo criterio que el libro de
    divisas); STK sin subcategoría de fondo es acción; sin payload del
    extracto (alta manual) no se adivina.
    """
    payload = transaction.raw_payload if isinstance(transaction.raw_payload, dict) else {}
    category = str(payload.get("assetCategory") or "").upper()
    sub = str(payload.get("subCategory") or "").upper()
    if category == "FUND" or sub in {"ETF", "ETN"}:
        return "etf"
    if category == "STK":
        return "accion"
    return "desconocido"


def _new_cash_bucket(ticker: str, transaction) -> dict:
    return {
        "ticker": ticker,
        "currency": transaction.currency,
        # Divisas de las filas del bloque: sumar importes nativos de dos
        # divisas (mismo ticker, dos listados) da una cifra sin significado
        # que se pintaba con la divisa de la primera fila.
        "currencies": {_currency_unit_label(transaction.currency)},
        "dividends_native": Decimal("0"),
        "dividends_base": Decimal("0"),
        "withholding_native": Decimal("0"),
        "withholding_base": Decimal("0"),
        "missing_fx": False,
        "ambiguous_cash": False,
        "unattributed": False,
        "payments": [],
        "special_payments": [],
    }


def _unattributed_label(transaction) -> str:
    """A stable, visible label for cash whose company could not be resolved.

    The symbol is recovered from the raw Flex payload when present so the
    reviewer can see WHICH issuer is unattributed instead of a single opaque
    "unattributed" bucket.
    """
    payload = transaction.raw_payload or {}
    for key, value in payload.items():
        if str(key).lower() in {"symbol", "underlyingsymbol"} and value:
            return f"UNATTRIBUTED:{str(value).strip().upper()}"
    return f"UNATTRIBUTED:{transaction.currency or '???'}:{transaction.action or '?'}"


def _raw_action_label(transaction) -> str:
    """Tipo ORIGINAL del bróker para el detector de pagos especiales.

    IBKR guarda el ``type`` del CashTransaction ("Dividends", "Payment In
    Lieu Of Dividends", "Withholding Tax"...) en ``Transaction.raw_payload``;
    la acción normalizada colapsa variantes a "dividend" y haría invisible un
    payment in lieu o un return of capital. Fail-closed: el tipo original
    manda cuando existe; si no hay payload, se usa la acción normalizada.
    """
    payload = transaction.raw_payload or {}
    if isinstance(payload, dict):
        original = payload.get("type") or payload.get("transactionType")
        if original:
            return str(original)
    return transaction.action


def backward_repurchase_quantity(prior_buys, prior_sells, lots, sale_date, quantity, *, window=WASH_SALE_WINDOW):
    """AEAT backward window, including the single initial purchase exception."""
    window_start = sale_date - window
    buys = [(day, qty) for day, qty in prior_buys if window_start <= day <= sale_date]
    holdings_before = max(
        sum((qty for day, qty in prior_buys if day < window_start), Decimal("0"))
        - sum((qty for day, qty in prior_sells if day < window_start), Decimal("0")),
        Decimal("0"),
    )
    if len(buys) == 1 and holdings_before <= 0:
        return Decimal("0")
    eligible = sum((min(lot["qty"], lot["capacity"]) for lot in lots
                    if window_start <= lot["date"] <= sale_date), Decimal("0"))
    return min(quantity, eligible, sum((qty for _, qty in buys), Decimal("0")))


ZERO_COST_REVIEW_LABEL = "Coste 0 (regalo / spin-off): revisar"


def is_zero_cost_buy(transaction) -> bool:
    """Compra con cantidad positiva a precio 0 (regalo, spin-off, liberadas)."""
    return (
        (transaction.action or "").lower() in BUY_ACTIONS
        and transaction.quantity is not None
        and transaction.quantity > 0
        and transaction.price is not None
        and transaction.price == 0
    )


def zero_cost_buys_for_review(events_by_ticker, start, end) -> list[dict]:
    """Compras a coste 0 relevantes para el ejercicio, para revisión manual.

    Relevantes: las del propio ejercicio y las anteriores de tickers con
    ventas en el ejercicio (su lote a coste 0 puede estar en esas ventas).
    No altera el FIFO ni ningún importe: solo las lista con su etiqueta.
    """
    rows: list[dict] = []
    for ticker, events in events_by_ticker.items():
        sold_in_year = any(
            (t.action or "").lower() in SELL_ACTIONS and start <= t.trade_date <= end
            for t in events
        )
        for transaction in events:
            if not is_zero_cost_buy(transaction) or transaction.trade_date > end:
                continue
            if transaction.trade_date >= start or sold_in_year:
                rows.append(
                    {
                        "ticker": ticker,
                        "date": transaction.trade_date.isoformat(),
                        "quantity": float(transaction.quantity),
                        "label": ZERO_COST_REVIEW_LABEL,
                    }
                )
    return sorted(rows, key=lambda r: (r["date"], r["ticker"]))


#: Acciones fiscales donde una copia exacta contamina coste o ingresos.
_DUPLICATE_ACTIONS = BUY_ACTIONS | SELL_ACTIONS | DIVIDEND_ACTIONS | {
    "interest", "fee", "cash_misc",
}


def find_duplicate_movements(pairs) -> tuple[set[int], list[dict]]:
    """Copias exactas de un movimiento ya registrado (doble importación).

    Misma cartera, empresa, fecha, acción, cantidad, precio, comisiones,
    divisa y hora de ejecución (si el ledger la trae). Dos ejecuciones del
    bróker con ``external_id`` distinto son operaciones distintas aunque
    coincidan en todo lo demás, y nunca se marcan. El ``manual-<uuid>``
    que el ledger autogenera al alta manual no identifica ninguna
    ejecución: dos copias manuales exactas sí se marcan (CF-08).
    Devuelve los ids de las
    copias sobrantes y su lista para revisión manual: la copia no entra en
    el FIFO ni en los agregados (no contamina el coste), pero queda
    señalada hasta que el usuario la borre o confirme que era real.
    """
    seen: dict[tuple, object] = {}
    duplicate_ids: set[int] = set()
    duplicates: list[dict] = []
    for transaction, company in pairs:
        action = (transaction.action or "").lower()
        if action not in _DUPLICATE_ACTIONS and "dividend" not in action \
                and "withholding" not in action and "interest" not in action \
                and "fee" not in action:
            continue
        ticker = company.ticker if company is not None else _unattributed_label(transaction)
        key = (
            transaction.portfolio_id, ticker, transaction.trade_date, action,
            transaction.quantity, transaction.price, transaction.fees,
            (transaction.currency or "").strip().upper(),
            _execution_time(transaction),
        )
        first = seen.get(key)
        if first is None:
            seen[key] = transaction
            continue
        def _broker_external_id(row):
            value = getattr(row, "external_id", None)
            if isinstance(value, str) and value.startswith("manual-"):
                return None  # autogenerado al alta manual, no es del bróker
            return value

        first_external = _broker_external_id(first)
        external = _broker_external_id(transaction)
        if first_external and external and first_external != external:
            continue
        if transaction.id is not None:
            duplicate_ids.add(transaction.id)
        duplicates.append({
            "ticker": ticker,
            "date": transaction.trade_date.isoformat(),
            "action": action,
            "quantity": float(transaction.quantity or 0),
            "price": _money(transaction.price),
            "currency": transaction.currency,
            "reason": "movimiento duplicado exacto de otro ya registrado: "
                      "la copia no entra en el cálculo; bórrala o confirma "
                      "que fueron dos operaciones reales",
        })
    return duplicate_ids, duplicates

def _minor_divisor(transaction) -> Decimal:
    """Subunidades por unidad de la divisa de la operacion (``GBp`` -> 100).

    El libro de divisas agrupa por divisa principal (``.upper()``: «GBp» cae
    en «GBP»), asi que sus importes nativos se pasan a libras antes de sumar.
    """
    return Decimal(normalize_currency(transaction.currency)[1])


def replay_tax_fifo(events, resolve_rate, start, end, *, window=WASH_SALE_WINDOW):
    """Pure annual FIFO/recompra replay, also used by read-only sale estimates.

    Returns remaining lots (including deferred bases) and sales for the window.
    Does not write transactions or tax snapshots.
    """
    lots: deque[dict] = deque()
    open_loss_sales: list[dict] = []
    year_sales: list[dict] = []
    # Chronological buy/sell history for this ticker, used ONLY for
    # the Manual AEAT 2025 backward proportionality
    # (min(remanente, comprado previo) + single-purchase exception).
    prior_buys: list[tuple] = []  # (trade_date, quantity)
    prior_sells: list[tuple] = []  # (trade_date, quantity)
    for transaction in events:
        action = _action_key(transaction.action)
        if action in BUY_ACTIONS:
            if transaction.quantity is None or transaction.quantity <= 0:
                # Ingesta: lotes de compra sin cantidad positiva se
                # rechazan (nunca entran a la base de coste).
                continue
            acquisition_cost = transaction.quantity * transaction.price + transaction.fees
            unit_native = (
                acquisition_cost / transaction.quantity
                if transaction.quantity
                else Decimal("0")
            )
            # IRPF: el valor de adquisición se convierte a divisa base
            # al tipo de la FECHA DE COMPRA (no al de la venta). Sin
            # tipo real el coste en base queda desconocido (None).
            buy_rate = resolve_rate(transaction.currency, transaction.trade_date)
            lot = {
                "qty": transaction.quantity,
                "unit": unit_native,
                "unit_base": unit_native * buy_rate if buy_rate is not None else None,
                "deferred": Decimal("0"),
                # Sin tipo de cambio de compra el coste en base es
                # desconocido: el diferido en base tambien (None, ver
                # _defer_base), nunca un 0 con pinta de dato conocido.
                "deferred_base": Decimal("0") if buy_rate is not None else None,
                "capacity": transaction.quantity,
                "date": transaction.trade_date,
                "currency": transaction.currency or TAX_CURRENCY,
            }
            # Forward window: this buy can repurchase earlier loss sales.
            still_open: list[dict] = []
            for sale in open_loss_sales:
                if transaction.trade_date > sale["date"] + window:
                    continue  # forward window closed
                if sale["qty_unblocked"] > 0 and lot["capacity"] > 0:
                    take = min(lot["capacity"], sale["qty_unblocked"])
                    _defer_loss(lot, take, sale)
                    lot["capacity"] -= take
                    sale["blocked_qty"] += take
                    sale["qty_unblocked"] -= take
                still_open.append(sale)
            open_loss_sales = still_open
            lots.append(lot)
            prior_buys.append((transaction.trade_date, transaction.quantity))
            continue
        if action not in SELL_ACTIONS:
            continue

        if transaction.quantity is None or transaction.quantity <= 0:
            # Ingesta: ventas sin cantidad positiva se rechazan.
            continue
        remaining = transaction.quantity
        proceeds_native = transaction.quantity * transaction.price - transaction.fees
        # Coste en la divisa del valor (incluye el diferido nativo de los
        # lotes consumidos). El coste en euros sale de aquí, al cambio de la
        # venta (criterio DGT, más abajo): NO se suma lote a lote al cambio de
        # cada compra.
        cost_native = Decimal("0")
        # Lote consumido en otra divisa que la venta (doble listado / cambio
        # de divisa del valor): coste y resultado nativos mezclan divisas y
        # convertirlos al cambio de la venta no los arregla. N/D + revisión.
        mixed_currency = False
        # Coste desconocido aunque la venta esté cubierta: algún lote consumido
        # arrastra una pérdida diferida de una venta descubierta.
        cost_unknown = False
        while remaining > Decimal("0") and lots:
            lot = lots[0]
            take = min(lot["qty"], remaining)
            if lot.get("deferred_unknown"):
                cost_unknown = True
            if lot.get("deferred_mixed_currency") or _currency_unit_label(lot.get("currency")) != _currency_unit_label(
                transaction.currency
            ):
                mixed_currency = True
            cost_native += take * lot["unit"]
            released = _release_deferred(lot, take)
            if released:
                cost_native += released
            lot["qty"] -= take
            if lot["qty"] == 0:
                lots.popleft()
            remaining -= take
        # Over-sell: se vendió más de lo comprado. El remanente se
        # valora a coste cero pero se MARCA con warning explícito en
        # vez de registrar una ganancia silenciosa.
        over_sell_quantity = remaining if remaining > Decimal("0") else Decimal("0")
        over_sell = over_sell_quantity > 0

        gain_native = proceeds_native - cost_native
        # Criterio DGT elegido: ganancia en moneda del valor, convertida una
        # sola vez al cambio de la venta. La posterior transmisión de divisa
        # es un hecho fiscal separado, no se mezcla con esta venta de acciones.
        sell_rate = resolve_rate(transaction.currency, transaction.trade_date)
        proceeds_base = proceeds_native * sell_rate if sell_rate is not None else None
        cost_base = cost_native * sell_rate if sell_rate is not None else None
        gain_base_raw = gain_native * sell_rate if sell_rate is not None else None
        if cost_unknown or mixed_currency:
            # El coste nativo arrastra la pérdida diferida (inventada) de una
            # venta descubierta: convertirlo al cambio de la venta no lo hace
            # conocido. Coste y resultado en euros, N/D (#2590).
            cost_base = None
            gain_base_raw = None
        # TODA venta válida entra en el historial, con ganancia o con
        # pérdida: holdings_before_window alimenta la excepción de
        # compra única del Manual, y omitir las ventas rentables lo
        # infla (bloquearía pérdidas que AEAT permite computar).
        prior_sells.append((transaction.trade_date, transaction.quantity))
        # La pérdida del valor se calcula primero en su moneda y se convierte
        # al cambio de la venta, sin mezclar el resultado separado de divisa.
        is_loss = (
            gain_base_raw < 0 if gain_base_raw is not None else gain_native < 0
        )
        if is_loss:
            sale = {
                "date": transaction.trade_date,
                "currency_unit": _currency_unit_label(transaction.currency),
                "qty_unblocked": transaction.quantity,
                # Pérdida por acción en divisa; 0 si en divisa hubo
                # ganancia (la pérdida existe solo en euros).
                "loss_per_share": max(-gain_native, Decimal("0")) / transaction.quantity,
                # Pérdida por acción en base (al cambio de esta venta,
                # criterio DGT); 0 si en base no hay pérdida que diferir.
                "loss_per_share_base": (
                    max(-gain_base_raw, Decimal("0")) / transaction.quantity
                    if gain_base_raw is not None
                    else None
                ),
                "blocked_qty": Decimal("0"),
                # Con exceso a coste cero la pérdida no es una cifra; si
                # además arrastra un diferido desconocido, tampoco. Lo que
                # se difiera de ella deja el lote con base desconocida.
                "loss_unknown": over_sell or cost_unknown or mixed_currency,
            }
            # Backward window (Manual Renta 2025, apdo. E.1): prior-window
            # buys block only for the shares still held, proportionally:
            #   recompra = min(remanente tras la venta,
            #                  comprado en los 2 meses previos),
            # absorbed FIFO onto the oldest surviving in-window lots.
            # Exception: a single buy op in the prior window with zero
            # holdings at its start is the initial purchase itself,
            # not a repurchase → no limitation.
            window_start = transaction.trade_date - window
            recompra_prev_qty = backward_repurchase_quantity(
                prior_buys, prior_sells, lots, transaction.trade_date, sale["qty_unblocked"], window=window
            )
            to_block = recompra_prev_qty
            for lot in lots:
                if to_block <= 0 or sale["qty_unblocked"] <= 0:
                    break
                if lot["date"] < window_start or lot["capacity"] <= 0 or lot["qty"] <= 0:
                    continue
                take = min(lot["capacity"], lot["qty"], to_block, sale["qty_unblocked"])
                _defer_loss(lot, take, sale)
                lot["capacity"] -= take
                sale["blocked_qty"] += take
                sale["qty_unblocked"] -= take
                to_block -= take
            open_loss_sales.append(sale)
        else:
            sale = None

        if start <= transaction.trade_date <= end:
            year_sales.append(
                {
                    "transaction": transaction,
                    "proceeds_native": proceeds_native,
                    "cost_native": cost_native,
                    "gain_native": gain_native,
                    "proceeds_base": proceeds_base,
                    "cost_base": cost_base,
                    "gain_base_raw": gain_base_raw,
                    "sale": sale,
                    "over_sell": over_sell,
                    "over_sell_quantity": over_sell_quantity,
                    "cost_unknown": cost_unknown,
                    "mixed_currency": mixed_currency,
                }
            )
    return lots, year_sales


def _replayed_sale_result(entry: dict) -> tuple:
    sale = entry["sale"]
    return (
        entry["cost_native"], entry["cost_base"], entry["gain_native"], entry["gain_base_raw"],
        sale["blocked_qty"] if sale is not None else Decimal(0),
        entry["cost_unknown"], entry["mixed_currency"],
    )


def replay_classified_sales(events, resolve_rate, start, end, *, rule: str | None, last_data_date: date):
    if rule is not None:
        window = repurchase_window(rule)
        _, sales = replay_tax_fifo(events, resolve_rate, start, end, window=window)
        return window, sales

    # Compare both legal alternatives rather than presenting either as the
    # applicable rule. Earlier deferred losses can affect a later sale too.
    _, short_sales = replay_tax_fifo(events, resolve_rate, start, end, window=LISTED_REPURCHASE_WINDOW)
    _, long_sales = replay_tax_fifo(events, resolve_rate, start, end, window=UNLISTED_REPURCHASE_WINDOW)
    for short, long in zip(short_sales, long_sales, strict=True):
        sale = long["sale"]
        still_uncertain = (
            sale is not None and sale["qty_unblocked"] > 0
            and sale["date"] + UNLISTED_REPURCHASE_WINDOW > last_data_date
        )
        long["wash_sale_pending_classification"] = still_uncertain or _replayed_sale_result(long) != _replayed_sale_result(short)
    return UNLISTED_REPURCHASE_WINDOW, long_sales


def cancelled_buy_dates(events) -> list[date]:
    """Fechas de compras anuladas por el broker (accion ``cancelled``) de un valor.

    La original anulada ya no entra en el FIFO. Si solo se conoce el sentido por
    ``raw_payload.buySell`` y no es una venta, se trata como compra. No se
    adivina el caso dudoso: sentido desconocido cuenta como compra anulada.
    """
    dates: list[date] = []
    for transaction in events:
        if (transaction.action or "").lower() != "cancelled":
            continue
        payload = transaction.raw_payload if isinstance(transaction.raw_payload, dict) else {}
        side = str(payload.get("buySell") or "").split("(", 1)[0].strip().lower()
        if side in {"sell", "sold", "s"}:
            continue
        dates.append(transaction.trade_date)
    return dates


def flag_cancelled_lot_sales(events, year_sales: list[dict]) -> None:
    """Marca ``cancelled_lot`` en las ventas del ejercicio que no se pueden fiar."""
    cancelled_dates = cancelled_buy_dates(events)
    for entry in year_sales:
        entry["cancelled_lot"] = any(
            day <= entry["transaction"].trade_date for day in cancelled_dates
        )


def flag_pending_split_sales(events, year_sales: list[dict], pending_split_dates) -> None:
    """Marca ``pending_split`` en ventas cuyo coste FIFO puede estar sin reescalar.

    Un split (o reverse split) registrado pero NO aplicado deja las patas
    anteriores a su fecha efectiva en términos pre-split: una venta
    posterior consume lotes con cantidad/precio antiguos y el coste sale
    mal en silencio (p. ej. compra 10×100, split 4:1 pendiente, venta
    10×30 post-split: el motor daría coste 1.000 y pérdida −700 cuando el
    coste real es 250 y la ganancia +50). Hasta aplicar la acción
    corporativa (``CorporateActionService.apply_action`` reescala las
    patas conservando el coste total) la venta no es declarable: N/D y
    revisión manual, mismo patrón que ``cancelled_lot``. Un split
    pendiente anterior a la primera compra ya está reflejado en las patas
    (histórico) y no marca nada; tampoco una venta anterior a la fecha
    efectiva, cuyas patas se reescalarían en la misma proporción.
    """
    buy_dates = [
        t.trade_date for t in events if (t.action or "").lower() in BUY_ACTIONS
    ]
    for entry in year_sales:
        sale_date = entry["transaction"].trade_date
        entry["pending_split"] = any(
            effective <= sale_date
            and any(day < effective for day in buy_dates)
            for effective in pending_split_dates
        )


def sanitize_realized_over_sells(realized: list[dict]) -> list[dict]:
    """Read-time copy for legacy reports, never rewrite persisted JSON."""
    from copy import deepcopy

    result = deepcopy(realized)
    for bucket in result:
        affected = bool(bucket.get("over_sell"))
        for sale in bucket.get("sales", []):
            if sale.get("over_sell"):
                affected = True
                for key in ("cost_native", "cost_base", "gain_native", "gain_base", "raw_gain_native"):
                    sale[key] = None
        if affected:
            bucket["cost_native"] = None
            bucket["gain_native"] = None
            bucket["gain_base"] = None
    return result


def sanitize_summary_over_sells(summary: dict | None, realized: list[dict]) -> dict:
    """Copia de lectura del resumen de un informe persistido antiguo.

    Un informe guardado antes de anular las ventas descubiertas puede llevar
    la plusvalia total y la base imponible con el coste inventado (cero).
    Si algun bloque tiene over_sell, ambos totales salen None al leer (misma
    regla que ``compute_report``); el JSON persistido no se reescribe.
    """
    result = dict(summary or {})
    if any(
        bucket.get("over_sell")
        or any(sale.get("over_sell") for sale in bucket.get("sales", []))
        for bucket in realized or []
    ):
        result["total_realized_gain_base"] = None
        result["net_taxable_base"] = None
        flagged = set(result.get("over_sell") or [])
        flagged.update(
            bucket["ticker"]
            for bucket in realized
            if bucket.get("ticker")
            and (
                bucket.get("over_sell")
                or any(sale.get("over_sell") for sale in bucket.get("sales", []))
            )
        )
        result["over_sell"] = sorted(flagged)
    return result


# Prefijos ISIN que no identifican una jurisdicción fiscal nacional (Euroclear,
# instrumentos supranacionales o códigos de reserva/internos).
_NON_JURISDICTION_ISIN_PREFIXES = frozenset({"XS", "EU", "EZ", "ZZ", "XX", "XF"})
_ADR_NAME_RE = re.compile(r"\b(?:ADR|ADS|DEPOSITARY)\b")


def _is_adr_company(company: Company) -> bool:
    """Detecta señales explícitas de ADR/ADS para no atribuir un ISIN ``US`` al emisor subyacente."""
    company_type = (company.company_type or "").lower()
    if "adr" in company_type or "ads" in company_type:
        return True
    for item in list(company.special_risks or []) + list(company.factor_tags or []):
        token = str(item).strip().lower()
        if token in {"adr", "ads"} or token.startswith(("adr:", "ads:")):
            return True
    return bool(_ADR_NAME_RE.search((company.name or "").upper()))


def _resolve_company_country(company: Company) -> str | None:
    """Resuelve el país fiscal aproximado del emisor: ``domicile_country`` o prefijo ISIN.

    ``Company.domicile_country`` siempre tiene prioridad. Si falta o está en
    blanco, se extrae el prefijo de 2 letras de un ``Company.isin`` válido
    (12 caracteres alfanuméricos ASCII), excluyendo prefijos no nacionales
    (``XS``, ``EU``, ``EZ``, ``ZZ``, ``XX``, ``XF``) y evitando atribuir a
    ``US`` recibos de depósito (ADR/ADS) con señales explícitas de ADR.
    """
    domicile = (company.domicile_country or "").strip().upper()
    if domicile and domicile != UNKNOWN_COUNTRY:
        return domicile
    isin = (company.isin or "").strip().upper()
    if len(isin) != 12 or not isin.isascii() or not isin.isalnum() or not isin[:2].isalpha():
        return None
    prefix = isin[:2]
    if prefix in _NON_JURISDICTION_ISIN_PREFIXES:
        return None
    if prefix == "US" and _is_adr_company(company):
        return None
    return prefix


#: Clave reservada dentro del JSON ``summary`` persistido donde
#: ``regenerate_report`` guarda la capa de declaración (``filing``) ya
#: calculada. Sin ella, cada GET de un informe guardado recalculaba la
#: capa y, para la compensación de pérdidas, hasta 8 ejercicios
#: anteriores completos (BCF-10). Al leer se extrae y nunca se expone
#: dentro de ``summary``.
FILING_SNAPSHOT_KEY = "_filing_snapshot"


def _json_snapshot(value):
    """Copia JSON-segura de la capa de declaración para persistirla.

    ``Decimal`` -> float y fechas -> ISO, igual que las codifica la API;
    el resto (dict/list/str/num/bool/None) pasa tal cual.
    """
    if isinstance(value, dict):
        return {str(k): _json_snapshot(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_snapshot(v) for v in value]
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


class TaxReportService:
    """Compute and persist per-fiscal-year tax snapshots."""

    def __init__(self, fx_backfill=None) -> None:
        self.fx = PortfolioFXService()
        self.settings = get_settings()
        # Seam de tests para el backfill BCE del informe. None = mecanismo
        # existente de PortfolioLedgerService (solo red fuera de APP_ENV=test).
        self._fx_backfill = fx_backfill

    def compute_report(self, db: Session, fiscal_year: int, include_filing: bool = True, tme: Decimal | None = None, fx_conversions=None, fx_opening_complete: bool = False,
        fx_income_by_analogy: bool = False) -> dict:
        # IRPF y Modelo 720 se declaran SIEMPRE en euros al tipo del BCE de la
        # fecha de cada operacion, sea cual sea la divisa base de la cartera
        # (EUR, USD...). La divisa base es una preferencia de visualizacion;
        # la fiscal la fija la AEAT.
        base_currency = TAX_CURRENCY

        start = date(fiscal_year, 1, 1)
        end = date(fiscal_year, 12, 31)

        # outerjoin, not join: a cash row with company_id NULL (an IBKR
        # dividend or retention whose symbol could not be resolved) is real
        # taxable income. The INNER JOIN dropped it silently, so the report
        # declared zero dividends with no flag anywhere.
        rows = db.execute(
            select(Transaction, Company)
            .outerjoin(Company, Transaction.company_id == Company.id)
            .where(Transaction.trade_date >= start, Transaction.trade_date <= end)
            .order_by(Transaction.trade_date, Transaction.id)
        ).all()

        # Antes de leer la tabla FX: si el último tipo guardado para alguna
        # fecha del ejercicio es más viejo que la ventana, se intenta la
        # descarga oficial del BCE (mecanismo existente del ledger). Si el BCE
        # no responde, resolve_rate devuelve None y el bloque se marca
        # missing_fx: nunca se usa un tipo de 2024 para una operación de 2026.
        if rows:
            PortfolioLedgerService(fx_backfill=self._fx_backfill).ensure_historical_fx(
                db,
                currencies={
                    transaction.currency for transaction, _ in rows if transaction.currency
                },
                base_currency=base_currency,
                since=min(transaction.trade_date for transaction, _ in rows),
                through=max(transaction.trade_date for transaction, _ in rows),
                dates={transaction.trade_date for transaction, _ in rows},
            )

        # Lote FX: UNA tabla por informe (anti N+1). Antes `self.fx.rate(...)`
        # se llamaba una vez por cada fila de dividendo/retencion/otros y otra
        # por cada venta, con 1-2 SELECT cada vez; y como `_build_filing`
        # recalcula los cuatro ejercicios anteriores, un solo GET recorria el
        # libro entero unas 5 veces. `rate_from_table` replica `rate` en
        # memoria (mismo par, misma fecha maxima, mismo inverso).
        fx_table = self.fx.fx_table(
            db,
            currencies={transaction.currency for transaction, _ in rows if transaction.currency},
            base_currency=base_currency,
            as_of_max=max(
                (transaction.trade_date for transaction, _ in rows), default=end
            ),
        )

        def resolve_rate(currency: str | None, as_of: date) -> Decimal | None:
            # IRPF: tipo de la FECHA de cada operación. Se acepta el último
            # publicado hasta MAX_FX_AGE_DAYS antes (fines de semana y
            # festivos TARGET); uno más viejo NO es el tipo de esa fecha y
            # deja el importe en base desconocido (None, missing_fx) en vez
            # de convertir en silencio con un tipo de semanas o meses atrás.
            return _rate_not_older_than(
                fx_table,
                quote_currency=currency or "",
                base_currency=base_currency,
                as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )

        inconsistent_cash: list[dict] = []
        # Filas del ejercicio que el motor no sabe clasificar (accion
        # desconocida, o compra/venta sin empresa resuelta): antes se
        # ignoraban en silencio y el informe podia salir "limpio" omitiendo
        # un hecho imponible. Se listan y fuerzan revision manual; los
        # movimientos de caja no imponibles conocidos (deposito/retirada/
        # traspaso/cancelada) no cuentan.
        unclassified_rows: list[dict] = []
        _known_non_taxable = {"deposit", "withdrawal", "transfer", "cancelled", "cancel"}

        dividends_by_company: dict[str, dict] = {}
        realized_by_company: dict[str, dict] = {}
        misc_rows: list[dict] = []
        # Copias exactas (doble importación): señaladas y fuera de los
        # agregados, para que no dupliquen dividendos ni coste FIFO.
        duplicate_ids, duplicate_movements = find_duplicate_movements(rows)

        # First pass: dividends, withholding and misc cash movements.
        for transaction, company in rows:
            if transaction.id in duplicate_ids:
                continue
            action = _action_key(transaction.action)
            if company is None:
                # Taxable cash with no resolvable company (an IBKR dividend or
                # retention whose symbol is not in the workspace). It must not
                # disappear: it is income, and hiding it produces a filing that
                # understates the taxable base with no flag.
                if not (
                    action in DIVIDEND_ACTIONS
                    or "dividend" in action
                    or "withholding" in action
                    or "interest" in action
                    or "fee" in action
                    or action == "cash_misc"
                ):
                    if action not in _known_non_taxable:
                        unclassified_rows.append({
                            "date": transaction.trade_date.isoformat(),
                            "ticker": _unattributed_label(transaction),
                            "action": action or None,
                            "currency": transaction.currency,
                            "reason": "sin empresa resuelta: no entra en el informe fiscal",
                        })
                    continue
                ticker = _unattributed_label(transaction)
                if ticker not in dividends_by_company:
                    dividends_by_company[ticker] = _new_cash_bucket(ticker, transaction)
                dividends_by_company[ticker]["unattributed"] = True
            else:
                ticker = company.ticker
            if action in DIVIDEND_ACTIONS or "dividend" in action or "withholding" in action:
                rate = resolve_rate(transaction.currency, transaction.trade_date)
                amount_native = cash_amount(transaction)
                ambiguous_cash_row = is_cash_action(action) and not cash_quantity_is_canonical(transaction)
                if ambiguous_cash_row:
                    inconsistent_cash.append(
                        {
                            "ticker": ticker,
                            "date": transaction.trade_date.isoformat(),
                            "action": action,
                            # nosemgrep: gerarai-money-none-to-zero -- columna NOT NULL (default 0): el `or 0` no convierte ningun None real
                            "quantity": float(transaction.quantity or 0),
                            # Valor crudo (price x quantity no canonica): es
                            # un CANDIDATO a revisar, nunca un pago medido.
                            "amount": _money(amount_native),
                            "candidate": True,
                            "currency": transaction.currency,
                        }
                    )
                # Never convert at par: without a real FX rate the base
                # amount is unknown and must stay None.
                amount_base = amount_native * rate if rate is not None else None
                bucket = dividends_by_company.setdefault(
                    ticker, _new_cash_bucket(ticker, transaction)
                )
                bucket["currencies"].add(_currency_unit_label(transaction.currency))
                if company is None:
                    bucket["unattributed"] = True
                if "withholding" in action or "tax" in action:
                    withheld = withholding_cost(transaction)
                    withheld_base = withheld * rate if rate is not None else None
                    if ambiguous_cash_row:
                        # Fila ambigua: NO entra en los agregados ni en las
                        # casillas derivadas hasta resolverla (None +
                        # manual_review, nunca un total con pinta de exacto).
                        bucket["ambiguous_cash"] = True
                    else:
                        bucket["withholding_native"] += withheld
                        if withheld_base is not None:
                            bucket["withholding_base"] += withheld_base
                        else:
                            bucket["missing_fx"] = True
                    withholding_row = {
                        "date": transaction.trade_date.isoformat(),
                        "type": "withholding",
                        "raw_action": _raw_action_label(transaction),
                        "amount_native": _money(withheld),
                        "amount_base": _money(withheld_base) if withheld_base is not None else None,
                    }
                    if ambiguous_cash_row:
                        # Fila ambigua: la cifra derivada de price es un
                        # candidato (lista de revision), no un pago medido.
                        withholding_row["amount_native"] = None
                        withholding_row["amount_base"] = None
                        withholding_row["ambiguous"] = True
                        withholding_row["manual_review"] = True
                    bucket["payments"].append(withholding_row)
                else:
                    raw_label = _raw_action_label(transaction)
                    special = any(
                        token in raw_label.lower()
                        for token in SPECIAL_PAYMENT_TOKENS
                    )
                    payment_row = {
                        "date": transaction.trade_date.isoformat(),
                        "type": "special" if special else "dividend",
                        "raw_action": raw_label,
                        "amount_native": _money(amount_native),
                        "amount_base": _money(amount_base),
                    }
                    if ambiguous_cash_row:
                        # La cifra cruda vive solo en inconsistent_cash como
                        # candidato etiquetado; aqui seria una invencion
                        # visible para cualquier consumidor/exportacion.
                        payment_row["amount_native"] = None
                        payment_row["amount_base"] = None
                        payment_row["ambiguous"] = True
                        payment_row["manual_review"] = True
                    bucket["payments"].append(payment_row)
                    if special:
                        # Payment in lieu / return of capital / stock lending:
                        # NO es dividendo ordinario. Queda fuera de las sumas
                        # (casilla 0029 y deducción 0588) y se lista para
                        # revisión manual: clasificarlo como ordinario sería
                        # inventar un tratamiento fiscal.
                        bucket["special_payments"].append(payment_row)
                        if amount_base is None:
                            bucket["missing_fx"] = True
                    else:
                        if ambiguous_cash_row:
                            bucket["ambiguous_cash"] = True
                        else:
                            bucket["dividends_native"] += amount_native
                            if amount_base is not None:
                                bucket["dividends_base"] += amount_base
                            else:
                                bucket["missing_fx"] = True
                continue

            if action in {"interest", "fee", "cash_misc"}:
                rate = resolve_rate(transaction.currency, transaction.trade_date)
                amount = cash_amount(transaction)
                ambiguous_cash_row = not cash_quantity_is_canonical(transaction)
                if ambiguous_cash_row:
                    inconsistent_cash.append(
                        {
                            "ticker": ticker,
                            "date": transaction.trade_date.isoformat(),
                            "action": action,
                            # nosemgrep: gerarai-money-none-to-zero -- columna NOT NULL (default 0): el `or 0` no convierte ningun None real
                            "quantity": float(transaction.quantity or 0),
                            "amount": _money(amount),
                            "currency": transaction.currency,
                        }
                    )
                # Fila ambigua: importes None + revision manual; nunca un
                # importe aceptado en silencio.
                misc_rows.append(
                    {
                        "date": transaction.trade_date.isoformat(),
                        "ticker": ticker,
                        "type": action,
                        "amount_native": None if ambiguous_cash_row else _money(amount),
                        "amount_base": None if (ambiguous_cash_row or rate is None) else _money(amount * rate),
                        "currency": transaction.currency,
                        "ambiguous": ambiguous_cash_row,
                        "manual_review": ambiguous_cash_row,
                    }
                )
                continue

            if action in SELL_ACTIONS or action in BUY_ACTIONS:
                # Accumulate for FIFO pass; done below in chronological order.
                continue
            if action not in _known_non_taxable:
                unclassified_rows.append({
                    "date": transaction.trade_date.isoformat(),
                    "ticker": ticker,
                    "action": action or None,
                    "currency": transaction.currency,
                    "reason": "accion no clasificada por el motor fiscal",
                })

        # Second pass: FIFO realized gains/losses per company, with the
        # wash-sale rule of its declared listing. Lots are rebuilt from the FULL
        # transaction history so cost basis and deferred losses stay correct
        # across fiscal years; only sales inside [start, end] enter the
        # report (a prior-year sale must never leak into this year's totals).
        #
        # Documented procedure (Manual Renta 2025, cap. 11, apdo. E):
        # - Backward: prior-window buys block only for the shares still held
        #   at sale time, proportionally as min(remanente, comprado previo),
        #   absorbed FIFO onto the oldest surviving in-window lots. Single
        #   prior buy op with zero holdings at the window start is the initial
        #   purchase, not a repurchase → no limitation.
        # - Forward: posterior-window buys are also taken into account and
        #   block proportionally up to the posterior buy quantity (the Manual
        #   gives no explicit posterior prorrata: documented interpretation).
        # - A partial repurchase blocks the loss proportionally.
        # - When a sale's forward window extends beyond the latest available
        #   transaction, the unblocked remainder is reported as provisionally
        #   computable and flagged (wash_sale_window_open).
        # The FIFO pass only needs buy/sell legs, which always carry a company;
        # an INNER JOIN here is correct and keeps unattributed cash out of the
        # lot rebuild (it is handled and reported in the first pass).
        tx_rows = db.execute(
            select(Transaction, Company)
            .join(Company, Transaction.company_id == Company.id)
            .order_by(Transaction.trade_date, Transaction.id)
        ).all()
        # Orden FIFO dentro del mismo día: hora de ejecución si el ledger la
        # trae (raw_payload.dateTime); sin hora, las compras van antes que las
        # ventas. El id solo refleja el orden de importación: ordenar por él
        # casaba ventas contra lotes aún vacíos (coste 0, ganancia inventada).
        tx_rows = sorted(tx_rows, key=lambda row: _fifo_sort_key(row[0]))

        fifo_duplicate_ids, fifo_duplicates = find_duplicate_movements(tx_rows)
        for item in fifo_duplicates:
            # Una copia de un ejercicio anterior también cambia el coste de
            # este (su lote no entra en el FIFO): se señala igualmente.
            if item not in duplicate_movements and item["date"] <= end.isoformat():
                duplicate_movements.append(item)
        duplicate_movements.sort(key=lambda r: (r["date"], r["ticker"], r["action"]))
        # El libro de divisas reutiliza tx_rows: la copia tampoco entra ahí.
        tx_rows = [row for row in tx_rows if row[0].id not in fifo_duplicate_ids]

        events_by_ticker: dict[str, list] = {}
        company_id_by_ticker: dict[str, int] = {}
        exchange_by_ticker: dict[str, str] = {}
        for transaction, company in tx_rows:
            if transaction.id in fifo_duplicate_ids:
                continue
            events_by_ticker.setdefault(company.ticker, []).append(transaction)
            company_id_by_ticker[company.ticker] = company.id
            exchange_by_ticker[company.ticker] = company.exchange

        zero_cost_buys = zero_cost_buys_for_review(events_by_ticker, start, end)

        # Splits registrados pero no aplicados: las patas pre-split no están
        # reescaladas y una venta post-split consumiría lotes con coste
        # erróneo en silencio. Se marcan para revisión (ver
        # flag_pending_split_sales), nunca se declara la cifra tal cual.
        pending_splits_by_company: dict[int, list[date]] = {}
        if company_id_by_ticker:
            for action_row in db.scalars(
                select(CorporateAction).where(
                    CorporateAction.company_id.in_(
                        sorted(set(company_id_by_ticker.values()))
                    ),
                    CorporateAction.action_type.in_(("split", "reverse_split")),
                    CorporateAction.applied.is_(False),
                    *tenant_filters(db, CorporateAction),
                )
            ):
                pending_splits_by_company.setdefault(
                    action_row.company_id, []
                ).append(action_row.effective_date)

        realized_by_company = {}
        for ticker, events in events_by_ticker.items():
            rule = declared_repurchase_rule(exchange_by_ticker.get(ticker))
            # Otra empresa no acredita el cierre de la observación de este valor.
            last_data_date = max(
                (tx.trade_date for tx in events if is_wash_sale_observation(tx.action, tx.quantity)),
                default=start,
            )
            window, year_sales = replay_classified_sales(
                events, resolve_rate, start, end, rule=rule, last_data_date=last_data_date,
            )
            # Venta posterior (o del mismo dia) a una compra anulada: el lote que
            # la cubria pudo ser el anulado, asi que el coste no es fiable. No se
            # recalcula: se marca para revision manual.
            flag_cancelled_lot_sales(events, year_sales)
            company_id = company_id_by_ticker.get(ticker)
            flag_pending_split_sales(
                events,
                year_sales,
                pending_splits_by_company.get(company_id, [])
                if company_id is not None
                else [],
            )

            # Aggregate the bucket only after the full event loop so that
            # forward-window repurchases (which can postdate the sale) are
            # reflected in the blocked amounts.
            if not year_sales:
                continue
            bucket = realized_by_company.setdefault(
                ticker,
                {
                    "ticker": ticker,
                    "asset_kind": _asset_kind(year_sales[0]["transaction"]),
                    "currency": year_sales[0]["transaction"].currency,
                    "proceeds_native": Decimal("0"),
                    "cost_native": Decimal("0"),
                    "gain_native": Decimal("0"),
                    "gain_base": Decimal("0"),
                    "blocked_loss_native": Decimal("0"),
                    "blocked_loss_base": Decimal("0"),
                    "missing_fx": False,
                    "wash_sale_window_open": False,
                    "wash_sale_rule": rule,
                    "wash_sale_pending_classification": False,
                    "sale_count": 0,
                    "over_sell_count": 0,
                    "over_sell": False,
                    "cost_unknown": False,
                    "cancelled_lot": False,
                    "mixed_currency": False,
                    "pending_split": False,
                    "currencies": set(),
                    "sales": [],
                },
            )
            for entry in year_sales:
                transaction = entry["transaction"]
                bucket["currencies"].add(_currency_unit_label(transaction.currency))
                if entry.get("mixed_currency"):
                    bucket["mixed_currency"] = True
                sale = entry["sale"]
                blocked_native = (
                    sale["blocked_qty"] * sale["loss_per_share"]
                    if sale is not None
                    else Decimal("0")
                )
                computable_native = entry["gain_native"] + blocked_native
                window_open = bool(
                    sale is not None
                    and sale["qty_unblocked"] > 0
                    and sale["date"] + window > last_data_date
                )
                gain_base_raw = entry["gain_base_raw"]
                if gain_base_raw is not None and (
                    sale is None or sale["loss_per_share_base"] is not None
                ):
                    blocked_base = (
                        sale["blocked_qty"] * sale["loss_per_share_base"]
                        if sale is not None
                        else Decimal("0")
                    )
                    computable_base = gain_base_raw + blocked_base
                else:
                    computable_base = None
                    blocked_base = None
                bucket["proceeds_native"] += entry["proceeds_native"]
                bucket["cost_native"] += entry["cost_native"]
                bucket["gain_native"] += computable_native
                bucket["blocked_loss_native"] += blocked_native
                sale_cost_unknown = bool(entry.get("cost_unknown"))
                if computable_base is not None:
                    bucket["gain_base"] += computable_base
                    bucket["blocked_loss_base"] += blocked_base
                elif not (sale_cost_unknown or entry.get("mixed_currency")) or entry["proceeds_base"] is None:
                    # Sin base por falta de tipo de cambio. Un coste
                    # desconocido por un diferido de venta descubierta no es
                    # un problema de FX y lleva su propia marca.
                    bucket["missing_fx"] = True
                if sale_cost_unknown:
                    bucket["cost_unknown"] = True
                if entry.get("cancelled_lot"):
                    bucket["cancelled_lot"] = True
                if entry.get("pending_split"):
                    bucket["pending_split"] = True
                pending_classification = bool(entry.get("wash_sale_pending_classification"))
                bucket["wash_sale_pending_classification"] |= pending_classification
                bucket["wash_sale_window_open"] = bucket["wash_sale_window_open"] or window_open
                bucket["sale_count"] += 1
                if entry["over_sell"]:
                    bucket["over_sell"] = True
                    bucket["over_sell_count"] += 1
                # Venta sin compras que la cubran: el exceso se valoro a
                # coste cero, asi que la base de adquisicion de la venta (y
                # por tanto su resultado) NO se conoce. N/D en coste y
                # ganancia; la transmision si es un dato observado y se
                # conserva (misma regla que los totales: nunca una cifra
                # parcial con pinta de exacta).
                sale_over_sell = bool(entry["over_sell"])
                # Mismo N/D si el lote vendido arrastra la pérdida diferida
                # de una venta descubierta (coste inventado heredado).
                sale_cancelled_lot = bool(entry.get("cancelled_lot"))
                sale_mixed_currency = bool(entry.get("mixed_currency"))
                # Mismo N/D con un split pendiente sin aplicar: el coste
                # FIFO puede estar en términos pre-split.
                sale_pending_split = bool(entry.get("pending_split"))
                nd = (
                    sale_over_sell or sale_cost_unknown or sale_cancelled_lot
                    or sale_mixed_currency or sale_pending_split or pending_classification
                )
                bucket["sales"].append(
                    {
                        "date": transaction.trade_date.isoformat(),
                        "quantity": float(transaction.quantity),
                        "proceeds_native": _money(entry["proceeds_native"]),
                        "cost_native": None if nd else _money(entry["cost_native"]),
                        "proceeds_base": _money(entry["proceeds_base"]),
                        "cost_base": None if nd else _money(entry["cost_base"]),
                        "gain_native": None if nd else _money(computable_native),
                        "gain_base": (
                            None
                            if nd or computable_base is None
                            else _money(computable_base)
                        ),
                        "raw_gain_native": None if nd else _money(entry["gain_native"]),
                        "blocked_loss_native": None if pending_classification else _money(blocked_native),
                        "blocked_loss_base": None if pending_classification else _money(blocked_base),
                        "wash_sale_blocked": None if pending_classification else (
                            blocked_native > 0 or (blocked_base is not None and blocked_base > 0)
                        ),
                        "wash_sale_rule": rule,
                        "wash_sale_pending_classification": pending_classification,
                        "wash_sale_window_open": window_open,
                        "over_sell": sale_over_sell,
                        "over_sell_quantity": float(entry["over_sell_quantity"]),
                        "cost_unknown": sale_cost_unknown,
                        "cancelled_lot": sale_cancelled_lot,
                        "mixed_currency": sale_mixed_currency,
                        "pending_split": sale_pending_split,
                        "manual_review": (
                            sale_cancelled_lot or sale_mixed_currency
                            or sale_pending_split or pending_classification
                        ),
                        "warning": (
                            "over_sell: sold more shares than the recorded lots; "
                            "gain not computed (cost unknown), verify the ledger"
                            if sale_over_sell
                            else (
                                "mixed_currency: the sale, acquisition cost or deferred loss "
                                "use different monetary units; cost and gain not "
                                "computed, review manually"
                                if sale_mixed_currency
                                else (
                                "cancelled_lot: the broker cancelled a purchase dated on or "
                                "before this sale, so the lot it consumed may be void; "
                                "cost not recomputed, review manually"
                                if sale_cancelled_lot
                                else (
                                    "pending_split: a split/reverse split is "
                                    "registered but not applied, so FIFO cost may "
                                    "be in pre-split terms; apply it in Corporate "
                                    "actions before declaring this sale"
                                    if sale_pending_split
                                    else (
                                        "cost_unknown: the lot sold carries a loss deferred "
                                        "from an over_sell sale; acquisition cost unknown"
                                        if sale_cost_unknown
                                        else None
                                    )
                                )
                                )
                            )
                        ),
                    }
                )

        dividends = []
        for bucket in dividends_by_company.values():
            mixed_cash = len(bucket.get("currencies") or set()) > 1
            dividends.append(
                {
                    "ticker": bucket["ticker"],
                    # Sin divisa única no hay importe nativo que etiquetar:
                    # N/D en nativo; la base EUR (convertida fila a fila)
                    # sigue siendo válida.
                    "currency": None if mixed_cash else bucket["currency"],
                    "currencies": sorted(bucket.get("currencies") or set()),
                    "mixed_currencies": mixed_cash,
                    "dividends_native": None if mixed_cash else _money(bucket["dividends_native"]),
                    "dividends_base": None if (bucket["missing_fx"] or bucket["ambiguous_cash"]) else _money(bucket["dividends_base"]),
                    "withholding_native": None if mixed_cash else _money(bucket["withholding_native"]),
                    "withholding_base": None if (bucket["missing_fx"] or bucket["ambiguous_cash"]) else _money(bucket["withholding_base"]),
                    "missing_fx": bucket["missing_fx"],
                    "ambiguous_cash": bucket["ambiguous_cash"],
                    "unattributed": bucket.get("unattributed", False),
                    "payments": bucket["payments"],
                    "special_payments": bucket["special_payments"],
                }
            )

        realized = []
        for bucket in realized_by_company.values():
            pending_classification = bucket["wash_sale_pending_classification"]
            mixed_sales = len(bucket.get("currencies") or set()) > 1
            realized.append(
                {
                    "ticker": bucket["ticker"],
                    "asset_kind": bucket.get("asset_kind", "desconocido"),
                    "currency": None if mixed_sales else bucket["currency"],
                    "currencies": sorted(bucket.get("currencies") or set()),
                    "mixed_currencies": mixed_sales or bucket["mixed_currency"],
                    "proceeds_native": None if mixed_sales else _money(bucket["proceeds_native"]),
                    # Con alguna venta descubierta, el coste y el resultado
                    # del ticker mezclan una base desconocida (el exceso se
                    # valoro a coste cero): N/D, nunca la suma parcial. La
                    # transmision si es un dato observado y se conserva.
                    "cost_native": None if mixed_sales or bucket["over_sell"] or bucket["cost_unknown"] or bucket["mixed_currency"] or bucket["pending_split"] or pending_classification else _money(bucket["cost_native"]),
                    "gain_native": None if mixed_sales or bucket["over_sell"] or bucket["cost_unknown"] or bucket["mixed_currency"] or bucket["pending_split"] or pending_classification else _money(bucket["gain_native"]),
                    "gain_base": (
                        None
                        if bucket["missing_fx"] or bucket["over_sell"] or bucket["cost_unknown"] or bucket["mixed_currency"] or bucket["pending_split"] or pending_classification
                        else _money(bucket["gain_base"])
                    ),
                    "blocked_loss_native": None if mixed_sales or pending_classification else _money(bucket["blocked_loss_native"]),
                    "blocked_loss_base": None if bucket["missing_fx"] or pending_classification else _money(bucket["blocked_loss_base"]),
                    "wash_sale_rule": bucket["wash_sale_rule"],
                    "wash_sale_pending_classification": pending_classification,
                    "wash_sale_window_open": bucket["wash_sale_window_open"],
                    "missing_fx": bucket["missing_fx"],
                    "sale_count": bucket["sale_count"],
                    "over_sell": bucket["over_sell"],
                    "over_sell_count": bucket["over_sell_count"],
                    "cost_unknown": bucket["cost_unknown"],
                    "cancelled_lot": bucket["cancelled_lot"],
                    "mixed_currency": bucket["mixed_currency"],
                    "pending_split": bucket["pending_split"],
                    "sales": bucket["sales"],
                }
            )

        # Intereses cobrados (casilla 0027): rendimiento del capital mobiliario
        # del ahorro. None si alguno no tiene importe en EUR.
        interest_block = build_interest(misc_rows, fiscal_year)
        interest_received: Decimal | None = (
            None if interest_block["incomplete"]
            # nosemgrep: gerarai-money-none-to-zero -- con incomplete False el importe siempre está calculado
            else Decimal(str(interest_block["received"]["amount_base"] or 0))
        )
        dividend_ambiguous = any(b["ambiguous_cash"] for b in dividends)
        dividend_incomplete = any(b["missing_fx"] for b in dividends) or dividend_ambiguous
        realized_incomplete = any(
            b["missing_fx"] or b.get("mixed_currency") for b in realized
        )
        incomplete_fx = dividend_incomplete or realized_incomplete
        # Ventas sin compras que las cubran: el remanente se valora a coste
        # cero, así que la plusvalía total no es fiable. None, nunca una
        # cifra parcial con pinta de exacta (misma regla que los demás totales).
        pending_repurchase_classification = sorted(
            b["ticker"] for b in realized if b["wash_sale_pending_classification"]
        )
        realized_unreliable = realized_incomplete or bool(pending_repurchase_classification) or any(
            b.get("over_sell") or b.get("cost_unknown") or b.get("cancelled_lot")
            or b.get("mixed_currency") or b.get("pending_split") for b in realized
        )

        total_dividends = sum(
            # nosemgrep: gerarai-money-none-to-zero -- los totales se publican como None si algun componente es incompleto o hay over_sell (realized_unreliable/dividend_incomplete)
            (Decimal(str(b["dividends_base"] or 0)) for b in dividends), Decimal("0")
        )
        total_withholding = sum(
            # nosemgrep: gerarai-money-none-to-zero -- los totales se publican como None si algun componente es incompleto o hay over_sell (realized_unreliable/dividend_incomplete)
            (Decimal(str(b["withholding_base"] or 0)) for b in dividends), Decimal("0")
        )
        total_gain = sum(
            # nosemgrep: gerarai-money-none-to-zero -- los totales se publican como None si algun componente es incompleto o hay over_sell (realized_unreliable/dividend_incomplete)
            (Decimal(str(b["gain_base"] or 0)) for b in realized), Decimal("0")
        )
        total_blocked = sum(
            # nosemgrep: gerarai-money-none-to-zero -- los totales se publican como None si algun componente es incompleto o hay over_sell (realized_unreliable/dividend_incomplete)
            (Decimal(str(b["blocked_loss_base"] or 0)) for b in realized), Decimal("0")
        )

        currency_ledger = self._currency_ledger(
            db, tx_rows, resolve_rate, base_currency, start, end, fx_conversions, fx_opening_complete,
            income_by_analogy=fx_income_by_analogy,
        )

        rules = {b["wash_sale_rule"] for b in realized}
        summary_rule = (
            rules.pop() if len(rules) == 1 else "es-irpf-by-listing" if rules else None
        )
        summary = {
            "fiscal_year": fiscal_year,
            "base_currency": base_currency,
            # Totals stay None when any component could not be converted:
            # a partial total would look authoritative and be wrong.
            "total_dividends_base": None if dividend_incomplete else _money(total_dividends),
            "total_withholding_base": None if dividend_incomplete else _money(total_withholding),
            "total_realized_gain_base": None if realized_unreliable else _money(total_gain),
            "total_blocked_loss_base": None if realized_incomplete or pending_repurchase_classification else _money(total_blocked),
            "wash_sale_rule": summary_rule,
            "wash_sale_criterion": WASH_SALE_CRITERION,
            "wash_sale_pending_classification": pending_repurchase_classification,
            "wash_sale_basis": WASH_SALE_BASIS,
            "fiscal_disclaimer": FISCAL_DISCLAIMER,
            "wash_sale_window_open": sorted(
                b["ticker"] for b in realized if b["wash_sale_window_open"]
            ),
            # Base del ahorro del ejercicio: art. 49.1 LIRPF, la pérdida
            # patrimonial solo compensa dividendos hasta el 25 %. Antes era la
            # suma directa (1.000 de dividendos y -10.000 de pérdidas daban
            # -9.000; la base real es 750 y el resto se arrastra).
            # El saldo de RCM son dividendos MÁS intereses cobrados (art. 25.2
            # y 46.b LIRPF), igual que en la compensación de pérdidas.
            "net_taxable_base": None if (incomplete_fx or dividend_ambiguous or realized_unreliable or interest_received is None) else _money(integrate_savings_base(total_dividends + interest_received, total_gain)),
            # Cobros, no empresas: dos dividendos de la misma empresa son 2
            # («Dividendos (nº)» en Impuestos). Retenciones y pagos especiales
            # (in lieu, devolución de capital) no son dividendos cobrados.
            "dividend_count": sum(
                1 for b in dividends for payment in b["payments"] if payment["type"] == "dividend"
            ),
            "unattributed_tickers": sorted(
                b["ticker"] for b in dividends if b.get("unattributed")
            ),
            # Subtotal diagnóstico: si un bloque no atribuido carece de FX o
            # lleva cash ambiguo sin resolver, la suma quedaria por debajo
            # sin avisar. None, nunca un parcial con pinta de exacto (misma
            # regla que los totales).
            "unattributed_dividends_base": (
                None
                if any(
                    b.get("unattributed") and (b["missing_fx"] or b["ambiguous_cash"])
                    for b in dividends
                )
                else _money(
                    sum(
                        (
                            # nosemgrep: gerarai-money-none-to-zero -- los totales se publican como None si algun componente es incompleto o hay over_sell (realized_unreliable/dividend_incomplete)
                            Decimal(str(b["dividends_base"] or 0))
                            for b in dividends
                            if b.get("unattributed")
                        ),
                        Decimal("0"),
                    )
                )
            ),
            "sell_count": sum(b["sale_count"] for b in realized),
            "over_sell": sorted(
                b["ticker"] for b in realized if b.get("over_sell")
            ),
            "cost_unknown": sorted(
                b["ticker"] for b in realized if b.get("cost_unknown")
            ),
            "cancelled_lot": sorted(
                b["ticker"] for b in realized if b.get("cancelled_lot")
            ),
            "pending_split": sorted(
                b["ticker"] for b in realized if b.get("pending_split")
            ),
            "method": FIFO_METHOD,
            "securities_fx_criterion": SECURITIES_FX_CRITERION,
            "currency_ledger_criterion": currency_ledger["criterion"],
            "currency_ledger_status": currency_ledger["status"],
            "currency_ledger_gain_base": currency_ledger["gain_base"],
            "currency_ledger_blocked_loss_base": currency_ledger.get("blocked_loss_base"),
            "currency_ledger_by_currency": currency_ledger.get("by_currency") or {},
            "currency_ledger_note": currency_ledger.get("analogy"),
            "currency_ledger_reason": currency_ledger["reason"],
            "incomplete_fx": incomplete_fx,
            "missing_fx": sorted(
                {b["ticker"] for b in dividends if b["missing_fx"]}
                | {b["ticker"] for b in realized if b["missing_fx"]}
            ),
            # Movimientos de caja con `quantity` fuera de {0, 1}: el importe
            # declarado sale de `price` (la convencion del ledger) pero la fila
            # es ambigua y se lista para revision en vez de declararse en
            # silencio. La creacion por API rechaza estas filas con un 400.
            "inconsistent_cash_rows": inconsistent_cash,
            # Filas de caja ambiguas (quantity fuera de {0,1}): bloquean los
            # agregados y las casillas afectadas hasta resolverse.
            "ambiguous_cash": sorted(
                b["ticker"] for b in dividends if b["ambiguous_cash"]
            ),
            "unclassified_rows": unclassified_rows,
            "mixed_currency": sorted(
                b["ticker"] for b in realized if b.get("mixed_currency")
            ),
            "duplicate_movements": duplicate_movements,
            "manual_review": dividend_ambiguous or bool(unclassified_rows)
            or bool(duplicate_movements) or bool(pending_repurchase_classification) or any(
                b.get("cancelled_lot") or b.get("mixed_currency")
                or b.get("pending_split") for b in realized
            ),
            # Compras a precio 0 (regalo, spin-off, acciones liberadas...): se
            # aceptan y entran al FIFO con coste 0 como siempre, pero se listan
            # para revisión. Solo aviso visible: no cambia ningún cálculo.
            "zero_cost_buys": zero_cost_buys,
        }

        data = {
            "summary": summary,
            "dividends": sorted(dividends, key=lambda d: d["ticker"]),
            "realized": sorted(realized, key=lambda d: d["ticker"]),
            "misc": sorted(misc_rows, key=lambda d: d["date"]),
        }
        if include_filing:
            data["filing"] = self._build_filing(db, fiscal_year, data, tme=tme)
        return data

    def _currency_ledger(
        self, db, tx_rows, resolve_rate, base_currency, start, end, fx_conversions, opening_complete,
        income_by_analogy: bool = False,
    ) -> dict:
        """Libro de divisas por divisa (DGT V2466-08, V0234-07, V0282-22).

        Conversiones: argumento explicito o tabla ``fx_conversions`` (Flex
        Trades CASH). Sin ellas, "no calculado". Flujos de divisa que el libro
        aun no modela (compras de valores, dividendos, intereses y comisiones
        en esa divisa) hacen el resultado ``incomplete``, no un numero.
        """
        if fx_conversions is None:
            stored = db.scalars(
                select(FxConversion)
                .where(FxConversion.trade_date <= end)
                .order_by(FxConversion.trade_date, FxConversion.id)
            ).all()
            raw = [
                (c.trade_date, c.disposed_currency, c.disposed_amount, c.acquired_currency, f"fx#{c.id}", c.acquired_amount, _fx_time(c))
                for c in stored
            ]
        else:
            raw = [(c.converted_on, "USD", c.amount, base_currency, c.ref, None, c.time) for c in fx_conversions]
            explicit_rates = {c.converted_on: c.ecb_rate for c in fx_conversions}
        if not raw:
            return compute_currency_ledger([], [], start, end)
        # Tabla BCE propia: las conversiones pueden ser posteriores a la ultima
        # operacion del ejercicio y la tabla del informe se corta ahi.
        _table = self.fx.fx_table(
            db,
            currencies={(r[1] or "").upper() for r in raw} | {(r[3] or "").upper() for r in raw},
            base_currency=base_currency,
            as_of_max=max(r[0] for r in raw),
        )

        def conv_rate(currency: str, as_of: date):
            return _rate_not_older_than(
                _table, quote_currency=currency, base_currency=base_currency,
                as_of=as_of, max_age_days=MAX_FX_AGE_DAYS,
            )

        by_currency: dict[str, list] = {}
        unsupported: list[str] = []
        bought_with_base: dict[str, list[CurrencyLot]] = {}
        for day, disposed, amount, acquired, ref, acquired_amount, when in raw:
            disposed = (disposed or "").upper()
            if disposed == base_currency:
                # Comprar divisa con EUR: entrada de lote cuyo valor de adquisicion
                # es el EUR pagado (art. 35 LIRPF, coste real). No es transmision
                # de divisa extranjera. Añadido propio, pendiente de Auditor 2.
                if acquired_amount is not None:
                    bought_with_base.setdefault((acquired or "").upper(), []).append(
                        CurrencyLot(day, Decimal(str(acquired_amount)), Decimal(str(amount)), f"cambio {ref}", when)
                    )
                continue
            if (acquired or "").upper() != base_currency:
                unsupported.append(f"{disposed}->{(acquired or '?').upper()} {day}")
                by_currency.setdefault(disposed, [])
                continue
            rate = (
                explicit_rates.get(day)
                if fx_conversions is not None
                else conv_rate(disposed, day)
            )
            by_currency.setdefault(disposed, []).append(Conversion(day, Decimal(str(amount)), rate, ref, when))
        results = []
        all_events = {}
        for transaction, company in tx_rows:
            if company is not None:
                all_events.setdefault(company.ticker, []).append(transaction)
        for currency, conversions in sorted(by_currency.items()):
            sales = []
            for events in all_events.values():
                if not any((t.currency or "").upper() == currency for t in events):
                    continue
                _, hist = replay_tax_fifo(events, resolve_rate, date.min, end)
                sales += [
                    {
                        "date": e["transaction"].trade_date,
                        "proceeds_native": e["proceeds_native"] / _minor_divisor(e["transaction"]),
                        "proceeds_base": e["proceeds_base"],
                        "ref": f"sale#{e['transaction'].id}",
                        "time": _execution_time(e["transaction"]),
                    }
                    for e in hist
                    if (e["transaction"].currency or "").upper() == currency
                ]
            outflows: list[Outflow] = []
            extra_lots: list[CurrencyLot] = []
            unmodeled: list[str] = []
            fund_like = 0
            for transaction, company in tx_rows:
                if (transaction.currency or "").upper() != currency:
                    continue
                action = (transaction.action or "").lower()
                day = transaction.trade_date
                # «GBp» entra en el libro de «GBP»: sus importes van en peniques.
                divisor = _minor_divisor(transaction)
                payload = transaction.raw_payload if isinstance(transaction.raw_payload, dict) else {}
                if (
                    str(payload.get("assetCategory") or "").upper() == "FUND"
                    or str(payload.get("subCategory") or "").upper() in {"ETF", "ETN"}
                ) and (action in BUY_ACTIONS or action in SELL_ACTIONS):
                    fund_like += 1
                if action in BUY_ACTIONS:
                    # V0282-22 / V0706-22: la compra (con su comision) consume divisa sin resultado.
                    outflows.append(
                        Outflow(day, (transaction.quantity * transaction.price + transaction.fees) / divisor, "compra", f"buy#{transaction.id}")
                    )
                elif action in SELL_ACTIONS:
                    continue  # entrada: ya esta en los lotes de ventas
                elif "fee" in action and "dividend" not in action:
                    outflows.append(Outflow(day, abs(cash_amount(transaction)) / divisor, "comision", f"fee#{transaction.id}"))
                elif "withholding" in action or "dividend" in action or "interest" in action:
                    if not income_by_analogy:
                        unmodeled.append(action)
                        continue
                    amount = (
                        -withholding_cost(transaction)
                        if "withholding" in action
                        else cash_amount(transaction)
                    ) / divisor
                    if amount > 0:
                        rate = resolve_rate(currency, day)
                        extra_lots.append(
                            CurrencyLot(day, amount, None if rate is None else amount * rate, f"{action}#{transaction.id}", _execution_time(transaction))
                        )
                    elif amount < 0:
                        outflows.append(Outflow(day, -amount, action, f"{action}#{transaction.id}"))
                else:
                    unmodeled.append(action or "?")
            data_through = max(
                [t.trade_date for t, _ in tx_rows] + [c.converted_on for c in conversions]
            )
            result = compute_currency_ledger(
                lots_from_sales(sales) + extra_lots + bought_with_base.get(currency, []), conversions, start, end,
                opening_complete=opening_complete, outflows=outflows, data_through=data_through,
            )
            notes = []
            if unmodeled:
                # Singular con un solo movimiento (antes «1 movimientos…»).
                notes.append(
                    f"1 movimiento en {currency} sin modelar (dividendos, intereses, retenciones u otros; "
                    "activar fx_income_by_analogy para tratarlos por analogia)"
                    if len(unmodeled) == 1
                    else f"{len(unmodeled)} movimientos en {currency} sin modelar (dividendos, intereses, retenciones u otros; "
                    "activar fx_income_by_analogy para tratarlos por analogia)"
                )
            if fund_like:
                notes.append(
                    f"1 operación con fondos/ETF en {currency} (V0775-21, diferencia imputada al reembolsar): fuera de alcance"
                    if fund_like == 1
                    else f"{fund_like} operaciones con fondos/ETF en {currency} (V0775-21, diferencia imputada al reembolsar): fuera de alcance"
                )
            if income_by_analogy and any(
                k in (t.action or "").lower() for t, _ in tx_rows for k in ("dividend", "interest", "withholding")
            ):
                result["analogy"] = ANALOGY_LABEL
                notes.append(f"dividendos/intereses como entradas: {ANALOGY_LABEL}")
            if unmodeled or fund_like:
                result["status"], result["gain_base"], result["blocked_loss_base"] = INCOMPLETE, None, None
            result["reason"] = "; ".join(filter(None, [result["reason"], *notes])) or None
            result["currency"] = currency
            for row in result["rows"]:
                row["currency"] = currency
            results.append(result)
        if unsupported:
            for r in results:
                r["status"], r["gain_base"] = INCOMPLETE, None
                r["reason"] = "; ".join(filter(None, [r["reason"], "cambios a otra divisa distinta de EUR no soportados: " + ", ".join(unsupported)]))
        if not results:
            return compute_currency_ledger([], [], start, end)
        worst = (
            COMPUTED
            if all(r["status"] == COMPUTED for r in results)
            else INCOMPLETE
        )
        # Igual que el resto de importes del informe, las cifras del libro de
        # divisas se publican en centimos (ROUND_HALF_UP): un float con diez
        # decimales de precision de calculo no es un dato fiscal y la UI lo
        # mostraba en crudo. ``unconverted`` son unidades de la propia divisa
        # y siguen la misma regla.
        def _ledger_money(value) -> float | None:
            return _money(Decimal(str(value))) if value is not None else None

        return {
            "criterion": CRITERION,
            "status": worst,
            "gain_base": (
                _money(sum(Decimal(str(r["gain_base"])) for r in results))
                if worst == COMPUTED else None
            ),
            "reason": "; ".join(dict.fromkeys(r["reason"] for r in results if r["reason"])) or None,
            "rows": [row for r in results for row in r["rows"]],
            # Por divisa: cada una con su estado, ganancia en EUR y divisa sin convertir
            # (en unidades de esa divisa). El total EUR (gain_base) va aparte y solo
            # existe si todas las divisas estan calculadas.
            "by_currency": {
                r["currency"]: {
                    "status": r["status"],
                    "gain_base": _ledger_money(r["gain_base"]),
                    "blocked_loss_base": _ledger_money(r["blocked_loss_base"]),
                    "unconverted": _ledger_money(r["unconverted"]),
                    "reason": r["reason"],
                }
                for r in results
            },
            "unconverted": {r["currency"]: _ledger_money(r["unconverted"]) for r in results},
            "blocked_loss_base": (
                _money(sum(Decimal(str(r["blocked_loss_base"])) for r in results))
                if worst == COMPUTED
                else None
            ),
            "analogy": next((r["analogy"] for r in results if r.get("analogy")), None),
            "sources": list(SOURCES),
        }

    def _build_filing(self, db: Session, fiscal_year: int, data: dict, tme: Decimal | None = None) -> dict:
        """Capa de declaracion IRPF (casillas Modelo 100 + doble imposicion).

        Deriva de los agregados del informe; nunca inventa cifras: si falta
        FX o el pais del emisor, el bloque afectado queda en None o en
        ``manual_review``. El pais de retencion se aproxima con
        ``Company.domicile_country`` y, cuando falta, con el prefijo del
        ``Company.isin`` (limitacion documentada en ``tax_irpf_filing``).
        """
        summary0 = data.get("summary") or {}
        if (summary0.get("base_currency") or "EUR") != "EUR":
            # Las casillas del Modelo 100 son importes en EUR: con la cartera
            # en otra divisa base no se publican cifras bajo rótulos IRPF.
            return {
                "available": False,
                "reason": (
                    "La cartera no usa EUR como divisa base: las casillas del "
                    "Modelo 100 y la deducción 0588 son importes en euros y "
                    "no se publican cifras en otra divisa. Cambia la divisa "
                    "base de la cartera a EUR para obtener la capa de "
                    "declaración."
                ),
            }
        tickers = {
            b["ticker"]
            for b in (data.get("dividends") or []) + (data.get("realized") or [])
            if not str(b.get("ticker", "")).startswith("UNATTRIBUTED:")
        }
        country_by_ticker: dict[str, str | None] = {}
        if tickers:
            for company in db.scalars(
                select(Company).where(Company.ticker.in_(sorted(tickers)))
            ):
                country_by_ticker[company.ticker] = _resolve_company_country(company)
        summary = data.get("summary") or {}
        # Saldos pendientes declarados (anexo C.3 de la última declaración):
        # fuente autoritativa para los saldos de ejercicios anteriores. Son
        # datos fiscales PERSONALES: se leen del tenant del portfolio activo
        # (Tenant.metadata["tax_prior_losses_pending"], JSON {"2022": 300.0}),
        # NUNCA de configuración global del proceso — en un despliegue
        # multiusuario una variable global filtraría los saldos de una
        # persona a las declaraciones de otra. Sin dato del tenant, los
        # saldos se derivan del libro y se etiquetan como estimación NO
        # trasladable a casillas (ver build_loss_compensation).
        declared_pending = None
        portfolio = self.fx.portfolio(db)
        tenant = (
            db.get(Tenant, portfolio.tenant_id)
            if portfolio is not None and portfolio.tenant_id is not None
            else None
        )
        raw_declared = (tenant.metadata_ or {}).get("tax_prior_losses_pending") if tenant else None
        if isinstance(raw_declared, dict):
            try:
                declared_pending = {
                    int(year): Decimal(str(amount))
                    for year, amount in raw_declared.items()
                    if Decimal(str(amount)) > 0
                }
            except (ValueError, TypeError, ArithmeticError):
                declared_pending = None
        # Si hay saldos declarados (incluido un anexo sin saldos), el libro
        # no sustituye esa fuente. Si no, solo se recalculan años con hechos
        # en el libro. Un año sin movimientos no realiza ganancias ni
        # absorbe pérdidas; el cálculo posterior usa distancias entre años.
        # Se conserva el alcance de 8 ejercicios para simular vencimientos.
        prior_year_nets = []
        active_years = []
        if declared_pending is None:
            first = fiscal_year - 2 * CARRYFORWARD_WINDOW_YEARS
            # PostgreSQL entrega EXTRACT como Decimal: date() exige un entero.
            year = extract("year", Transaction.trade_date).cast(Integer)
            active_years = db.scalars(
                select(year).distinct().where(Transaction.trade_date >= date(first, 1, 1),
                                              Transaction.trade_date < date(fiscal_year, 1, 1),
                                              *tenant_filters(db, Transaction)).order_by(year)
            ).all()
        for prior_year in active_years:
            prior_data = self.compute_report(db, prior_year, include_filing=False)
            prior_summary = prior_data["summary"]
            # Rendimientos del ahorro del ejercicio previo (dividendos +
            # intereses): fijan el 25 % que ya absorbió saldos negativos.
            prior_interest = build_interest(prior_data.get("misc") or [], prior_year)
            prior_rcm = None
            if prior_summary.get("total_dividends_base") is not None and not prior_interest["incomplete"]:
                prior_rcm = Decimal(str(prior_summary["total_dividends_base"])) + Decimal(
                    # nosemgrep: gerarai-money-none-to-zero -- solo se suma con interest["incomplete"] False; un interes sin convertir marca incomplete y rcm_net_base queda None
                    str(prior_interest["received"]["amount_base"] or 0)
                )
            prior_year_nets.append({
                "year": prior_year,
                "net_gyp_base": prior_summary.get("total_realized_gain_base"),
                "net_rcm_base": prior_rcm,
                "incomplete": prior_summary.get("incomplete_fx", False),
            })
        interest = build_interest(data.get("misc") or [], fiscal_year)
        # Saldo neto de rendimientos del capital mobiliario del ahorro: los
        # dividendos MÁS los intereses cobrados (fija el 25 % de compensación).
        rcm_net_base: Decimal | None = None
        if summary.get("total_dividends_base") is not None and not interest["incomplete"]:
            rcm_net_base = Decimal(str(summary["total_dividends_base"])) + Decimal(
                # nosemgrep: gerarai-money-none-to-zero -- solo se suma con interest["incomplete"] False; un interes sin convertir marca incomplete y rcm_net_base queda None
                str(interest["received"]["amount_base"] or 0)
            )
        return {
            "available": True,
            "tme_percent_manual": float(tme * 100) if tme is not None else None,
            "intereses": interest,
            "casillas": build_casillas(
                data.get("dividends") or [], data.get("realized") or [], fiscal_year
            ),
            "double_taxation": build_double_taxation(
                data.get("dividends") or [],
                country_by_ticker,
                fiscal_year,
                tme=tme,
            ),
            "loss_compensation": build_loss_compensation(
                prior_year_nets,
                None if summary.get("total_realized_gain_base") is None
                else Decimal(str(summary["total_realized_gain_base"])),
                rcm_net_base,
                fiscal_year,
                declared_pending=declared_pending,
            ),
        }

    def get_report(
        self, db: Session, fiscal_year: int, tme: Decimal | None = None,
        *, compute_if_missing: bool = False,
    ) -> dict:
        """Informe de un ejercicio. SOLO LECTURA: nunca escribe ni recalcula.

        BCF-10: un GET no debe disparar el cálculo fiscal. Antes, sin
        informe persistido se calculaba en memoria en cada lectura y, con
        informe persistido, la capa de declaración se reconstruía al leer,
        recalculando hasta 8 ejercicios anteriores para la compensación
        de pérdidas. Ahora el cálculo vive solo en la acción explícita
        ``regenerate_report`` (POST, idempotente: actualiza la misma fila),
        que persiste también la capa de declaración; este método devuelve
        lo guardado con su ``generated_at`` o, si nunca se generó, el
        estado ``not_generated`` sin cifras inventadas.

        Excepciones explícitas, nunca un GET de página: la vista previa
        con TME manual (POST, ``tme`` no nulo) y las descargas que el
        usuario pide pulsando un botón (``compute_if_missing=True``, p.
        ej. el pack para asesoría) calculan en memoria sin persistir.
        """
        report = db.scalar(
            select(TaxReport).where(
                TaxReport.fiscal_year == fiscal_year
            ).order_by(TaxReport.updated_at.desc())
        )
        if report is not None:
            stored_summary = dict(report.summary or {})
            filing_snapshot = stored_summary.pop(FILING_SNAPSHOT_KEY, None)
            data = {
                "summary": sanitize_summary_over_sells(stored_summary, report.realized),
                "dividends": report.dividends,
                "realized": sanitize_realized_over_sells(report.realized),
                "misc": report.misc,
                "generated_at": report.generated_at.isoformat() if report.generated_at else None,
                "persisted": True,
                "state": "generated",
            }
            if tme is not None:
                # Vista previa explícita (POST) con TME manual: se calcula
                # con ese tipo y no se guarda nada.
                data["filing"] = self._build_filing(db, fiscal_year, data, tme=tme)
            elif isinstance(filing_snapshot, dict):
                # Capa persistida al regenerar: el GET no recalcula nada.
                data["filing"] = _json_snapshot(filing_snapshot)
            else:
                # Informe guardado antes de persistir la capa: no se
                # recalcula en un GET; se declara no disponible y el
                # versionado de abajo lo marca desactualizado para que la
                # UI ofrezca «Regenerar».
                data["filing"] = {
                    "available": False,
                    "needs_regeneration": True,
                    "reason": (
                        "La capa de declaración de este informe guardado aún "
                        "no está calculada. Pulsa «Regenerar» para calcularla "
                        "y guardarla."
                    ),
                }
            # Huella guardada vs datos actuales: si el usuario añadió, editó o
            # borró una operación/caja/dividendo, el informe sigue guardado
            # (no se borra ni se reescribe en un GET) pero deja de presentarse
            # como actual.
            data["versioning"] = report_versioning(
                data["summary"],
                persisted=True,
                stored_fingerprint=report.data_fingerprint,
                current_fingerprint=data_fingerprint(db, fiscal_year),
            )
            if tme is None and not isinstance(filing_snapshot, dict):
                data["versioning"]["outdated"].append({
                    "marker": "filing_snapshot",
                    "stored": None,
                    "current": "persisted",
                    "reason": "criterio_no_registrado",
                })
                data["versioning"]["stale"] = True
                data["versioning"]["regenerate_recommended"] = True
            return data
        if tme is None and not compute_if_missing:
            # Sin informe guardado y sin acción explícita: estado y fecha
            # (ninguna), sin recalcular el ejercicio ni los anteriores.
            return {
                "summary": None,
                "dividends": None,
                "realized": None,
                "misc": None,
                "filing": {
                    "available": False,
                    "needs_regeneration": True,
                    "reason": (
                        "El informe de este ejercicio aún no se ha generado. "
                        "Pulsa «Regenerar» para calcularlo y guardarlo."
                    ),
                },
                "generated_at": None,
                "persisted": False,
                "state": "not_generated",
                "versioning": {
                    "persisted": False,
                    "stale": False,
                    "regenerate_recommended": True,
                    "outdated": [],
                },
            }
        data = self.compute_report(db, fiscal_year, tme=tme)
        data["generated_at"] = None
        data["persisted"] = False
        data["state"] = "computed_on_demand"
        data["versioning"] = report_versioning(data["summary"], persisted=False)
        return data

    def regenerate_report(
        self, db: Session, fiscal_year: int, fx_opening_complete: bool = False,
        fx_income_by_analogy: bool = False,
    ) -> dict:
        """Recalcula y PERSISTE el informe del ejercicio (camino POST)."""
        data = self.compute_report(
            db, fiscal_year, fx_opening_complete=fx_opening_complete,
            fx_income_by_analogy=fx_income_by_analogy,
        )
        # Se calcula tras el informe para que cubra exactamente los datos con
        # los que se han producido las cifras. Si algo cambia después, el GET
        # comparará esta huella con la actual y marcará stale.
        fingerprint = data_fingerprint(db, fiscal_year)
        portfolio = self.fx.ensure_portfolio(db)
        report = db.scalar(
            select(TaxReport).where(TaxReport.fiscal_year == fiscal_year)
        )
        if report is None:
            report = TaxReport(
                portfolio_id=portfolio.id if portfolio else None,
                fiscal_year=fiscal_year,
                base_currency=data["summary"]["base_currency"],
            )
            db.add(report)
        report.base_currency = data["summary"]["base_currency"]
        # La capa de declaración se persiste con el informe (clave
        # reservada del JSON summary): es el único momento en que se
        # calcula, y el GET posterior la lee sin recalcular ejercicios
        # anteriores (BCF-10). La respuesta sigue llevando el summary
        # limpio, sin la clave reservada.
        report.summary = {
            **data["summary"],
            FILING_SNAPSHOT_KEY: _json_snapshot(data.get("filing") or {}),
        }
        report.dividends = data["dividends"]
        report.realized = data["realized"]
        report.misc = data["misc"]
        report.data_fingerprint = fingerprint
        report.generated_at = datetime.now(UTC)
        db.commit()
        db.refresh(report)
        data["generated_at"] = report.generated_at.isoformat()
        data["persisted"] = True
        data["state"] = "generated"
        data["versioning"] = report_versioning(
            data["summary"],
            persisted=True,
            stored_fingerprint=report.data_fingerprint,
            current_fingerprint=fingerprint,
        )
        return data



def build_tax_summary_rows(db: Session, fiscal_year: int | None = None) -> list[dict]:
    """Position-derived holdings summary used by the tax page.

    ``fiscal_year`` queda reservado para scoping por ano (ventas del ejercicio);
    las posiciones actuales no dependen del ano, asi que es opcional - la ruta
    ``GET /api/taxes/holdings`` lo llama sin ano.
    """
    rows = db.execute(
        select(Position, Company).join(Company, Position.company_id == Company.id)
    ).all()
    # A3: precio de una operación sin cotización real -> plusvalía desconocida
    # (null), como en /portfolio/positions; nunca un 0 o una cifra que parece medida.
    quote_missing = trade_price_fallbacks(db, [position for position, _ in rows])
    result = []
    for position, company in rows:
        # Fuente unica P0: valor canonico como Cartera (derivable GBp/eur
        # con valor, suspendida N/D) y plusvalia que cuadra con el valor y
        # el coste mostrados cuando ambos existen.
        canonical = position_base_value(position)
        held = bool(position.valuation_hold_reason)
        # Una posición larga con coste no positivo no tiene una base fiable.
        # La tabla ya la muestra como N/D; la descarga recibe estas mismas
        # filas, por lo que no debe exportar el cero ni una plusvalía derivada.
        cost = position.cost_basis_base
        if cost is not None and position.quantity > 0 and cost <= 0:
            cost = None
        if cost is None or held or company.id in quote_missing or canonical is None:
            pnl = None
        else:
            pnl = float(canonical) - float(cost)
        # F240: las claves son las que lista /taxes (cost_basis, market_value,
        # unrealized_pnl, currency) - antes se devolvian cost_basis_base y
        # unrealized_pnl_base y toda la fila salia «-». None es «sin dato»
        # (la UI lo pinta NA): nunca 0 inventado desde un null.
        result.append(
            {
                "ticker": company.ticker,
                "quantity": float(position.quantity),
                "cost_basis": float(cost) if cost is not None else None,
                "market_value": float(canonical) if canonical is not None else None,
                "unrealized_pnl": pnl,
                "currency": position.base_currency,
                "as_of": position.as_of.isoformat(),
            }
        )
    return result