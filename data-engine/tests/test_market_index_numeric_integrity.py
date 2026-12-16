"""Reject malformed index observations without inventing an older replacement."""
from types import SimpleNamespace

import httpx
import pytest

from app.api.routes.market import _fetch_index


def fetch(closes, *, timestamps=None, status=200, meta=None):
    node = {"indicators": {"quote": [{"close": closes}]}}
    if timestamps is not None:
        node["timestamp"] = timestamps
    if meta is not None:
        node["meta"] = meta
    response = SimpleNamespace(status_code=status, json=lambda: {"chart": {"result": [node]}})
    client = SimpleNamespace(get=lambda *args, **kwargs: response)
    return _fetch_index(client, "^GSPC")


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), True, False, "100", {}, [], 0, -100])
@pytest.mark.parametrize("position", [0, 1])
def test_invalid_close_cannot_become_price_or_change(bad, position):
    closes = [100, 101]
    closes[position] = bad
    assert fetch(closes) is None


def test_bad_newest_close_does_not_silently_fall_back_to_older_data():
    assert fetch([99, 100, -1], timestamps=[10, 20, 30]) is None


def test_finite_inputs_cannot_publish_infinite_derived_change():
    assert fetch([1e-300, 1e300]) is None


def test_null_gaps_preserve_timestamp_alignment_and_real_variation():
    quote = fetch([100, None, 101, None], timestamps=[10, 20, 30, 40])
    assert quote == {"symbol": "^GSPC", "priceAsOf": 30, "sessionDate": None,
                     "price": 101.0, "change": 1.0, "changePercent": 1.0}


def test_price_as_of_is_market_observation_not_candle_start():
    # Captura 12-dic-2026: BTC del sábado salía «Actualizado 19:00» bajo
    # «Sesión del 11 dic» porque priceAsOf era el inicio de la vela diaria
    # (00:00 UTC = 19:00 NY). La observación es regularMarketTime y la
    # sesión, el día de la vela en la zona del mercado.
    candle = 1_797_033_600  # 12 dic 2026, 00:00 UTC
    quote = fetch(
        [46_962.88, 47_711.25],
        timestamps=[candle - 86_400, candle],
        meta={"regularMarketTime": candle + 68_400, "exchangeTimezoneName": "UTC"},
    )
    assert quote["priceAsOf"] == candle + 68_400
    assert quote["sessionDate"] == "2026-12-12"


def test_missing_timestamp_is_not_fabricated():
    assert fetch([100, 100])["priceAsOf"] is None


@pytest.mark.parametrize("closes", [[], [100], [None, 100], [None, None]])
def test_missing_real_comparison_is_unavailable(closes):
    assert fetch(closes) is None


def test_http_error_response_is_unavailable():
    assert fetch([100, 101], status=429) is None


def test_transport_failure_is_unavailable():
    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")
    assert _fetch_index(SimpleNamespace(get=fail), "^GSPC") is None


def test_malformed_payload_is_unavailable():
    response = SimpleNamespace(status_code=200, json=lambda: {})
    assert _fetch_index(SimpleNamespace(get=lambda *args, **kwargs: response), "^GSPC") is None


def test_live_price_matches_mercados_photo_not_yesterdays_candle_change():
    """Inicio/Explorar = misma foto que /mercados (parseYahooQuote).

    En sesión la vela de hoy aún no tiene cierre (null): restar las dos
    últimas velas daba la variación de ayer (−1,2 %) mientras Mercados,
    con regularMarketPrice contra el cierre anterior, daba la de hoy
    (−0,30 %) para el mismo S&P 500 (auditoría móvil 2026-12-14).
    """
    from datetime import UTC, datetime

    def epoch(day: int, hour: int = 14) -> int:
        return int(datetime(2026, 12, day, hour, tzinfo=UTC).timestamp())

    quote = fetch(
        [100.0, 98.8, None],
        timestamps=[epoch(11), epoch(14), epoch(15)],
        meta={
            "regularMarketPrice": 98.5036,
            "regularMarketTime": epoch(15, 18),
            "exchangeTimezoneName": "UTC",
        },
    )
    assert quote is not None
    assert quote["price"] == 98.5
    assert quote["changePercent"] == -0.3
    assert quote["priceAsOf"] == epoch(15, 18)
    assert quote["sessionDate"] == "2026-12-15"


def test_live_price_on_day_without_candle_uses_last_close_as_reference():
    from datetime import UTC, datetime

    def epoch(day: int, hour: int = 14) -> int:
        return int(datetime(2026, 12, day, hour, tzinfo=UTC).timestamp())

    quote = fetch(
        [100.0, 101.0],
        timestamps=[epoch(11), epoch(14)],
        meta={
            "regularMarketPrice": 102.01,
            "regularMarketTime": epoch(15, 12),
            "exchangeTimezoneName": "UTC",
        },
    )
    assert quote is not None
    assert quote["changePercent"] == 1.0
    assert quote["sessionDate"] == "2026-12-15"


def test_live_price_without_provable_reference_is_not_published():
    # Sin zona del mercado no se puede probar qué cierre es el anterior:
    # no se cae a la variación de las velas, que contradiría a Mercados.
    quote = fetch(
        [100.0, 98.8],
        timestamps=[1_700_000_000, 1_700_086_400],
        meta={"regularMarketPrice": 98.5, "regularMarketTime": 1_700_172_800},
    )
    assert quote is None


def _day_epoch(day: int, hour: int = 9):
    from datetime import UTC, datetime

    return int(datetime(2026, 12, day, hour, tzinfo=UTC).timestamp())


def test_missing_session_close_is_not_used_as_session_change():
    """Medido 16-dic-2026 en ^IBEX y los índices europeos: Yahoo servía la
    barra del 15-dic con close null y el cambio del miércoles 16 salía contra
    el cierre del lunes 14, presentado como el de la sesión. Una sesión
    intermedia sin cierre hace la comparación no medible: no se publica."""
    quote = fetch(
        [19242.7, 19042.4, 19018.4, None, 18709.0],
        timestamps=[_day_epoch(10), _day_epoch(11), _day_epoch(14), _day_epoch(15), _day_epoch(16)],
        meta={
            "regularMarketPrice": 18709.0,
            "regularMarketTime": _day_epoch(16, 10),
            "exchangeTimezoneName": "Europe/Madrid",
        },
    )
    assert quote is None


def test_holiday_gap_without_bar_stays_comparable_live():
    # El 15-dic festivo no genera barra: la base del miércoles ES el lunes y
    # el cambio sí es el de la sesión.
    quote = fetch(
        [19018.4, 18709.0],
        timestamps=[_day_epoch(14), _day_epoch(16)],
        meta={
            "regularMarketPrice": 18709.0,
            "regularMarketTime": _day_epoch(16, 10),
            "exchangeTimezoneName": "Europe/Madrid",
        },
    )
    assert quote is not None
    assert quote["change"] == round(18709.0 - 19018.4, 2)
    assert quote["sessionDate"] == "2026-12-16"


def test_missing_session_between_closes_without_live_price_is_unavailable():
    quote = fetch(
        [100.0, None, 101.0],
        timestamps=[_day_epoch(14), _day_epoch(15), _day_epoch(16)],
        meta={"exchangeTimezoneName": "Europe/Madrid"},
    )
    assert quote is None


def test_weekend_gap_without_bars_stays_comparable_without_live_price():
    quote = fetch(
        [100.0, 101.0],
        timestamps=[_day_epoch(11), _day_epoch(14)],
        meta={"exchangeTimezoneName": "Europe/Madrid"},
    )
    assert quote is not None
    assert quote["change"] == 1.0
