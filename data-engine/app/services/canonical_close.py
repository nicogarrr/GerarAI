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

El fallo que esto cierra: un escritor spot pisaba la barra oficial del mismo
día (close y source) conservando el ``adj_close`` oficial. La fila quedaba
mezclada —close spot, adjusted oficial, fuente spot—, la serie oficial perdía
esa fecha (la ficha fechaba el cierre anterior) y el motor de alertas, que
lee la última fila sin mirar la fuente, evaluaba la foto spot rotulándola
«cierre del {fecha}». Misma fecha, dos series, dos precios (ASTS: alerta
23,02 frente a research 59,71).

Reglas:
- Una foto spot puede refrescar el ``close`` de la barra oficial del mismo
  día (es el precio más reciente de esa sesión), pero nunca le cambia la
  identidad: ni ``source`` ni ``adj_close`` ni OHLC/unidad. Cambiar la fuente
  borraba la fecha de la serie canónica y dejaba la fila mezclada.
- Quien evalúa/muestra un precio declara su base: ``official_close`` o
  ``spot_quote`` (ver ``close_basis``), para que una diferencia válida entre
  series se lea como tal y no como contradicción.
"""

from __future__ import annotations

# Unica fuente que cuenta como cierre oficial: barras diarias reales (job
# market_close_sync). Finnhub/FMP/yahoo intradia son fotos spot de un momento
# cualquiera: comparar dos fotos daba variaciones distintas de las oficiales.
OFFICIAL_CLOSE_SOURCES = ("yfinance",)


def is_official_close_source(source: str | None) -> bool:
    return (source or "").strip().lower() in OFFICIAL_CLOSE_SOURCES


def close_basis(source: str | None) -> str:
    """Base declarable de una fila de ``market_prices``.

    ``official_close`` solo para la barra diaria canónica; cualquier otra
    fuente (spot, seed, legacy sin fuente) es ``spot_quote``: un precio
    observado, no el cierre oficial de la sesión.
    """
    return "official_close" if is_official_close_source(source) else "spot_quote"


def spot_preserves_official_identity(existing_source: str | None) -> bool:
    """¿La fila existente es la barra oficial cuya identidad hay que preservar?

    El escritor spot actualiza solo el ``close`` (en la unidad de la fila) y
    conserva ``source``/``adj_close``/OHLC: la fecha sigue en la serie
    canónica y alerta y ficha leen el mismo valor con la misma fecha.
    """
    return is_official_close_source(existing_source)
