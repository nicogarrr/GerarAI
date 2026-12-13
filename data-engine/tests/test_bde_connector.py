"""BdE tras flag: fixtures grabados de la API real (2026-12-12), sin red.

Procedencia de los fixtures: respuestas reales de favoritas (euríbor) y
listaSeries (deuda PDE, recortada a los últimos trimestres) consultadas el
2026-12-12 contra app.bde.es sin clave. Los valores son los publicados ese
día; el test pinea el parseo y la procedencia, no la frescura del dato.
"""

from __future__ import annotations

import asyncio
import gzip
import json

import pytest

from app.services.bde_macro_service import get_bde_indicators
from app.services.connectors.bde import (
    BdeClient,
    BdeDisabled,
    BdeError,
    contrast,
    parse_favoritas,
    parse_lista_series,
    spec_for,
)

# Grabado 2026-12-12: favoritas?idioma=es&series=D_1NBAF472,D_DNBAD172
FAVORITAS_EURIBOR = [
    {
        "serie": "D_1NBAF472",
        "descripcionCorta": "Euribor a un año",
        "codFrecuencia": "M",
        "decimales": 3,
        "simbolo": "%",
        "tendencia": "+",
        "fechaValor": "2026-11-01T09:15:00Z",
        "valor": 3.314,
    },
    {
        "serie": "D_DNBAD172",
        "descripcionCorta": "Euribor a 3 meses",
        "codFrecuencia": "D",
        "decimales": 3,
        "simbolo": "%",
        "tendencia": "+",
        "fechaValor": "2026-12-10T09:15:00Z",
        "valor": 2.812,
    },
]

# Grabado 2026-12-12: listaSeries deuda PDE (últimos 4 trimestres del MAX).
LISTA_DEUDA = [
    {
        "serie": "DTNPDE2010_P0000P_PS_APU",
        "descripcion": "Deuda según el PDE de las Administraciones Públicas. Ratio sobre el PIBpm",
        "descripcionCorta": "Deuda PDE. Total AAPP. % del PIBpm",
        "codFrecuencia": "Q",
        "decimales": 1,
        "simbolo": "%",
        "fechaInicio": "1995-01-01T09:15:00Z",
        "fechaFin": "2026-04-01T08:15:00Z",
        "fechas": [
            "2026-04-01T08:15:00Z",
            "2026-01-01T09:15:00Z",
            "2025-10-01T08:15:00Z",
            "2025-07-01T08:15:00Z",
        ],
        "valores": [101.4, 101.4, 100.5, 103],
    }
]


def test_flag_apagado_no_toca_la_red(monkeypatch):
    monkeypatch.delenv("GERARAI_BDE_MACRO_ENABLED", raising=False)
    calls: list[str] = []
    client = BdeClient(opener=lambda url: calls.append(url) or b"[]")
    with pytest.raises(BdeDisabled):
        client.latest(("deuda_pde_pib",))
    assert calls == []


def test_euribor_exige_su_flag_de_licencia(monkeypatch):
    monkeypatch.setenv("GERARAI_BDE_MACRO_ENABLED", "1")
    monkeypatch.delenv("GERARAI_BDE_EURIBOR_ENABLED", raising=False)
    client = BdeClient(opener=lambda url: json.dumps(FAVORITAS_EURIBOR).encode())
    with pytest.raises(BdeDisabled, match="Euríbor"):
        client.latest(("euribor_1a",))
    monkeypatch.setenv("GERARAI_BDE_EURIBOR_ENABLED", "1")
    out = client.latest(("euribor_1a", "euribor_3m"))
    assert out["euribor_1a"].latest.value == 3.314
    assert out["euribor_1a"].latest.period == "2026-11-01"
    assert out["euribor_3m"].latest.value == 2.812
    assert "NO acreditada" in out["euribor_1a"].spec.licencia


def test_lista_series_parsea_con_procedencia_y_vintage():
    series = parse_lista_series(LISTA_DEUDA, spec=spec_for("deuda_pde_pib"), vintage="2026-12-12T15:23:00+00:00")
    assert [p.period for p in series.points] == ["2025-07-01", "2025-10-01", "2026-01-01", "2026-04-01"]
    assert series.latest.value == 101.4
    assert series.attribution == "Fuente: Banco de España"
    assert series.spec.origen == "Banco de España"
    assert series.vintage.startswith("2026-12-12")


def test_fail_closed_serie_ajena_duplicados_y_longitudes():
    spec = spec_for("deuda_pde_pib")
    with pytest.raises(BdeError):
        parse_lista_series([{**LISTA_DEUDA[0], "serie": "OTRA"}], spec=spec, vintage="x")
    dup = [{**LISTA_DEUDA[0], "fechas": ["2026-04-01T08:15:00Z"] * 2, "valores": [1.0, 2.0]}]
    with pytest.raises(BdeError, match="duplicado"):
        parse_lista_series(dup, spec=spec, vintage="x")
    corta = [{**LISTA_DEUDA[0], "valores": [101.4]}]
    with pytest.raises(BdeError, match="longitud"):
        parse_lista_series(corta, spec=spec, vintage="x")
    with pytest.raises(BdeError):
        parse_favoritas([], specs=(spec,), vintage="x")
    with pytest.raises(BdeError, match="no catalogada"):
        spec_for("credito_hogares")  # sin código verificado: no se inventa


