"""Fronteras del pulso de hoy: vacío, antiguo, futuro y datos imposibles."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services.pulso_hoy import Cotizacion, enabled, etiqueta_precio, pulso

AHORA = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)


def _cot(ticker="AAA", precio=110.0, cierre=100.0, minutos=1, **kw):
    return Cotizacion(
        ticker=ticker, precio=precio, cierre_anterior=cierre,
        fuente=kw.pop("fuente", "Yahoo"), hora=AHORA - timedelta(minutes=minutos), **kw,
    )


def test_flag_apagado_por_defecto(monkeypatch):
    monkeypatch.delenv("PULSO_HOY_ENABLED", raising=False)
    assert enabled() is False
    monkeypatch.setenv("PULSO_HOY_ENABLED", "true")
    assert enabled() is True


def test_vacio_no_inventa():
    resultado = pulso([], AHORA)
    assert resultado["total"] == 0
    assert resultado["amplitud"] is None
    assert resultado["variacion_mediana_pct"] is None
    assert resultado["cobertura_fresca_pct"] is None


def test_amplitud_mediana_y_sectores():
    resultado = pulso(
        [
            _cot("AAA", 110, 100, sector="Banca", media_50=105),
            _cot("BBB", 90, 100, sector="Banca", media_50=95),
            _cot("CCC", 100, 100, sector="Energía"),
        ],
        AHORA,
    )
    assert (resultado["suben"], resultado["bajan"], resultado["sin_cambio"]) == (1, 1, 1)
    assert resultado["amplitud"] == 1.0
    assert resultado["variacion_mediana_pct"] == 0.0
    assert resultado["sobre_media_50_pct"] == 50.0
    assert resultado["sectores_mediana_pct"]["Banca"] == pytest.approx(0.0)
    assert resultado["sectores_mediana_pct"]["Energía"] == 0.0
    assert resultado["mayores_subidas"][0]["ticker"] == "AAA"
    assert resultado["mayores_bajadas"][0]["ticker"] == "BBB"


def test_antigua_y_futura_se_declaran():
    resultado = pulso(
        [_cot("VIEJA", minutos=16), _cot("FUTURA", minutos=-5), _cot("FRESCA", minutos=15)],
        AHORA,
    )
    assert sorted(resultado["antiguas"]) == ["FUTURA", "VIEJA"]
    assert resultado["cobertura_fresca_pct"] == pytest.approx(100 / 3)


def test_etiqueta_lleva_precio_fuente_y_hora():
    etiqueta = etiqueta_precio(_cot(precio=1234.5, minutos=3), AHORA)
    assert etiqueta == "1.234,50 · Yahoo · 15:57 · hace 3 min"


def test_datos_imposibles_rechazados():
    with pytest.raises(ValueError):
        _cot(precio=float("nan"))
    with pytest.raises(ValueError):
        _cot(precio=0)
    with pytest.raises(ValueError):
        _cot(fuente="  ")
    with pytest.raises(ValueError):
        Cotizacion("AAA", 1, 1, "Yahoo", datetime(2026, 12, 14, 15, 0))
    with pytest.raises(ValueError):
        pulso([], datetime(2026, 12, 14, 15, 0))
