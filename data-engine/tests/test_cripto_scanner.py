"""Escaner cripto: reglas puras con bordes estrictos pineados (en el borde NO hay senal)."""

from __future__ import annotations

from datetime import UTC, datetime

from app.services import cripto_scanner as sc

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
K = {"ts_dato": T0, "leido": T0}


def ev(simbolo="BTC", **kw):
    base = {"rsi": None, "volumen_relativo": None, "funding_tasa": None, "oi_cambio_pct": None}
    return sc.evaluar(simbolo, **(base | kw), **K)


def test_umbrales_declarados_pineados():
    assert (sc.RSI_SOBREVENTA, sc.RSI_SOBRECOMPRA) == (30.0, 70.0)
    assert (sc.VOLUMEN_ANOMALO, sc.FUNDING_EXTREMO_ABS, sc.OI_SALTO_PCT) == (2.0, 0.001, 10.0)


def test_sin_datos_no_hay_senal():
    assert ev() == []


def test_rsi_borde_estricto():
    assert ev(rsi=30.0) == []  # en el borde NO dispara
    assert ev(rsi=70.0) == []
    (s,) = ev(rsi=29.99)
    assert s.tipo == "rsi_sobreventa" and s.valor == 29.99 and s.umbral == 30.0 and s.fuente == "Kraken"
    (s,) = ev(rsi=70.01)
    assert s.tipo == "rsi_sobrecompra" and s.fuente == "Kraken"


def test_volumen_borde_estricto():
    assert ev(volumen_relativo=2.0) == []
    (s,) = ev(volumen_relativo=2.01)
    assert s.tipo == "volumen_anomalo" and s.umbral == 2.0


def test_funding_extremo_en_ambos_signos():
    assert ev(funding_tasa=0.001) == []  # borde estricto
    assert ev(funding_tasa=-0.001) == []
    (s,) = ev(funding_tasa=-0.0015)
    assert s.tipo == "funding_extremo" and s.valor == -0.0015 and s.fuente == "OKX"
    (s,) = ev(funding_tasa=0.0015)
    assert s.tipo == "funding_extremo"


def test_oi_salto_en_ambos_signos():
    assert ev(oi_cambio_pct=10.0) == [] and ev(oi_cambio_pct=-10.0) == []
    (s,) = ev(oi_cambio_pct=-12.5)
    assert s.tipo == "oi_salto" and s.valor == -12.5 and s.umbral == 10.0 and s.fuente == "OKX"


def test_varias_reglas_a_la_vez_y_tiempos():
    out = ev("SOL", rsi=25.0, volumen_relativo=3.0, funding_tasa=-0.002, oi_cambio_pct=15.0)
    assert [s.tipo for s in out] == ["rsi_sobreventa", "volumen_anomalo", "funding_extremo", "oi_salto"]
    assert all(s.simbolo == "SOL" and s.ts_dato == T0 and s.leido == T0 for s in out)