def test_respuesta_gzip_real_se_descomprime(monkeypatch):
    """El BdE sirve siempre gzip (medido en vivo 2026-12-14); sin descomprimir,
    toda respuesta real era UnicodeDecodeError -> "no disponible"."""
    monkeypatch.setenv("GERARAI_BDE_MACRO_ENABLED", "1")
    payload = [
        {"serie": "DTNPDE2010_P0000P_PS_APU", "fechaValor": "2026-04-01T08:15:00Z", "valor": 101.4},
    ]
    zipped = gzip.compress(json.dumps(payload).encode())
    client = BdeClient(opener=lambda url: zipped)
    out = client.latest(("deuda_pde_pib",))
    assert out["deuda_pde_pib"].latest.value == 101.4
    assert out["deuda_pde_pib"].latest.period == "2026-04-01"


def test_gzip_truncado_corrupto_y_bomba_son_error_fail_closed(monkeypatch):
    """Defensa de descompresion: entrada truncada, firma gzip con relleno
    corrupto, stream con datos extra y bomba por encima del techo; todo
    acaba en BdeError, nunca en excepcion suelta ni dato a medias."""
    monkeypatch.setenv("GERARAI_BDE_MACRO_ENABLED", "1")
    payload = json.dumps(
        [{"serie": "DTNPDE2010_P0000P_PS_APU", "fechaValor": "2026-04-01T08:15:00Z", "valor": 101.4}]
    ).encode()
    zipped = gzip.compress(payload)

    # 1) stream gzip truncado a la mitad
    client = BdeClient(opener=lambda url: zipped[: len(zipped) // 2])
    with pytest.raises(BdeError):
        client.latest(("deuda_pde_pib",))

    # 2) firma gzip (1f 8b) pero cuerpo corrupto
    client = BdeClient(opener=lambda url: b"\x1f\x8b" + b"no-es-gzip-de-verdad")
    with pytest.raises(BdeError):
        client.latest(("deuda_pde_pib",))

    # 3) stream valido con basura detras
    client = BdeClient(opener=lambda url: zipped + b"basura")
    with pytest.raises(BdeError):
        client.latest(("deuda_pde_pib",))

    # 4) bomba: JSON diminuto valido inflado con ceros por encima del techo
    bomba = gzip.compress(payload + b" " * (33 * 1024 * 1024))
    client = BdeClient(opener=lambda url: bomba)
    with pytest.raises(BdeError):
        client.latest(("deuda_pde_pib",))


def test_cache_y_rate_limit_respetuoso(monkeypatch):
    monkeypatch.setenv("GERARAI_BDE_MACRO_ENABLED", "1")
    payload = [
        {"serie": "DTNPDE2010_P0000P_PS_APU", "fechaValor": "2026-04-01T08:15:00Z", "valor": 101.4},
        {"serie": "D_G0B1F0ZP", "fechaValor": "2026-12-10T09:15:00Z", "valor": 3.9},
    ]
    calls: list[str] = []
    sleeps: list[float] = []
    now = [1000.0]
    client = BdeClient(
        opener=lambda url: calls.append(url) or json.dumps(payload).encode(),
        _clock=lambda: now[0],
        _sleep=sleeps.append,
    )
    client.latest(("deuda_pde_pib",))
    client.latest(("deuda_pde_pib",))  # caché: sin segunda petición
    assert len(calls) == 1
    client.latest(("bono_es_10a",))  # otra petición inmediata: espera ≥1 s
    assert sleeps and sleeps[0] >= 1.0


def test_contraste_no_promedia_y_declara_espejo():
    deuda = parse_lista_series(LISTA_DEUDA, spec=spec_for("deuda_pde_pib"), vintage="x")
    ok = contrast(deuda, otra_fuente="Eurostat", otro_valor=101.4, otro_periodo="2026-04-01", tolerancia=0.05)
    assert ok.estado == "ok" and ok.independiente
    mal = contrast(deuda, otra_fuente="Eurostat", otro_valor=99.0, otro_periodo="2026-04-01", tolerancia=0.05)
    assert mal.estado == "en_revision"
    assert mal.valor_bde == 101.4 and mal.valor_otra == 99.0  # ambas, sin promedio
    fx = parse_favoritas(
        [{"serie": "DTCCBCEUSDEUR.B", "fechaValor": "2026-12-10T09:15:00Z", "valor": 1.09}],
        specs=(spec_for("fx_eur_usd"),),
        vintage="x",
    )["fx_eur_usd"]
    espejo = contrast(fx, otra_fuente="BCE", otro_valor=1.09, otro_periodo="2026-12-10", tolerancia=0.0001)
    assert espejo.independiente is False
    assert "no es un testigo independiente" in espejo.aviso
    with pytest.raises(BdeError, match="periodos distintos"):
        contrast(deuda, otra_fuente="Eurostat", otro_valor=101.4, otro_periodo="2026-01-01", tolerancia=0.05)


def test_servicio_macro_apagado_sin_cifra(monkeypatch):
    monkeypatch.delenv("GERARAI_BDE_MACRO_ENABLED", raising=False)
    out = asyncio.run(get_bde_indicators())
    assert out["status"] == "unavailable"
    assert all(i["valor"] is None and i["estado"] == "no_disponible" for i in out["indicators"])
    assert {i["id"] for i in out["indicators"]} == {
        "bde_deuda_pde_pib",
        "bde_deficit_pib",
        "bde_bono_es_10a",
        "bde_fx_eur_usd",
    }  # euríbor fuera del servicio macro aunque exista en el conector
