"""A8 con etiquetas reales: Flex de IBKR (BM, IBIS, SBF, AEB) y «TSE» por sufijo.

Valores derivados a mano (horario de invierno desde el 25-oct-2026):
- BME cierra a las 17:30 de Madrid (CET = UTC+1) -> 16:30 UTC.
- Xetra 17:30 Berlín y Euronext 17:30 París -> 16:30 UTC.
- TSX cierra a las 16:00 de Toronto (EDT = UTC-4 hasta el 1-nov-2026) -> 20:00 UTC.
"""

from datetime import UTC, date, datetime

import pytest

from app.services.price_freshness import close_is_stale, session_close_at

THU = date(2026, 10, 29)
# Viernes 30-oct a las 09:00 Madrid (08:00 UTC), antes de la apertura europea.
FRI_MORNING = datetime(2026, 10, 30, 8, 0, tzinfo=UTC)


@pytest.mark.parametrize("label", ["BM", "IBIS", "IBIS2", "SBF", "AEB", "ENEXT.BE", "LSEETF"])
def test_ibkr_flex_venue_codes_have_a_session_close(label):
    assert session_close_at(THU, label) is not None
    # El cierre del jueves sigue vigente el viernes antes de abrir.
    assert close_is_stale(THU, label, 1, now=FRI_MORNING) is False


def test_bm_close_instant_derived_by_hand():
    assert session_close_at(THU, "BM") == datetime(2026, 10, 29, 16, 30, tzinfo=UTC)


def test_tse_with_toronto_suffix_uses_tsx_close():
    # «TSE» es Toronto en la Flex de IBKR: RY.TO cierra a las 20:00 UTC.
    assert session_close_at(THU, "TSE", "RY.TO") == datetime(2026, 10, 29, 20, 0, tzinfo=UTC)
    assert close_is_stale(THU, "TSE", 1, now=FRI_MORNING, ticker="RY.TO") is False
    assert (
        close_is_stale(THU, "TSE", 1, now=datetime(2026, 10, 30, 20, 0, tzinfo=UTC), ticker="RY.TO") is True
    )


def test_tse_without_suffix_stays_unknown():
    # «TSE» sin sufijo es ambiguo (Tokio o Toronto): regla de días naturales.
    assert session_close_at(THU, "TSE", "RY") is None
    assert session_close_at(THU, "TSE", None) is None


def test_tokyo_close_is_1530_jst_by_suffix_or_label():
    # 15:30 JST (UTC+9, sin horario de verano) = 06:30 UTC.
    closed = datetime(2026, 10, 29, 6, 30, tzinfo=UTC)
    assert session_close_at(THU, "TSE", "7203.T") == closed
    assert session_close_at(THU, "XTKS") == closed
    # Vale hasta 24 h después del cierre: a las 00:30 UTC del viernes (09:30 JST,
    # sesión nueva ya abierta) el cierre de ayer sigue siendo el último; los
    # días naturales lo marcaban caducado desde las 00:00 UTC.
    assert close_is_stale(THU, "TSE", 1, now=datetime(2026, 10, 30, 0, 30, tzinfo=UTC), ticker="7203.T") is False
    assert close_is_stale(THU, "TSE", 1, now=datetime(2026, 10, 30, 6, 29, tzinfo=UTC), ticker="7203.T") is False
    assert close_is_stale(THU, "TSE", 1, now=datetime(2026, 10, 30, 6, 30, tzinfo=UTC), ticker="7203.T") is True


def test_hong_kong_close_is_1610_hkt_by_suffix_or_label():
    # 16:10 HKT (UTC+8) = 08:10 UTC, el último cierre aleatorio posible de la CAS.
    closed = datetime(2026, 10, 29, 8, 10, tzinfo=UTC)
    assert session_close_at(THU, "SEHK", "0700.HK") == closed
    assert session_close_at(THU, "UNKNOWN", "0700.HK") == closed
    assert session_close_at(THU, "XHKG") == closed
    assert close_is_stale(THU, "SEHK", 1, now=datetime(2026, 10, 30, 8, 9, tzinfo=UTC), ticker="0700.HK") is False
    assert close_is_stale(THU, "SEHK", 1, now=datetime(2026, 10, 30, 8, 10, tzinfo=UTC), ticker="0700.HK") is True


