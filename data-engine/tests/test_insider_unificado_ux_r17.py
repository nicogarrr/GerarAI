"""Insider unificado (UX r17, quejas de Nicolás 2026-12-13, ASTS).

- Una compra partida en tramos (directo/entidad/cónyuge) en el mismo
  filing suma antes del umbral big_buy: Cisneros 2026-11-20 era
  21.250 + 21.250 + 1.064 acc. = $1.025.400,80 y ninguna línea sola
  superaba $1M, así que la señal no salía (solo se veía 2021).
- Deuda derivada (nota convertible Vodafone/ASTS): la Tabla II pone el
  principal en transactionShares y el precio agregado en
  transactionPricePerShare; multiplicarlos publicaba 625.000.000.000.000.
- Las señales son actualidad: compras de hace años no salen como noticia
  cuando la muestra trae operaciones recientes.
"""

from app.services import insider_service
from app.services.pdmr_monetary_quality import monetary_fields


def _buy(insider, cik, date, value, shares, accession="0001-26-000001", **extra):
    tx = {
        "ticker": "ASTS",
        "insider": insider,
        "insider_cik": cik,
        "role": "director",
        "officer_title": None,
        "type": "P",
        "acquired_disposed": "A",
        "shares": shares,
        "price": value / shares,
        "value": value,
        "date": date,
        "accession_number": accession,
    }
    tx.update(extra)
    return tx


def test_tranches_of_one_filing_aggregate_before_big_buy_threshold():
    price = 1_025_400.80 / 43_564
    txs = [
        _buy("CISNEROS", "0009", "2026-11-20", 21_250 * price, 21_250),
        _buy("CISNEROS", "0009", "2026-11-20", 21_250 * price, 21_250),
        _buy("CISNEROS", "0009", "2026-11-20", 1_064 * price, 1_064),
    ]
    big = [s for s in insider_service.detect_signals(txs) if s["signal"] == "big_buy"]
    assert len(big) == 1
    assert big[0]["tranches"] == 3
    assert abs(big[0]["value"] - 1_025_400.80) < 0.01
    assert big[0]["shares"] == 43_564


def test_derivative_note_is_not_a_share_buy_signal():
    note = _buy(
        "VODAFONE", "0008", "2024-01-16", 25_000_000.0, 25_000_000,
        is_derivative=True, security_title="Convertible Senior Notes",
    )
    note["price"] = 25_000_000.0
    assert insider_service.detect_signals([note]) == []


def test_monetary_fields_reads_aggregate_principal_not_product():
    fields = monetary_fields(
        "4", "acc-1", 25_000_000.0, 625_000_000_000_000.0,
        shares=25_000_000, is_derivative=True,
        security_title="Convertible Senior Notes",
    )
    assert fields == {"price": None, "value": 25_000_000.0, "aggregate_principal": True}


def test_monetary_fields_quarantines_implausible_amounts():
    fields = monetary_fields("4", "acc-2", 25_000_000.0, 625_000_000_000_000.0)
    assert fields["price"] is None and fields["value"] is None


def test_old_buys_do_not_signal_next_to_recent_activity():
    old = _buy("OLD", "0001", "2021-06-01", 2_000_000.0, 100_000, accession="old")
    recent_sale = _buy("NEW", "0002", "2026-11-20", 10_000.0, 500, accession="new")
    recent_sale["type"] = "S"
    recent_sale["acquired_disposed"] = "D"
    assert insider_service.detect_signals([old, recent_sale]) == []
