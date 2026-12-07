"""Fecha de la cotizacion = fecha de NUEVA YORK, solo en sesion regular.

Antes: ``datetime.fromtimestamp(ts, UTC).date()``. Todo lo posterior a las
19:00 ET (y el overnight 21:00-04:00 ET de la negociacion 23/5) caia en el dia
UTC siguiente y se guardaba como precio de "manana".
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime

import pytest

from app.services.us_market_session import regular_session_date
from tests.test_market_refresh_proveedores import _cliente, _empresa, _proveedor


def _ts(y, mo, d, h, mi, s=0) -> int:
    return int(datetime(y, mo, d, h, mi, s, tzinfo=UTC).timestamp())


# Diciembre: ET = UTC-5. Verano (julio): ET = UTC-4.
@pytest.mark.parametrize(
    ("epoch", "expected"),
    [
        (_ts(2026, 12, 7, 14, 30), date(2026, 12, 7)),  # 09:30 ET, apertura incluida
        (_ts(2026, 12, 7, 21, 0), date(2026, 12, 7)),  # 16:00:00 ET, cierre incluido
        (_ts(2026, 12, 7, 14, 29, 59), None),  # 09:29:59 ET, premarket
        (_ts(2026, 12, 7, 21, 0, 1), date(2026, 12, 7)),  # 16:00:01 ET: el cierre real de FMP (medido)
        (_ts(2026, 12, 7, 21, 5, 0), date(2026, 12, 7)),  # 16:05:00, justo dentro de la tolerancia
        (_ts(2026, 12, 7, 21, 5, 1), None),  # 16:05:01, after-hours
        (
            _ts(2026, 11, 27, 18, 0, 1),
            date(2026, 11, 27),
        ),  # medio dia (vie tras Accion de Gracias): 13:00:01 ET
        (_ts(2026, 11, 27, 18, 5, 1), None),  # 13:05:01 ET en medio dia
        (_ts(2026, 11, 27, 19, 0), None),  # 14:00 ET en medio dia: ya es after-hours
        (_ts(2026, 11, 26, 16, 0), None),  # Accion de Gracias: festivo
        (_ts(2026, 12, 25, 16, 0), None),  # Navidad: festivo
        (_ts(2026, 12, 8, 1, 0), None),  # 20:00 ET lunes (22:00 es UTC del martes), post
        (_ts(2026, 12, 8, 3, 0), None),  # 22:00 ET lunes: overnight, el dia UTC es martes
        (_ts(2026, 12, 7, 2, 0), None),  # 21:00 ET domingo: overnight de la semana
        (_ts(2026, 12, 5, 16, 0), None),  # sabado 11:00 ET
        (_ts(2026, 7, 6, 13, 30), date(2026, 7, 6)),  # 09:30 EDT (DST)
        (_ts(2026, 7, 6, 20, 0), date(2026, 7, 6)),  # 16:00 EDT
        (_ts(2026, 7, 6, 20, 5, 1), None),
    ],
)
def test_regular_session_date(epoch, expected):
    assert regular_session_date(epoch) == expected


def test_la_fecha_es_la_de_ny_no_la_utc_en_regular():
    # 15:59 ET del lunes = 20:59 UTC: mismo dia en ambas, pero a las 16:00 ET en
    # verano (20:00 UTC) y en invierno (21:00 UTC) tampoco cambia de dia.
    assert regular_session_date(_ts(2026, 12, 7, 20, 59)) == date(2026, 12, 7)


def _run(*, fmp_ts=None, finnhub_ts=None, as_of):
    async def fmp_quote(ticker, max_retries=0):
        return [{"price": "273.5", "timestamp": fmp_ts}]

    async def finnhub_quote(ticker, max_retries=0):
        return {"c": 273.5, "t": finnhub_ts}

    provider = _proveedor(
        fmp=_cliente(quote=fmp_quote) if fmp_ts is not None else None,
        finnhub=_cliente(quote=finnhub_quote) if finnhub_ts is not None else None,
    )
    return asyncio.run(provider.fetch([_empresa()], as_of=as_of))


OVERNIGHT = _ts(2026, 12, 8, 3, 0)  # lun 22:00 ET (martes UTC)
AS_OF = date(2026, 12, 8)


def test_fmp_overnight_no_se_guarda_como_precio_del_dia():
    observations, errors = _run(fmp_ts=OVERNIGHT, as_of=AS_OF)
    assert observations == {}
    assert errors[0]["reason"] == "FMP:quote_outside_regular_session"


def test_finnhub_overnight_no_se_guarda_como_precio_del_dia():
    observations, errors = _run(finnhub_ts=OVERNIGHT, as_of=AS_OF)
    assert observations == {}
    assert errors[0]["reason"] == "Finnhub:quote_outside_regular_session"


def test_fmp_en_sesion_regular_se_fecha_en_ny():
    observations, errors = _run(fmp_ts=_ts(2026, 12, 7, 21, 0), as_of=AS_OF)
    assert errors == []
    assert next(iter(observations.values())).price_date == date(2026, 12, 7)


def test_finnhub_en_sesion_regular_se_fecha_en_ny():
    observations, errors = _run(finnhub_ts=_ts(2026, 12, 7, 21, 0), as_of=AS_OF)
    assert errors == []
    assert next(iter(observations.values())).price_date == date(2026, 12, 7)


def test_fmp_cierre_real_16_00_01_se_acepta_con_fecha_ny():
    # Medido por el piloto (AAPL, vie 4-dic-2026): FMP timestamp=1796418001.
    observations, errors = _run(fmp_ts=1796418001, as_of=date(2026, 12, 4))
    assert errors == []
    assert next(iter(observations.values())).price_date == date(2026, 12, 4)


def test_finnhub_cierre_real_16_00_00_se_acepta_con_fecha_ny():
    observations, errors = _run(finnhub_ts=1796418000, as_of=date(2026, 12, 4))
    assert errors == []
    assert next(iter(observations.values())).price_date == date(2026, 12, 4)


def test_ticker_nuevo_con_ambos_proveedores_rechazados_queda_sin_precio_y_sin_inventar():
    # Reserva del auditor 2: sin fila previa y con FMP y Finnhub fuera de sesion
    # regular, no hay observacion (ni excepcion): el precio llega con el sync de cierre.
    observations, errors = _run(fmp_ts=OVERNIGHT, finnhub_ts=OVERNIGHT, as_of=AS_OF)
    assert observations == {}
    assert [e["reason"] for e in errors] == [
        "FMP:quote_outside_regular_session,Finnhub:quote_outside_regular_session"
    ]