def test_suffix_covers_unknown_label():
    assert session_close_at(THU, "UNKNOWN", "ITX.MC") == datetime(2026, 10, 29, 16, 30, tzinfo=UTC)
    # Clase de acción US (BRK.B) no es un sufijo de bolsa: manda la etiqueta.
    assert session_close_at(THU, "NYSE", "BRK.B") == datetime(2026, 10, 29, 20, 0, tzinfo=UTC)


def test_asia_labels_alone_resolve_without_suffix():
    # Etiquetas sin sufijo de ticker: cada una debe dar su cierre.
    hk = datetime(2026, 10, 29, 8, 10, tzinfo=UTC)
    jp = datetime(2026, 10, 29, 6, 30, tzinfo=UTC)
    for label in ("HKEX", "SEHK", "XHKG", "HKG"):
        assert session_close_at(THU, label) == hk
    for label in ("XTKS", "TYO", "TOKYO STOCK EXCHANGE", "JPX"):
        assert session_close_at(THU, label) == jp


# --- Etiquetas reales de prod (companies.exchange, medido 3-dic-2026) ----------------
# Jueves 29-oct-2026. Instantes UTC derivados a mano: NY 16:00 EDT = 20:00; Madrid
# CET 17:30 = 16:30; Sydney 16:11 AEDT (UTC+11 desde el 4-oct) = 05:11; Copenhague
# 17:00 CET = 16:00; Toronto 16:00 EDT = 20:00.
_NY = datetime(2026, 10, 29, 20, 0, tzinfo=UTC)
_AMS = datetime(2026, 10, 29, 16, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("label", "closed"),
    [
        ("NASDAQ NMS - GLOBAL MARKET", _NY),
        ("NASDAQ NMS", _NY),
        ("NYSE MKT LLC", _NY),
        ("NEW YORK STOCK EXCHANGE, INC.", _NY),
        ("nyse arca", _NY),
        ("NYSE EURONEXT - EURONEXT AMSTERDAM", _AMS),
        ("EURONEXT AMSTERDAM", _AMS),
        ("TORONTO", _NY),
        ("Canadian National Stock Exchange", _NY),
        ("ASX", datetime(2026, 10, 29, 5, 11, tzinfo=UTC)),
        ("OMX Nordic Copenhagen", datetime(2026, 10, 29, 16, 0, tzinfo=UTC)),
        ("OMX NORDIC EXCHANGE COPENHAGEN A/S", datetime(2026, 10, 29, 16, 0, tzinfo=UTC)),
        ("OMX NORDIC EXCHANGE COPENHAGEN", datetime(2026, 10, 29, 16, 0, tzinfo=UTC)),
        ("BATS EXCHANGE", _NY),
        ("Hong Kong Exchanges and Clearing", datetime(2026, 10, 29, 8, 10, tzinfo=UTC)),
    ],
)
def test_prod_exchange_labels_resolve(label, closed):
    assert session_close_at(THU, label) == closed


@pytest.mark.parametrize("label", [
        "UNKNOWN", "OTC Pink", "OTC Markets", "NYSE EURONEXT - EURONEXT PARIS", "", None,
        # Sondas: parecen EE. UU. por prefijo pero son otras plazas.
        "NASDAQ STOCKHOLM", "NASDAQ HELSINKI", "NASDAQ DUBAI", "CBOE EUROPE EQUITIES", "BATS EUROPE",
    ])
def test_labels_without_proof_keep_natural_days(label):
    assert session_close_at(THU, label) is None


def test_nasdaq_long_label_close_is_current_the_next_morning():
    # Antes: «NASDAQ NMS - GLOBAL MARKET» no se resolvía y el cierre del jueves
    # salía caducado desde las 00:00 UTC del viernes (4 h después del cierre).
    morning = datetime(2026, 10, 30, 8, 0, tzinfo=UTC)
    assert close_is_stale(THU, "NASDAQ NMS - GLOBAL MARKET", 1, now=morning) is False
    assert close_is_stale(THU, "NASDAQ NMS - GLOBAL MARKET", 1, now=datetime(2026, 10, 30, 20, 0, tzinfo=UTC)) is True
