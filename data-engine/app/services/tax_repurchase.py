"""Scoped market classification for the Spanish IRPF repurchase windows."""
from decimal import Decimal

from dateutil.relativedelta import relativedelta

LISTED_REPURCHASE_RULE = "es-irpf-2m"
UNLISTED_REPURCHASE_RULE = "es-irpf-1y"
LISTED_REPURCHASE_WINDOW = relativedelta(months=2)
UNLISTED_REPURCHASE_WINDOW = relativedelta(years=1)

# Exact listing labels, not execution venue, country, currency or ticker suffix.
# Regulated Spanish exchanges: BME's market structure and CNMV register.
# Generic BME/SIBE labels do not identify regulated admission.
# US equities on covered venues: DGT V0778-25 and Decision (EU) 2017/2320.
# An alias names the declared listing. It is not independent admission proof.
_COVERED = frozenset({
    "BOLSA DE MADRID", "BOLSA DE BARCELONA", "BOLSA DE BILBAO",
    "BOLSA DE VALENCIA", "XMAD", "XBAR", "XBIL", "XVAL", "XMCE",
    "NASDAQ", "NASDAQ GLOBAL SELECT", "NASDAQ GLOBAL MARKET", "NASDAQ CAPITAL MARKET", "XNAS",
    "NYSE", "NEW YORK STOCK EXCHANGE", "XNYS", "NYSE ARCA", "ARCX", "NYSE AMERICAN", "XASE",
    "XETA", "XETRA REGULIERTER MARKT", "FRAA", "FRANKFURT REGULIERTER MARKT",
    "EURONEXT PARIS", "XPAR", "EURONEXT BRUSSELS", "XBRU", "EURONEXT AMSTERDAM", "XAMS",
})
# Explicit non-admission venues under the supplied listing. MAB / BME Growth
# are MTF segments (AEAT's IRPF filing manual names MAB as an example).
_NOT_COVERED = frozenset({
    "OTC", "OTC MARKETS", "OTCQX", "OTCQB", "PINK", "PINK SHEETS", "MAB",
    "BME GROWTH", "BME SCALEUP", "XETB", "XETS", "FRAB", "FRAS",
    "EURONEXT GROWTH", "EURONEXT ACCESS", "ALXP", "ALXB", "XMLI", "MLXB",
})


def declared_repurchase_rule(exchange: str | None) -> str | None:
    venue = " ".join((exchange or "").upper().split())
    if venue in _COVERED:
        return LISTED_REPURCHASE_RULE
    if venue in _NOT_COVERED:
        return UNLISTED_REPURCHASE_RULE
    return None


def repurchase_window(rule: str) -> relativedelta:
    if rule == LISTED_REPURCHASE_RULE:
        return LISTED_REPURCHASE_WINDOW
    if rule == UNLISTED_REPURCHASE_RULE:
        return UNLISTED_REPURCHASE_WINDOW
    raise ValueError("unknown repurchase rule")


def is_wash_sale_observation(action: str | None, quantity: Decimal | None) -> bool:
    """Same-value trade that provides a date for the observed ledger."""
    return (
        (action or "").strip().lower() in {"buy", "bot", "b", "sell", "sold"}
        and quantity is not None
        and quantity > 0
    )
