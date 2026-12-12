"""Contraste genérico entre fuentes (source_contrast) y su primer consumidor.

Fixtures sin red: observaciones construidas a mano y candidatos del puente
de valoración (SEC frente a Yahoo/FMP). Regla que se prueba: discrepancia
sobre tolerancia no se promedia ni se tapa con un acuerdo; se muestra la
primaria, queda en revisión y nace el payload de alerta con procedencia y
vintage de cada fuente.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.services import source_contrast as sc
from app.valuation import bridge_sources as bs

FECHA = date(2025, 12, 31)


def _obs(source, value, **kwargs):
    kwargs.setdefault("entity", "ACME")
    kwargs.setdefault("unit", "USD")
    kwargs.setdefault("fecha_dato", FECHA)
    kwargs.setdefault("vintage", "2026-02-01")
    kwargs.setdefault("procedencia", f"documento de {source}")
    return sc.Observation("total_debt", source, Decimal(str(value)), **kwargs)


# -- pieza genérica -----------------------------------------------------------


def test_acuerdo_dentro_de_tolerancia_confirma_sin_alerta():
    out = sc.compare(_obs("SEC", "5000000000"), [_obs("YAHOO_FUNDAMENTALS", "5050000000")])
    assert out.estado == sc.ESTADO_CONFIRMADO
    assert out.en_revision is False
    assert out.alerta() is None
    bloque = out.as_dict()
    assert bloque["primaria"]["value"] == "5000000000"
    assert bloque["testigos"][0]["vintage"] == "2026-02-01"
    assert bloque["testigos"][0]["procedencia"] == "documento de YAHOO_FUNDAMENTALS"
    assert bloque["tolerancia"]["rel"] == "0.10"


def test_discrepancia_marca_en_revision_y_crea_alerta_sin_tocar_la_primaria():
    primaria = _obs("SEC", "5000000000")
    out = sc.compare(primaria, [_obs("YAHOO_FUNDAMENTALS", "8000000000")])
    assert out.estado == sc.ESTADO_EN_REVISION and out.en_revision is True
    # La cifra primaria se muestra tal cual: ni promedio ni sustitución.
    assert out.primaria is primaria and out.primaria.value == Decimal("5000000000")
    alerta = out.alerta()
    assert alerta is not None
    assert alerta["alert_type"] == "contraste_fuentes"
    assert alerta["fingerprint"].startswith("contraste:")
    assert "en revisión" in alerta["message"] and "No se ha promediado" in alerta["message"]
    # Fingerprint determinista: la misma discrepancia es una sola alerta.
    otra = sc.compare(_obs("SEC", "5000000000"), [_obs("YAHOO_FUNDAMENTALS", "8000000000")])
    assert otra.alerta()["fingerprint"] == alerta["fingerprint"]


def test_un_acuerdo_no_tapa_una_discrepancia():
    out = sc.compare(
        _obs("SEC", "5000000000"),
        [_obs("FMP", "5010000000"), _obs("YAHOO_FUNDAMENTALS", "8000000000")],
    )
    assert out.estado == sc.ESTADO_EN_REVISION
    assert [t.observacion.source for t in out.discrepantes] == ["YAHOO_FUNDAMENTALS"]
    assert [t.observacion.source for t in out.acordes] == ["FMP"]


def test_espejo_no_es_testigo_independiente():
    # BdE republica el fixing del BCE: coincidir con su espejo no confirma.
    primaria = sc.Observation(
        "fx_rate", "BCE", Decimal("1.08"), entity="EUR/USD", fecha_dato=FECHA,
        vintage="2026-01-02", procedencia="eurofxref-daily",
    )
    espejo = sc.Observation(
        "fx_rate", "BdE", Decimal("1.08"), entity="EUR/USD", fecha_dato=FECHA,
        vintage="2026-01-02", procedencia="cambios oficiales del euro", espejo_de="BCE",
    )
    out = sc.compare(primaria, [espejo])
    assert out.estado == sc.ESTADO_SIN_CONTRASTE_INDEPENDIENTE
    assert out.alerta() is None


def test_tolerancia_por_metrica_fx_es_mas_estricta_que_fundamentales():
    primaria = sc.Observation(
        "fx_rate", "BCE", Decimal("1.0800"), entity="EUR/USD", fecha_dato=FECHA
    )
    testigo = sc.Observation(
        "fx_rate", "NBG", Decimal("1.0850"), entity="EUR/USD", fecha_dato=FECHA
    )
    # 0,46 %: dentro del 10 % de fundamentales, fuera del 0,1 % de FX.
    assert sc.compare(primaria, [testigo]).estado == sc.ESTADO_EN_REVISION
    assert sc.tolerance_for("total_debt").rel == Decimal("0.10")
    assert sc.tolerance_for("fx_rate").rel == Decimal("0.001")


def test_otra_unidad_u_otra_fecha_no_es_discrepancia():
    otra_unidad = sc.compare(_obs("SEC", "5"), [_obs("YAHOO_FUNDAMENTALS", "5", unit="EUR")])
    assert otra_unidad.estado == sc.ESTADO_NO_COMPARABLE
    assert "unidad distinta" in otra_unidad.testigos[0].motivo
    otra_fecha = sc.compare(
        _obs("SEC", "5"), [_obs("YAHOO_FUNDAMENTALS", "9", fecha_dato=date(2024, 12, 31))]
    )
    assert otra_fecha.estado == sc.ESTADO_NO_COMPARABLE
    # Con ventana de cierres cercanos (puente de valoración) sí compara.
    ventana = sc.compare(
        _obs("SEC", "5"),
        [_obs("YAHOO_FUNDAMENTALS", "9", fecha_dato=date(2024, 12, 31))],
        tolerancia_fecha_dias=460,
    )
    assert ventana.estado == sc.ESTADO_EN_REVISION


def test_sin_testigos_es_sin_contraste_y_la_alerta_no_se_persiste_sin_flag(monkeypatch):
    out = sc.compare(_obs("SEC", "5"), [_obs("YAHOO_FUNDAMENTALS", "9")])
    assert sc.compare(_obs("SEC", "5"), []).estado == sc.ESTADO_SIN_CONTRASTE
    monkeypatch.delenv(sc.ALERTS_ENV, raising=False)
    assert sc.alertas_activadas() is False
    # Sin flag no se toca la BD (db=None explotaría si se intentara).
    assert sc.persistir_alerta(None, tenant_id=1, company_id=1, resultado=out) is False


# -- primer consumidor: fundamentales SEC frente a Yahoo/FMP ------------------


def _cand(source, value, *, unit="USD", filed=date(2026, 2, 1), accession=None):
    fact = SimpleNamespace(
        id=1, company_id=7, unit=unit, filed=filed, accession_number=accession,
        created_at=None,
    )
    return bs.Candidate(source, value, "2025-12-31:FY", FECHA, fact)


def test_puente_discrepancia_queda_en_revision_con_vintage_y_alerta():
    out = bs.resolve(
        "total_debt",
        [
            _cand("SEC", 5.0e9, accession="0001-26-000001"),
            _cand("YAHOO_FUNDAMENTALS", 8.0e9, filed=date(2026, 2, 3)),
        ],
    )
    assert out is not None
    assert out.status == "discrepancy" and out.en_revision is True
    assert out.chosen.source == "SEC" and out.chosen.value == 5.0e9
    assert "en revisión" in out.note
    bloque = out.as_dict()
    assert bloque["en_revision"] is True
    contraste = bloque["contraste"]
    assert contraste["estado"] == "en_revision"
    assert contraste["primaria"]["procedencia"] == "SEC (10-K/10-Q), accession 0001-26-000001"
    assert contraste["primaria"]["vintage"] == "2026-02-01"
    assert contraste["testigos"][0]["vintage"] == "2026-02-03"
    assert contraste["alerta"]["alert_type"] == "contraste_fuentes"


def test_puente_acuerdo_confirma_y_cero_sigue_exigiendo_dos_fuentes():
    out = bs.resolve("total_debt", [_cand("SEC", 5.0e9), _cand("FMP", 5.05e9)])
    assert out is not None and out.status == "confirmed" and out.en_revision is False
    assert out.as_dict()["contraste"]["alerta"] is None
    assert bs.resolve("total_debt", [_cand("SEC", 0.0)]) is None
    cero = bs.resolve("total_debt", [_cand("SEC", 0.0), _cand("YAHOO_FUNDAMENTALS", 0.0)])
    assert cero is not None and cero.status == "confirmed"


def test_puente_testigo_no_comparable_no_finge_contraste():
    out = bs.resolve(
        "total_debt",
        [_cand("SEC", 5.0e9, unit="USD"), _cand("YAHOO_FUNDAMENTALS", 5.0e9, unit="EUR")],
    )
    assert out is not None
    assert out.status == "primary_only" and out.en_revision is False
    assert "sin contraste comparable" in out.note
