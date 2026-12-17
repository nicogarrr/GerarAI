"""Historial de ProPicks en el chat (Cerebro): solo lo que devuelve build_track_record.

Cifra ausente = N/D; precio viejo = sin precio actual; SPY solo se compara si
hay serie; menos de 12 snapshots = sin muestra para concluir.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.models import FXRate, MarketPrice
from app.models.benchmark_price import BenchmarkPrice
from app.models.propick_snapshot import PropickSnapshot
from app.services import brain_propicks_track_tool as tool
from app.services.brain_propicks_track_tool import answer_propicks_track_question
from app.services.chat_service import ChatService
from tests.test_propicks_funnel import _company, _db


class _LLMCaido:
    name = "caido"

    async def complete(self, request):
        raise RuntimeError("proveedor caido")


@pytest.fixture
def db():
    with _db() as session:
        yield session


def _snap(db, month, as_of, picks):
    db.add(
        PropickSnapshot(
            month=month,
            as_of=as_of,
            funnel_version="t",
            universe_size=10,
            passed_count=len(picks),
            payload={"params": {}, "picks": picks},
        )
    )
    db.flush()


def _px(db, company, day, close):
    db.add(
        MarketPrice(
            company_id=company.id,
            date=day,
            open=Decimal(close),
            high=Decimal(close),
            low=Decimal(close),
            close=Decimal(close),
            adj_close=Decimal(close),
            volume=1,
            source="yfinance",
        )
    )


def _spy(db, day, close):
    db.add(
        BenchmarkPrice(
            symbol="SPY", date=day, close=Decimal(close), adj_close=Decimal(close), source="yfinance"
        )
    )


def _pick(t, price, day):
    return {"ticker": t, "name": f"{t} Co", "currency": "USD", "score": 80, "price": price, "price_date": day}


def _seed(db, *, spy=True, win_close="120"):
    today = date.today()
    d0 = today - timedelta(days=30)
    win, out = _company("WIN"), _company("OUT")
    db.add_all([win, out])
    db.flush()
    m0, m1 = d0.strftime("%Y-%m"), today.strftime("%Y-%m")
    _snap(
        db,
        m0,
        datetime.combine(d0, datetime.min.time(), UTC),
        [_pick("WIN", 100.0, d0.isoformat()), _pick("OUT", 50.0, d0.isoformat())],
    )
    _snap(db, m1, datetime.combine(today, datetime.min.time(), UTC), [_pick("WIN", 110.0, today.isoformat())])
    _px(db, win, today, win_close)
    _px(db, out, today, "40")
    if spy:
        _spy(db, d0, "500")
        _spy(db, today, "510")
    db.commit()
    return d0, today


def _ask(db, q="¿cómo le ha ido a ProPicks? track record"):
    return answer_propicks_track_question(db, q)


def test_sin_snapshots_dice_que_no_hay_historial(db):
    r = _ask(db)
    assert r.insufficient_data is True
    assert "no hay historial" in r.answer
    assert r.llm_trace["path"] == "propicks_track"


def test_cuenta_activos_salidos_y_superan_a_spy(db):
    _seed(db)
    r = _ask(db)
    assert "3 picks, 2 activos y 1 ya fuera" in r.answer
    # WIN (+20 %) supera a SPY (+2 %); WIN del 2.º mes sin retorno propio comparable aun cuenta si hay dato.
    assert "2 de 3 picks con dato superan a SPY en su propia ventana" in r.answer
    assert "+20,0 %" in r.answer
    assert "-20,0 %" in r.answer  # OUT salio a 40 desde 50


def test_respuesta_normal_tiene_datos(db):
    _seed(db)
    r = _ask(db)
    assert r.insufficient_data is False
    assert r.confidence == 0


def test_pick_por_debajo_de_spy_no_cuenta(db):
    today = date.today()
    d0 = today - timedelta(days=30)
    c = _company("LOW")
    db.add(c)
    db.flush()
    _snap(
        db,
        d0.strftime("%Y-%m"),
        datetime.combine(d0, datetime.min.time(), UTC),
        [_pick("LOW", 100.0, d0.isoformat())],
    )
    _px(db, c, today, "101")
    _spy(db, d0, "500")
    _spy(db, today, "510")
    db.commit()
    assert "0 de 1 picks con dato superan a SPY" in _ask(db).answer


def test_un_snapshot_dice_mes_en_singular(db):
    today = date.today()
    c = _company("ONE")
    db.add(c)
    db.flush()
    _snap(
        db,
        today.strftime("%Y-%m"),
        datetime.combine(today, datetime.min.time(), UTC),
        [_pick("ONE", 10.0, today.isoformat())],
    )
    _px(db, c, today, "11")
    db.commit()
    r = _ask(db)
    assert "(1 mes de historial)" in r.answer
    assert "Con 1 mes de historial no hay muestra" in r.answer


def test_mas_de_cinco_picks_salen_las_cinco_mas_recientes(db):
    today = date.today()
    old = today - timedelta(days=60)
    tickers = [f"T{i}" for i in range(7)]
    cs = [_company(t) for t in tickers]
    db.add_all(cs)
    db.flush()
    _snap(
        db,
        old.strftime("%Y-%m"),
        datetime.combine(old, datetime.min.time(), UTC),
        [_pick("OLD1", 10.0, old.isoformat())],
    )
    _snap(
        db,
        today.strftime("%Y-%m"),
        datetime.combine(today, datetime.min.time(), UTC),
        [_pick(t, 10.0, today.isoformat()) for t in tickers],
    )
    for c in cs:
        _px(db, c, today, "11")
    db.commit()
    r = _ask(db)
    filas = [ln for ln in r.answer.splitlines() if ln.startswith("- ")]
    assert len(filas) == 5
    # Orden: mes de entrada desc y ticker desc (el servicio ordena con reverse=True).
    assert [ln.split()[1] for ln in filas] == ["T6", "T5", "T4", "T3", "T2"]
    assert "T1 " not in r.answer and "OLD1" not in r.answer


def test_pick_fuera_de_usd_lo_dice_con_su_nota(db):
    today = date.today()
    c = _company("EUR1")
    db.add(c)
    db.flush()
    pick = _pick("EUR1", 10.0, today.isoformat())
    pick["currency"] = "EUR"
    pick["currency_note"] = "Cotiza en euros."
    _snap(db, today.strftime("%Y-%m"), datetime.combine(today, datetime.min.time(), UTC), [pick])
    _px(db, c, today, "11")
    # FX fechado de hoy (1 EUR = 1 USD): el retorno se convierte a USD,
    # la misma moneda que SPY, y asi se dice.
    db.add(FXRate(base_currency="EUR", quote_currency="USD", rate=Decimal("1.0"), rate_date=today, source="ECB"))
    db.commit()
    r = _ask(db)
    # Con divisa declarada la nota no aplica: el pipeline solo la emite
    # para divisa NO declarada (propicks_snapshot_service), y el resolver
    # de filas la conserva unicamente si la divisa queda sin resolver.
    assert "Retorno convertido de EUR a USD con FX fechado." in r.answer


def test_pick_en_usd_no_anade_aviso_de_moneda(db):
    _seed(db)
    assert "Retorno convertido" not in _ask(db).answer


def test_sin_spy_no_compara(db):
    _seed(db, spy=False)
    r = _ask(db)
    assert "SPY no tiene serie guardada" in r.answer
    assert "superan a SPY" not in r.answer
    assert "en la misma ventana" not in r.answer


def test_precio_viejo_no_es_retorno_actual(db):
    today = date.today()
    old = today - timedelta(days=40)
    w = _company("OLD")
    db.add(w)
    db.flush()
    _snap(
        db,
        old.strftime("%Y-%m"),
        datetime.combine(old, datetime.min.time(), UTC),
        [_pick("OLD", 10.0, old.isoformat())],
    )
    _px(db, w, today - timedelta(days=20), "12")
    db.commit()
    r = _ask(db)
    assert "sin precio actual (último cierre" in r.answer
    assert "1 picks no tienen retorno comparable en USD" in r.answer
    assert "+20,0 %" not in r.answer


def test_menos_de_12_meses_no_es_muestra(db):
    _seed(db)
    assert "no hay muestra suficiente para concluir" in _ask(db).answer


@pytest.mark.parametrize(("meses", "dice"), [(11, True), (12, False)])
def test_borde_de_12_meses(db, meses, dice):
    today = date.today()
    c = _company("ABC")
    db.add(c)
    db.flush()
    for i in range(meses):
        d = date(2025, 1, 1) + timedelta(days=31 * i)
        _snap(
            db,
            d.strftime("%Y-%m"),
            datetime.combine(d, datetime.min.time(), UTC),
            [_pick("ABC", 10.0, d.isoformat())],
        )
    _px(db, c, today, "11")
    db.commit()
    r = _ask(db)
    assert ("no hay muestra suficiente" in r.answer) is dice
    assert f"{meses} meses de historial" in r.answer


def test_empate_con_spy_no_cuenta_como_superar(db):
    today = date.today()
    d0 = today - timedelta(days=30)
    c = _company("TIE")
    db.add(c)
    db.flush()
    _snap(
        db,
        d0.strftime("%Y-%m"),
        datetime.combine(d0, datetime.min.time(), UTC),
        [_pick("TIE", 100.0, d0.isoformat())],
    )
    _px(db, c, today, "102")
    _spy(db, d0, "500")
    _spy(db, today, "510")
    db.commit()
    r = _ask(db)
    assert "0 de 1 picks con dato superan a SPY" in r.answer


def test_ingles(db, monkeypatch):
    _seed(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    r = _ask(db, "how has ProPicks performed? track record")
    assert "ProPicks track record" in r.answer
    assert "not enough sample" in r.answer


@pytest.mark.parametrize(
    "q",
    [
        "",
        "¿qué salió en ProPicks este mes?",
        "¿qué es ProPicks? historial",
        "mi historial de operaciones",
    ],
)
def test_routing_no_roba_otras_preguntas(db, q):
    _seed(db)
    assert _ask(db, q) is None


def test_compania_nombrada_se_deja_pasar(db):
    _seed(db)
    assert _ask(db, "historial de ProPicks de WIN") is None


def test_wiring_chat_sin_llm(db):
    _seed(db)
    resp = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "track record de ProPicks", "portfolio", None, use_jev=False)
    )
    assert resp.llm_trace["path"] == "propicks_track"


def test_wiring_general_sigue_siendo_la_general(db):
    resp = asyncio.run(
        ChatService(_LLMCaido()).answer(
            db, "¿qué salió en ProPicks este mes?", "portfolio", None, use_jev=False
        )
    )
    assert resp.llm_trace["path"] == "propicks"


def test_wiring_excepcion_hace_rollback(db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("roto")

    import app.services.propicks_track_record_service as svc

    monkeypatch.setattr(svc, "build_track_record", boom)
    resp = asyncio.run(
        ChatService(_LLMCaido()).answer(db, "track record de ProPicks", "portfolio", None, use_jev=False)
    )
    assert resp.llm_trace.get("path") != "propicks_track"


def test_chat_no_sale_a_la_red_por_spy(db, monkeypatch):
    """Sin SPY ingerido el chat no descarga: ni una llamada a la descarga directa."""
    import app.services.portfolio_intelligence_service as pis

    llamadas = []
    monkeypatch.setattr(pis, "_live_benchmark_prices", lambda cutoff: llamadas.append(cutoff) or [])
    _seed(db, spy=False)
    r = _ask(db)
    assert llamadas == []
    assert "SPY no tiene serie guardada" in r.answer


def test_endpoint_conserva_la_descarga_directa(db, monkeypatch):
    """Comportamiento por defecto de build_track_record intacto (GET /propicks/track-record)."""
    import app.services.portfolio_intelligence_service as pis
    from app.services.propicks_track_record_service import build_track_record

    llamadas = []
    monkeypatch.setattr(pis, "_live_benchmark_prices", lambda cutoff: llamadas.append(cutoff) or [])
    _seed(db, spy=False)
    out = build_track_record(db)
    assert len(llamadas) == 1
    assert out["spy"]["source"] == "sin_datos"


def _una_fila(db, *, currency, note, close="11", price_day_offset=0, company_currency="USD", ticker="CUR1"):
    today = date.today()
    c = _company(ticker, currency=company_currency if company_currency is not None else "USD")
    db.add(c)
    db.flush()
    # company_currency="?": ni ISO ni sufijo inequivoco, asi la divisa queda
    # SIN resolver (la columna es NOT NULL y el default repone USD, no hay
    # ficha "vacia" valida) y el resolver cae a "undeclared".
    pick = _pick(ticker, 10.0, today.isoformat())
    pick["currency"] = currency
    if note is not None:
        pick["currency_note"] = note
    _snap(db, today.strftime("%Y-%m"), datetime.combine(today, datetime.min.time(), UTC), [pick])
    if close is not None:
        _px(db, c, today - timedelta(days=price_day_offset), close)
    db.commit()
    return _ask(db)


def test_sin_divisa_pero_con_nota_muestra_la_nota(db):
    # Ni snapshot ni ficha declaran divisa (ni sufijo inequivoco en el
    # ticker): queda sin resolver y la nota es lo unico que se sabe. Ticker
    # propio: CUR1 ya existe en la sesion con divisa USD de otros tests y el
    # resolver tomaria esa ficha.
    r = _una_fila(db, currency=None, note="divisa no declarada", company_currency="?", ticker="CURX9")
    fila = next(ln for ln in r.answer.splitlines() if ln.startswith("- CURX9"))
    assert fila.endswith("divisa no declarada")
    assert "Retorno convertido" not in fila


def test_sin_divisa_y_sin_nota_no_anade_nada(db):
    r = _una_fila(db, currency=None, note=None)
    fila = next(ln for ln in r.answer.splitlines() if ln.startswith("- CUR1"))
    assert "Retorno convertido" not in fila
    assert "divisa" not in fila


def test_usd_con_nota_no_anade_nada(db):
    r = _una_fila(db, currency="USD", note="nota cualquiera")
    assert "nota cualquiera" not in r.answer


def test_fila_sin_precio_actual_no_lleva_aviso_de_moneda(db):
    r = _una_fila(db, currency="EUR", note="Cotiza en euros.", price_day_offset=20)
    fila = next(ln for ln in r.answer.splitlines() if ln.startswith("- CUR1"))
    assert "sin precio actual" in fila
    assert "Retorno convertido" not in fila and "Cotiza" not in fila


def test_fila_sin_dato_de_precio_no_lleva_aviso_de_moneda(db):
    r = _una_fila(db, currency="EUR", note="Cotiza en euros.", close=None)
    fila = next(ln for ln in r.answer.splitlines() if ln.startswith("- CUR1"))
    assert "sin dato de precio" in fila
    assert "Retorno convertido" not in fila and "Cotiza" not in fila


def test_chat_incluye_los_limites_de_medicion_en_espanol(db):
    from app.services.propicks_track_record_service import AVISOS_PIT

    _seed(db)
    r = _ask(db)
    assert "Límites de medición:" in r.answer
    for aviso in AVISOS_PIT:
        assert f"• {aviso}" in r.answer
    # Van antes del cierre «no es una promesa».
    assert r.answer.index("Límites de medición:") < r.answer.index("no una promesa")


def test_chat_incluye_los_limites_de_medicion_en_ingles(db, monkeypatch):
    from app.services.propicks_track_record_service import AVISOS_PIT, AVISOS_PIT_EN

    _seed(db)
    monkeypatch.setattr(tool, "_english", lambda: True)
    r = _ask(db, "how has ProPicks performed? track record")
    assert "Measurement limits:" in r.answer
    for aviso in AVISOS_PIT_EN:
        assert f"• {aviso}" in r.answer
    assert not any(a in r.answer for a in AVISOS_PIT)


def test_sin_snapshots_no_hay_limites_que_contar(db):
    assert "Límites de medición" not in _ask(db).answer
