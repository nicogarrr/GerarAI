"""Serie canónica de cierre diario: una sola definición para todas las pantallas.

``market_prices`` guarda UNA fila por (company_id, date), pero la escriben
varios caminos con semánticas distintas:

- ``yfinance`` (market_close_sync / propicks): barra diaria OHLCV real, con
  ``adj_close`` ajustado por splits/dividendos. Es el CIERRE OFICIAL: la serie
  que ya consumen Movers, Mercado, watchlist y el cierre datado de la ficha
  (``market_change``).
- Spot (FMP ``/quote``, Finnhub ``/quote``, Yahoo intradía): foto de un momento
  cualquiera, sin ``adj_close``. Sirve como precio reciente cuando aún no hay
  barra, pero NO es un cierre oficial.

Reglas:
- Un spot no modifica ningún campo de una barra oficial, aunque sea de la
  misma sesión. La clave empresa/fecha no permite dos barras y guardar el
  spot con la etiqueta oficial mezcla el close con OHLCV y adj_close ajenos.
  La ficha tiene su cotización intradía por separado (``extended-quote``);
  Tesis puede devolver la observación etiquetada sin escribir la barra.
  Cartera se valora desde la fila persistida, no desde un spot descartado.
  Las barras legacy con un adj_close pero fuera de la serie canónica
  también quedan intactas; no se reclasifican ni se reparan aquí.
- Quien evalúa/muestra un precio declara su base: ``official_close`` o
  ``spot_quote`` (ver ``close_basis``), para que una diferencia válida entre
  series se lea como tal y no como contradicción.
"""

from __future__ import annotations

# Unica fuente que cuenta como cierre oficial: barras diarias reales (job
# market_close_sync). Finnhub/FMP/yahoo intradia son fotos spot de un momento
# cualquiera: comparar dos fotos daba variaciones distintas de las oficiales.
OFFICIAL_CLOSE_SOURCES = ("yfinance",)
# Mismos caracteres que str.strip() en Python, explícitos para que SQL pueda
# aplicar exactamente el mismo conjunto (trim/btrim sin argumento solo quitan espacios).
SOURCE_EDGE_WHITESPACE = (
    "\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def is_official_close_source(source: str | None) -> bool:
    label = (source or "").strip(SOURCE_EDGE_WHITESPACE)
    # Los identificadores de proveedor son ASCII, sin equivalencias de locale.
    return label.isascii() and label.lower() in OFFICIAL_CLOSE_SOURCES


def close_basis(source: str | None) -> str:
    """Base declarable de una fila de ``market_prices``.

    ``official_close`` solo para la barra diaria canónica; cualquier otra
    fuente (spot, seed, legacy sin fuente) es ``spot_quote``: un precio
    observado, no el cierre oficial de la sesión.
    """
    return "official_close" if is_official_close_source(source) else "spot_quote"


# Sufijos Yahoo de plaza no-US: un ticker ya calificado (SAN.MC, BHP.AX)
# declara su listado aunque exchange sea UNKNOWN y la divisa USD; pedirlo
# pelado a FMP/Finnhub gastaria cuota en un simbolo que no es el suyo.
# La clase US con punto (BRK.B, BF.A) no esta aqui: su sufijo es una letra
# de clase, no una plaza (salvo .L/.T, que si son Londres/Tokio).
NON_US_TICKER_SUFFIXES = frozenset({
    "MC", "L", "IL", "DE", "F", "PA", "AS", "BR", "LS", "MI", "SW", "VX",
    "TO", "V", "NE", "HK", "T", "AX", "NZ", "CO", "ST", "HE", "OL", "WA",
    "VI", "PR", "KS", "KQ", "TW", "TWO", "SI", "SA", "MX", "BA", "SN",
    "JO", "TA", "IS", "AT", "DU", "AD", "QA", "KW", "SR",
})


def bare_ticker_spot_allowed(ticker, exchange, currency) -> bool:
    """¿Puede pedirse el ticker pelado a FMP/Finnhub como foto spot?

    Solo los listados US: ambos proveedores resuelven el simbolo en bolsas
    americanas y para un emisor no-US devuelven el gemelo equivocado - otro
    emisor (ALM->Almonty) o el ADR en USD del mismo emisor (ASML) - y el
    precio se guardaba bajo la identidad y divisa del master. La alerta
    evaluaba esa otra serie (p. ej. 74 del ADR) mientras la ficha mostraba
    el cierre oficial del listado (25). Divisa no-USD => fuera. Bolsa US
    conocida (lista cerrada, nunca subcadenas: NASDAQ STOCKHOLM y NYSE
    EURONEXT no son EE. UU. aunque coticen en USD) => dentro. UNKNOWN con
    USD (o sin datos) => dentro, el caso mayoritario del universo US
    importado en bulk, salvo que el propio ticker lleve sufijo de plaza
    no-US. Una sola definicion para todos los escritores spot: la ruta de
    refresco ya la aplicaba y la ingesta FMP no, y por esa puerta entraba
    la serie incoherente con la ficha.
    """
    from app.services.trading_sessions import is_us_exchange_label

    exchange_label = str(exchange or "").strip().upper()
    currency_code = str(currency or "").strip().upper()
    if currency_code and currency_code != "USD":
        return False
    symbol = str(ticker or "").strip().upper()
    head, dot, suffix = symbol.rpartition(".")
    if dot and head and suffix in NON_US_TICKER_SUFFIXES:
        return False
    if is_us_exchange_label(exchange_label):
        return True
    return exchange_label in ("", "UNKNOWN")


def spot_symbol_matches(payload_symbol, ticker) -> bool:
    """El simbolo declarado por el proveedor es el pedido (BRK-B = BRK.B).

    Sin simbolo declarado no hay contradiccion que juzgar (mismo criterio
    que las filas de fundamentales FMP); con simbolo de otro listado la
    foto es de otro instrumento y no se atribuye a esta compania.
    """
    if payload_symbol is None or not str(payload_symbol).strip():
        return True

    def _norm(value) -> str:
        return "".join(
            char for char in str(value).upper() if char not in ".-/ "
        )

    return _norm(payload_symbol) == _norm(ticker)
