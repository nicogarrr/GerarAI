"""Velas reales OHLC en vivo (P4): snapshot, cooldown, patrones y veracidad.

La respuesta siempre declara de cuándo es el dato: descargado ahora, snapshot
guardado (con fecha) o hueco declarado. Nunca se inventa una vela ni un
patrón; una barra con NaN/inf se salta entera.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, ConnectorState
from app.models.entities import Base
from app.services import brain_candles_tool as candles
from app.services.brain_candles_tool import _patterns, answer_candles_question
from app.services.chat_service import ChatService


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


def _bar(d, o, h, l, c, v=1000):
    return {"d": d, "o": str(o), "h": str(h), "l": str(l), "c": str(c), "v": v}


BARS = [
    _bar("2026-12-01", "10", "10.5", "9.8", "10.2"),
    _bar("2026-12-02", "10.2", "10.4", "10.0", "10.1"),  # roja
    _bar("2026-12-03", "10.0", "10.6", "9.9", "10.5"),  # envolvente alcista
    _bar("2026-12-04", "10.5", "10.9", "10.4", "10.8"),
    _bar("2026-12-05", "10.8", "11.0", "10.7", "10.79"),  # doji
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        session.add(
            Company(
                ticker="ASTS",
                name="AST SpaceMobile",
                exchange="NASDAQ",
                currency="USD",
                company_type="operating",
                valuation_model="unassigned",
            )
        )
        session.commit()
        yield session


def _mock_fetch(monkeypatch, bars=None, error=None):
    calls = []

    def fake(ticker):
        calls.append(ticker)
        if error:
            raise error
        return list(bars if bars is not None else BARS)

    monkeypatch.setattr(candles, "_fetch_ohlc", fake)
    return calls


def _run(db, question, page_company=None):
    return asyncio.run(answer_candles_question(db, question, page_company))


# --- routing ---------------------------------------------------------------


def test_routing_positivos():
    for q in (
        "¿cómo son las velas de ASTS?",
        "muéstrame las velas japonesas de ASTS",
        "¿hay algún patrón de velas en ASTS?",
        "candlestick de ASTS",
        "gráfico de velas de ASTS",
    ):
        assert candles._CANDLES_ASK_RE.search(q), q


def test_routing_negativos():
    assert not candles._CANDLES_ASK_RE.search("¿qué régimen hay de mercado?")
    assert not candles._CANDLES_ASK_RE.search("¿cómo está ASTS técnicamente?")


def test_none_pregunta_de_concepto(db, monkeypatch):
    _mock_fetch(monkeypatch)
    assert _run(db, "¿qué es un doji en las velas de ASTS?") is None


def test_none_velas_no_bursatiles(db, monkeypatch):
    _mock_fetch(monkeypatch)
    assert _run(db, "¿qué velas compro para el cumpleaños de mi hija en ASTS?") is None


def test_none_sin_compania(db, monkeypatch):
    _mock_fetch(monkeypatch)
    assert _run(db, "¿cómo son las velas?") is None


def test_dos_companias_no_enruta(db, monkeypatch):
    _mock_fetch(monkeypatch)
    db.add(
        Company(
            ticker="MSFT",
            name="Microsoft",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    assert _run(db, "¿cómo son las velas de ASTS y MSFT?") is None


# --- patrones (umbrales exactos) --------------------------------------------


def test_patrones_doji_martillo_envolventes():
    bars = [
        _bar("2026-12-01", "10", "10.5", "9.5", "10.05"),  # doji: cuerpo 0,05 <= 0,1*1,0
        _bar("2026-12-02", "10", "10.2", "9.0", "10.15"),  # martillo: mecha inf 1,0 >= 2*0,15; sup 0,05
        _bar("2026-12-03", "10.2", "10.3", "10.0", "10.1"),  # roja
        _bar("2026-12-04", "10.0", "10.5", "9.9", "10.4"),  # envolvente alcista
        _bar("2026-12-05", "10.6", "10.8", "10.5", "10.7"),  # verde
        _bar("2026-12-08", "10.8", "10.9", "10.3", "10.4"),  # envolvente bajista
    ]
    found = _patterns(bars)
    assert ("2026-12-01", "doji") in found
    assert ("2026-12-02", "martillo") in found
    assert ("2026-12-04", "envolvente alcista") in found
    assert ("2026-12-08", "envolvente bajista") in found


def test_doji_borde_fuera_no_es_doji():
    # Cuerpo 0,2 sobre rango 1,0 (> 10 %): no es doji.
    assert _patterns([_bar("2026-12-01", "10", "10.5", "9.5", "10.2")]) == []


def test_martillo_sin_mecha_larga_no_es_martillo():
    # Mecha inferior 0,2 < 2x cuerpo 0,3.
    assert _patterns([_bar("2026-12-01", "10", "10.4", "9.5", "10.3")]) == []


def test_sin_patrones_lista_vacia():
    bars = [
        _bar("2026-12-01", "10", "10.6", "9.9", "10.5"),
        _bar("2026-12-02", "10.5", "10.9", "10.4", "10.8"),
    ]
    assert _patterns(bars) == []


def test_rango_cero_no_explotan():
    assert _patterns([_bar("2026-12-01", "10", "10", "10", "10")]) == []


# --- respuesta en vivo -------------------------------------------------------


def test_respuesta_en_vivo_con_fecha_y_patrones(db, monkeypatch):
    calls = _mock_fetch(monkeypatch)
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == ["ASTS"]
    assert "velas diarias reales (descargadas ahora mismo de yfinance)" in resp.answer
    assert "Última vela: 2026-12-05" in resp.answer
    assert "envolvente alcista (2026-12-03)" in resp.answer
    assert "doji (2026-12-05)" in resp.answer
    assert resp.confidence == 0.85
    assert resp.llm_trace["path"] == "candles" and resp.llm_trace["provider_calls"] == 0
    mark = db.scalar(
        __import__("sqlalchemy")
        .select(ConnectorState)
        .where(ConnectorState.connector == "yfinance_candles_chat")
    )
    assert mark.metadata_["outcome"] == "ok" and len(mark.metadata_["bars"]) == 5
    assert mark.last_success_at is not None and mark.consecutive_errors == 0


def test_cooldown_sirve_snapshot_declarado(db, monkeypatch):
    calls = _mock_fetch(monkeypatch)
    _run(db, "¿cómo son las velas de ASTS?")
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == ["ASTS"]  # sin segunda descarga
    assert "snapshot guardado el" in resp.answer
    assert "no he vuelto a descargar (cooldown)" in resp.answer
    assert resp.confidence == 0.6


def test_cooldown_con_marca_tz_aware(db, monkeypatch):
    # Postgres devuelve timestamptz tz-aware; la comparación no puede romper.
    calls = _mock_fetch(monkeypatch)
    company = db.query(Company).one()
    db.add(
        ConnectorState(
            tenant_id=1,
            connector="yfinance_candles_chat",
            company_id=company.id,
            last_started_at=datetime.now(UTC) - timedelta(hours=1),
            last_success_at=datetime.now(UTC) - timedelta(hours=1),
            consecutive_errors=0,
            metadata_={"outcome": "ok", "bars": BARS, "captured_at": "2026-12-08T12:00:00+00:00"},
        )
    )
    db.commit()
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == []  # 1h < 12h: cooldown, no refetch
    assert "snapshot guardado el" in resp.answer


def test_marca_antigua_refresca(db, monkeypatch):
    calls = _mock_fetch(monkeypatch)
    company = db.query(Company).one()
    db.add(
        ConnectorState(
            tenant_id=1,
            connector="yfinance_candles_chat",
            company_id=company.id,
            last_started_at=datetime.now(UTC) - timedelta(hours=13),
            consecutive_errors=0,
            metadata_={"outcome": "ok", "bars": BARS[:-1], "captured_at": "2026-12-07T23:00:00+00:00"},
        )
    )
    db.commit()
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == ["ASTS"]  # 13h > 12h: refresca
    assert "descargadas ahora mismo" in resp.answer


# --- fallos: veracidad -------------------------------------------------------


def test_error_sin_snapshot_hueco_declarado(db, monkeypatch):
    _mock_fetch(monkeypatch, error=ConnectionError("sin red"))
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert "No pude obtener las velas reales" in resp.answer
    assert "sin red" in resp.answer
    assert "doji" not in resp.answer
    assert resp.confidence == 0.2
    mark = db.scalar(
        __import__("sqlalchemy")
        .select(ConnectorState)
        .where(ConnectorState.connector == "yfinance_candles_chat")
    )
    assert mark.metadata_["outcome"] == "error" and mark.consecutive_errors == 1


def test_error_con_snapshot_sirve_el_guardado_con_aviso(db, monkeypatch):
    company = db.query(Company).one()
    db.add(
        ConnectorState(
            tenant_id=1,
            connector="yfinance_candles_chat",
            company_id=company.id,
            last_started_at=datetime.now(UTC) - timedelta(hours=13),
            last_success_at=datetime.now(UTC) - timedelta(hours=13),
            consecutive_errors=0,
            metadata_={"outcome": "ok", "bars": BARS, "captured_at": "2026-12-07T23:00:00+00:00"},
        )
    )
    db.commit()
    _mock_fetch(monkeypatch, error=ConnectionError("sin red"))
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert "snapshot guardado el 2026-12-07" in resp.answer
    assert "El intento de actualizar falló: sin red" in resp.answer
    assert "doji (2026-12-05)" in resp.answer  # datos del snapshot, no inventados


def test_serie_vacia_es_hueco_declarado(db, monkeypatch):
    _mock_fetch(monkeypatch, bars=[])
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert "No pude obtener las velas reales (yfinance no devolvió la serie)" in resp.answer


def test_timeout_declarado(db, monkeypatch):
    import time

    def lento(ticker):
        time.sleep(1)
        return list(BARS)

    monkeypatch.setattr(candles, "_fetch_ohlc", lento)
    monkeypatch.setattr(candles, "_CANDLES_TIMEOUT_S", 0.05)
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert "No pude obtener las velas reales" in resp.answer
    mark = db.scalar(
        __import__("sqlalchemy")
        .select(ConnectorState)
        .where(ConnectorState.connector == "yfinance_candles_chat")
    )
    assert mark.metadata_["outcome"] == "timeout"


def test_fetch_nan_salta_la_barra(db, monkeypatch):
    import pandas as pd

    idx = pd.to_datetime(["2026-12-04", "2026-12-05"])
    df = pd.DataFrame(
        {
            "Open": [10.0, float("nan")],
            "High": [10.5, float("nan")],
            "Low": [9.5, float("nan")],
            "Close": [10.2, float("nan")],
            "Volume": [1000, 1000],
        },
        index=idx,
    )

    class _Ticker:
        def __init__(self, symbol):
            pass

        def history(self, **kwargs):
            return df

    import yfinance as yf

    monkeypatch.setattr(yf, "Ticker", _Ticker)
    bars = candles._fetch_ohlc("ASTS")
    assert len(bars) == 1 and bars[0]["d"] == "2026-12-04"


# --- tenant ------------------------------------------------------------------


def test_marca_de_otro_tenant_no_cuenta(db, monkeypatch):
    calls = _mock_fetch(monkeypatch)
    company = db.query(Company).one()
    db.info["tenant_id"] = 2
    db.add(
        ConnectorState(
            tenant_id=2,
            connector="yfinance_candles_chat",
            company_id=company.id,
            last_started_at=datetime.now(UTC),
            consecutive_errors=0,
            metadata_={"outcome": "ok", "bars": BARS, "captured_at": "2026-12-08T13:00:00+00:00"},
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == ["ASTS"]  # no usa el snapshot del tenant 2
    assert "descargadas ahora mismo" in resp.answer


# --- wiring ------------------------------------------------------------------


def test_chat_responde_velas_sin_llm(db, monkeypatch):
    _mock_fetch(monkeypatch)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿cómo son las velas de ASTS?", "portfolio", None, use_jev=False)
    )
    assert "velas diarias reales" in response.answer
    assert response.llm_trace["path"] == "candles"
    assert response.llm_trace["provider_calls"] == 0


def test_wiring_excepcion_no_rompe_el_chat(db, monkeypatch):
    def roto(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(candles, "answer_candles_question", roto)
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿cómo son las velas de ASTS?", "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert response.llm_trace.get("path") != "candles"
    assert db.query(Company).count() == 1


def test_doji_borde_exacto_es_doji():
    # Cuerpo 0,1 == 10 % del rango 1,0: el borde (<=) sí es doji.
    assert _patterns([_bar("2026-12-01", "10", "10.5", "9.5", "10.1")]) == [("2026-12-01", "doji")]


def test_martillo_borde_exacto_es_martillo():
    # Mecha inferior 1,0 == 2x cuerpo 0,5: el borde (>=) sí es martillo.
    assert _patterns([_bar("2026-12-01", "10", "10.6", "9.0", "10.5")]) == [("2026-12-01", "martillo")]


def test_envolvente_alcista_borde_cierre_igual():
    # Cierre 10,2 == apertura previa 10,2 y apertura 10,0 == cierre previo 10,0:
    # los bordes (<=, >=) sí envuelven.
    bars = [
        _bar("2026-12-01", "10.2", "10.25", "9.95", "10.0"),
        _bar("2026-12-02", "10.0", "10.3", "9.9", "10.2"),
    ]
    assert _patterns(bars) == [("2026-12-02", "envolvente alcista")]


def test_envolvente_bajista_borde_apertura_igual():
    # Apertura 10,3 == cierre previo 10,3 y cierre 10,0 == apertura previa 10,0.
    bars = [
        _bar("2026-12-01", "10.0", "10.35", "9.95", "10.3"),
        _bar("2026-12-02", "10.3", "10.4", "9.9", "10.0"),
    ]
    assert _patterns(bars) == [("2026-12-02", "envolvente bajista")]


def test_cooldown_borde_exacto_12h_refresca(db, monkeypatch):
    """Borde exacto: marca de hace EXACTAMENTE el cooldown. Con `<` refresca;
    un `<=` mutado la trataría como fresca y no descargaría."""
    now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(candles, "datetime", _Frozen)
    calls = _mock_fetch(monkeypatch)
    company = db.query(Company).one()
    db.add(
        ConnectorState(
            tenant_id=1,
            connector="yfinance_candles_chat",
            company_id=company.id,
            last_started_at=(now - candles._CANDLES_COOLDOWN).replace(tzinfo=None),
            consecutive_errors=0,
            metadata_={"outcome": "ok", "bars": BARS[:-1], "captured_at": "2026-12-08T00:00:00+00:00"},
        )
    )
    db.commit()
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == ["ASTS"]
    assert "descargadas ahora mismo" in resp.answer


def test_marca_tz_aware_no_utc_normaliza_bien(db, monkeypatch):
    """sqlite devuelve naive, pero Postgres devuelve timestamptz aware (y no
    siempre en UTC). Una marca aware con offset no-UTC no puede romper la
    comparación ni desplazar el cooldown."""
    from datetime import timezone

    calls = _mock_fetch(monkeypatch)
    company = db.query(Company).one()
    aware = (datetime.now(UTC) - timedelta(hours=1)).astimezone(timezone(timedelta(hours=3)))
    fake_mark = SimpleNamespace(
        last_started_at=aware,
        metadata_={"outcome": "ok", "bars": BARS, "captured_at": "2026-12-08T12:00:00+00:00"},
    )
    monkeypatch.setattr(candles, "_candles_mark", lambda *a: fake_mark)
    resp = _run(db, "¿cómo son las velas de ASTS?")
    assert calls == []  # 1h < 12h: cooldown, sin refetch
    assert "snapshot guardado el" in resp.answer


def test_snapshot_recorta_a_las_ultimas_60_barras(db, monkeypatch):
    many = [_bar(f"2026-09-{(i % 28) + 1:02d}", "10", "10.5", "9.5", "10.2") for i in range(70)]
    _mock_fetch(monkeypatch, bars=many)
    _run(db, "¿cómo son las velas de ASTS?")
    mark = db.scalar(
        __import__("sqlalchemy")
        .select(ConnectorState)
        .where(ConnectorState.connector == "yfinance_candles_chat")
    )
    assert len(mark.metadata_["bars"]) == 60
    assert mark.metadata_["bars"][0] == many[10]  # las ÚLTIMAS 60, no las primeras
    assert mark.metadata_["bars"][-1] == many[-1]


def test_fmt_bar_etiquetas_en_ingles():
    line = candles._fmt_bar(BARS[0], True)
    assert " O " in line and " H " in line and " L " in line and " C " in line
    assert "Máx" not in line and "Mín" not in line and " A " not in line
    es = candles._fmt_bar(BARS[0], False)
    assert "Máx" in es and "Mín" in es


def test_wiring_excepcion_hace_rollback_con_sesion_sucia(db, monkeypatch):
    """A4: la sesión llega sucia; el except del wiring debe llamar a
    db.rollback() (pin) y el chat sigue sin arrastrar lo pendiente."""

    def roto(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(candles, "answer_candles_question", roto)
    rollbacks = []
    original_rollback = db.rollback
    monkeypatch.setattr(db, "rollback", lambda: (rollbacks.append(1), original_rollback()))
    db.add(
        Company(
            ticker="DIRTY",
            name="Dirty Co",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    response = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "¿cómo son las velas de ASTS?", "portfolio", None, use_jev=False)
    )
    assert response is not None
    assert rollbacks, "el wiring no hizo rollback"
    assert db.query(Company).filter_by(ticker="DIRTY").count() == 0
    assert db.query(Company).filter_by(ticker="ASTS").count() == 1
