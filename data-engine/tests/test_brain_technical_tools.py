"""Herramienta técnica del Cerebro: lectura del gráfico con los cierres guardados.

Se verifica el enrutado (incluida la pregunta real de Nico, con «asts» en
minúscula), el tono descriptivo sin recomendación, los huecos declarados
(sesiones que faltan, volumen que la fuente no da) y el fail-closed: sin
empresa o sin serie, nada inventado.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core import i18n
from app.models import Company, MarketPrice
from app.models.entities import Base
from app.services import brain_technical_tools
from app.services.brain_technical_tools import answer_technical_question


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def company(db, ticker, name=None):
    row = Company(
        ticker=ticker,
        name=name or ticker + " Inc",
        currency="USD",
        exchange="NASDAQ",
        company_type="operating",
        valuation_model="unassigned",
    )
    db.add(row)
    db.flush()
    return row


def seed_series(db, company, sessions=60, *, volume=1_000_000, adj=False, source="yfinance", ascending=True):
    """Serie de cierres 100, 100.5, ... (0.5 por sesión) hasta hoy."""
    last = date(2026, 12, 8)
    for index in range(sessions):
        close = 100.0 + 0.5 * index if ascending else 200.0 - 0.5 * index
        db.add(
            MarketPrice(
                company_id=company.id,
                date=last - timedelta(days=sessions - 1 - index),
                open=close,
                high=close,
                low=close,
                close=close,
                adj_close=close * 0.98 if adj else None,
                volume=volume,
                source=source,
                quote_currency="USD",
            )
        )
    db.flush()


NICO_QUESTION = "Como ves la composicion del grafico de asts bullish o bearish?"


def test_pregunta_de_nico_enrutada_y_completa(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 210)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert response.model == "deterministic"
    assert response.llm_trace["provider_calls"] == 0
    assert response.llm_trace["path"] == "technical"
    answer = response.answer
    assert "**ASTS · AST SpaceMobile**" in answer
    assert "lectura técnica al cierre del" in answer
    assert "210 sesiones guardadas" in answer
    # Cierres 100..204.5 (0.5 por sesión): SMA20 de 195..204.5 = 199.75,
    # SMA50 de 180..204.5 = 192.25, SMA200 de 105..204.5 = 154.75.
    assert "Cierre: $204.50." in answer
    assert "SMA20 $199.75 (+2,38 % por encima)" in answer
    assert "SMA50 $192.25 (+6,37 % por encima)" in answer
    assert "SMA200 $154.75 (+32,15 % por encima)" in answer
    # Serie siempre al alza: RSI 100, zona de sobrecompra declarada.
    assert "RSI(14): 100,0, en sobrecompra (70)" in answer
    assert "MACD: positiva" in answer
    assert "histograma" in answer
    assert "Rango de las últimas 210 sesiones guardadas (un año completo son 252)" in answer
    assert "Retornos (sesiones bursátiles):" in answer
    assert "Volumen de la última sesión: 1,0M" in answer
    # Veredicto medido: alcista con nota y confianza; nada de disclaimers.
    assert "Veredicto técnico: **alcista**, nota 9,2/10 (6 de 6 señales medidas). Confianza: alta." in answer
    assert "La nota de resultados y la nota de inversión a precio actual no salen del gráfico" in answer
    assert "no una recomendación de inversión" not in answer
    assert "Sin calcular" not in answer  # serie completa: sin huecos
    assert len(response.sources) == 1
    assert response.sources[0]["type"] == "market_price"
    assert "yfinance" in response.sources[0]["title"]
    assert response.sources[0]["url"].startswith("/research/ASTS")


def test_concepto_no_es_medicion(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    assert answer_technical_question(db, "¿qué es el RSI?") is None
    assert answer_technical_question(db, "what is a golden cross") is None
    assert answer_technical_question(db, "¿qué significa MACD?") is None
    # Con empresa nombrada también es concepto: la explica la ruta general.
    assert answer_technical_question(db, "¿qué es el RSI de ASTS?") is None


def test_sin_empresa_y_sin_pagina_devuelve_none(db):
    assert answer_technical_question(db, "¿cómo ves el gráfico de hoy?") is None
    assert answer_technical_question(db, "¿está el mercado bullish o bearish?") is None


def test_no_pregunta_tecnica_devuelve_none(db):
    company(db, "ASTS", "AST SpaceMobile")
    assert answer_technical_question(db, "¿a cómo está ASTS?") is None
    assert answer_technical_question(db, "") is None


def test_varias_empresas_devuelve_none(db):
    company(db, "ASTS", "AST SpaceMobile")
    company(db, "AAPL", "Apple")
    assert answer_technical_question(db, "¿cómo ves el gráfico de ASTS vs AAPL?") is None


def test_empresa_de_la_pagina(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    response = answer_technical_question(db, "¿cómo ves el gráfico?", page_company=asts)
    assert response is not None
    assert "**ASTS · AST SpaceMobile**" in response.answer


def test_sin_serie_respuesta_honesta_sin_inventar(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert response.insufficient_data is True
    assert "todavía no tengo historial diario de precios guardado" in response.answer
    assert "No voy a inventarlo" in response.answer
    assert response.sources == []


def test_serie_solo_seed_no_cuenta(db):
    # Las filas de relleno (source="seed") no son cierres de la fuente: la
    # respuesta honesta es la de ausencia de serie.
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, source="seed")
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert response.insufficient_data is True
    assert "todavía no tengo historial" in response.answer


def test_serie_corta_declara_los_huecos_con_numeros(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 30)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    answer = response.answer
    assert "30 sesiones guardadas" in answer
    # SMA20 y RSI sí; SMA50/200 no, y se dice cuántas hay y cuántas hacen falta.
    assert "SMA20" in answer
    assert "RSI(14)" in answer
    assert "SMA50 (hay 30 sesiones guardadas; hacen falta 50)" in answer
    assert "SMA200 (hay 30 sesiones guardadas; hacen falta 200)" in answer
    # 30 sesiones dan línea MACD pero no señal: se dice, no se oculta.
    assert "la señal no se puede calcular aún (hay 30 sesiones guardadas; hacen falta 34)" in answer
    # El rango declara que no es un año completo.
    assert "últimas 30 sesiones guardadas (un año completo son 252)" in answer


def test_volumen_ausente_declarado_nunca_cero(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, volume=None)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "volumen (la fuente no lo da para este valor)" in response.answer
    assert "Volumen de la última sesión" not in response.answer


def test_serie_ajustada_declarada(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, adj=True)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "cierres ajustados de yfinance" in response.answer
    # Las comparaciones usan la serie ajustada (misma escala): SMA20 de los
    # ajustados (SMA de cierres 124.75 × 0.98 = 122.255 -> $122.25) y el último
    # ajustado es 129.5 × 0.98 (+3,81 %, igual que sin ajustar: el factor es
    # constante). Con el close real (129.5) en la comparación saldría +5,92 %.
    assert "Cierre: $129.50." in response.answer  # el precio mostrado es el real
    assert "SMA20 $122.25 (ajustada, +3,81 % por encima)" in response.answer
    # El rango también compara contra el último ajustado (126.91 = 129.5 ×
    # 0.98, el máximo de la serie): distancia 0,00 %. Con el close real
    # saldría un +2,04 % ficticio contra una escala distinta.
    assert (
        "Rango de las últimas 60 sesiones guardadas (un año completo son 252): $98.00 – $126.91 ajustados;"
        in response.answer
    )
    assert "el cierre está un +0,00 % respecto al máximo" in response.answer


def test_zonas_rsi_en_los_bordes():
    from app.services.brain_technical_tools import _rsi_zone

    assert _rsi_zone(70, False) == "en sobrecompra (70)"
    assert _rsi_zone(69.9, False) == "en zona alta, cerca de sobrecompra (70)"
    assert _rsi_zone(60, False) == "en zona alta, cerca de sobrecompra (70)"
    assert _rsi_zone(59.9, False) == "en zona neutral"
    assert _rsi_zone(40, False) == "en zona baja, cerca de sobreventa (30)"
    assert _rsi_zone(39.9, False) == "en zona baja, cerca de sobreventa (30)"
    assert _rsi_zone(30, False) == "en sobreventa (30)"
    assert _rsi_zone(29.9, False) == "en sobreventa (30)"
    assert _rsi_zone(70, True) == "in overbought territory (70)"
    assert _rsi_zone(50, True) == "in the neutral zone"


def test_sin_cero_negativo_en_porcentajes(db):
    # Cierre una milésima bajo el máximo: la distancia redondea a -0,00 % y se
    # muestra "0,00 %": el signo sería ruido de redondeo, no información.
    asts = company(db, "ASTS", "AST SpaceMobile")
    last = date(2026, 12, 8)
    for index in range(60):
        close = 100.0 + 0.5 * index
        if index == 59:
            close = 129.4999
        db.add(
            MarketPrice(
                company_id=asts.id,
                date=last - timedelta(days=59 - index),
                open=close,
                high=close,
                low=close,
                close=close,
                volume=1_000_000,
                source="yfinance",
                quote_currency="USD",
            )
        )
    db.flush()
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "-0,00" not in response.answer


def test_sin_cero_negativo_renderizado(db):
    # Un histograma casi nulo se redondea a "0,00", nunca "-0,00" (no es un signo).
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "-0,00" not in response.answer
    assert "-0.00" not in response.answer


def test_ingles(db, monkeypatch):
    monkeypatch.setattr(brain_technical_tools, "_english", lambda: True)
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    response = answer_technical_question(db, "How does the ASTS chart look, bullish or bearish?")
    assert response is not None
    assert "technical reading at the close of" in response.answer
    assert (
        "Technical verdict: **bullish**, grade 8.3/10 (5 of 6 signals measured). Confidence: high."
        in response.answer
    )
    assert "not investment advice" not in response.answer
    assert "RSI(14): 100.0, in overbought territory (70)" in response.answer


def test_cabecera_declara_la_fecha_del_ultimo_cierre(db, monkeypatch):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    first_line = response.answer.splitlines()[0]
    assert "al cierre del 8 dic 2026" in first_line
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response_en = answer_technical_question(db, "Is ASTS bullish or bearish right now?")
        assert response_en is not None
        first_line_en = response_en.answer.splitlines()[0]
        assert "at the close of Dec 8, 2026" in first_line_en
    finally:
        i18n.reset_language_scope(token)


def test_volumen_bajo_un_millon_se_escribe_completo(db, monkeypatch):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, volume=750_000)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "Volumen de la última sesión: 750 000" in response.answer
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response_en = answer_technical_question(db, "Is ASTS bullish or bearish right now?")
        assert response_en is not None
        assert "Volume last session: 750,000" in response_en.answer
    finally:
        i18n.reset_language_scope(token)


def test_cierre_cero_queda_fuera_de_la_serie(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    db.add(
        MarketPrice(
            company_id=asts.id,
            date=date(2026, 12, 9),
            open=0.0,
            high=0.0,
            low=0.0,
            close=0.0,
            adj_close=500.0,
            volume=1_000,
            source="yfinance",
            quote_currency="USD",
        )
    )
    db.flush()
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "60 sesiones guardadas" in response.answer
    assert "Cierre: $129.50." in response.answer


def test_cierre_no_finito_queda_fuera_de_la_serie(db):
    # En Postgres un close NaN cumple "> 0" en el SQL: la guarda de Python lo filtra.
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 59)
    db.add(
        MarketPrice(
            company_id=asts.id,
            date=date(2026, 12, 9),
            open=float("inf"),
            high=float("inf"),
            low=float("inf"),
            close=float("inf"),
            adj_close=None,
            volume=1_000,
            source="yfinance",
            quote_currency="USD",
        )
    )
    db.flush()
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert "59 sesiones guardadas" in response.answer
    assert "Cierre: $129.00." in response.answer


def test_serie_guardada_invalida_se_declara(db, monkeypatch):
    # Un ajustado no finito (todos los puntos traen adj_close) invalida la
    # serie en bloque: se declara, no se cae en silencio a la ruta general.
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, adj=True)
    row = db.scalars(select(MarketPrice)).first()
    row.adj_close = float("inf")
    db.flush()
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert response.insufficient_data is True
    assert "no son consistentes" in response.answer
    assert "No voy a inventarla" in response.answer
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        response_en = answer_technical_question(db, "Is ASTS bullish or bearish right now?")
        assert response_en is not None
        assert "not consistent" in response_en.answer
        assert response_en.insufficient_data is True
    finally:
        i18n.reset_language_scope(token)


def test_tendencia_o_grafico_de_fundamentales_no_es_tecnico(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    # «Tendencia», «momentum», «impulso» y «gráfico» con métrica fundamental
    # son de la ruta de datos guardados, no de la lectura del precio.
    assert answer_technical_question(db, "tendencia de los ingresos de ASTS") is None
    assert answer_technical_question(db, "momentum de ventas de ASTS") is None
    assert answer_technical_question(db, "dame el gráfico de ingresos de ASTS") is None
    assert answer_technical_question(db, "ASTS impulso de beneficios") is None


def test_preguntas_puramente_tecnicas_siguen_enrutadas(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    assert answer_technical_question(db, "ASTS bullish o bearish") is not None
    assert answer_technical_question(db, "soporte de ASTS") is not None
    assert answer_technical_question(db, "está ASTS en sobrecompra") is not None
    # Ambiguo sin métrica fundamental: el gráfico del precio es lo habitual.
    assert answer_technical_question(db, "¿cómo ves el gráfico de ASTS?") is not None
    assert answer_technical_question(db, "tendencia de ASTS") is not None


def test_direccion_con_metrica_fundamental_no_es_tecnica(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    # «Alcista»/«bajista» con métrica fundamental: la ruta de datos guardados.
    assert answer_technical_question(db, "tendencia alcista de los ingresos de ASTS") is None
    assert answer_technical_question(db, "ASTS tiene un margen bajista?") is None
    # Resto de fundamentales como exclusión con término ambiguo.
    assert answer_technical_question(db, "momentum del eps de ASTS") is None
    assert answer_technical_question(db, "tendencia del bpa de ASTS") is None
    assert answer_technical_question(db, "gráfico del fcf de ASTS") is None
    assert answer_technical_question(db, "impulso del ebitda de ASTS") is None
    assert answer_technical_question(db, "tendencia de resultados de ASTS") is None


def test_direccion_y_momentum_puros_siguen_enrutados(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60)
    assert answer_technical_question(db, "ASTS alcista") is not None
    assert answer_technical_question(db, "¿está ASTS bajista?") is not None
    assert answer_technical_question(db, "ASTS momentum") is not None
    assert answer_technical_question(db, "impulso de ASTS") is not None


def test_sin_datos_confianza_baja_y_sin_veredicto_firme(db):
    # Con 5 sesiones solo vota el rango: nada de veredicto firme inventado.
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 5)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert (
        "Veredicto técnico: **neutral**, nota 5,8/10 (1 de 6 señales medidas). Confianza: baja."
        in response.answer
    )
    assert "**alcista**" not in response.answer
    assert "**bajista**" not in response.answer


def test_serie_descendente_da_veredicto_bajista(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    seed_series(db, asts, 60, adj=False, ascending=False)
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert (
        "Veredicto técnico: **bajista**, nota 1,7/10 (5 de 6 señales medidas). Confianza: alta."
        in response.answer
    )


def _snapshot_para_veredicto(*, sma=None, rsi=None, macd_hist=None, rango=None):
    from app.services.technical_indicators import MacdResult, RangeResult, TechnicalSnapshot

    return TechnicalSnapshot(
        sessions=60,
        last_date=date(2026, 12, 8),
        last_close=100.0,
        last_series_value=100.0,
        price_field="close",
        sma=sma or {},
        rsi=rsi,
        macd=MacdResult(line=1.0, signal=1.0, histogram=macd_hist),
        range_52w=rango and RangeResult(high=rango[0], low=rango[1], sessions=60),
        returns={},
        volume_avg=None,
        last_volume=None,
    )


def test_serie_plana_da_neutral_y_no_alcista(db):
    asts = company(db, "ASTS", "AST SpaceMobile")
    last = date(2026, 12, 8)
    for index in range(250):
        db.add(
            MarketPrice(
                company_id=asts.id,
                date=last - timedelta(days=249 - index),
                open=100.0,
                high=100.0,
                low=100.0,
                close=100.0,
                adj_close=None,
                volume=1_000_000,
                source="yfinance",
                quote_currency="USD",
            )
        )
    db.flush()
    response = answer_technical_question(db, NICO_QUESTION)
    assert response is not None
    assert (
        "Veredicto técnico: **neutral**, nota 5,0/10 (4 de 6 señales medidas). Confianza: baja."
        in response.answer
    )
    assert "**alcista**" not in response.answer


def test_bordes_del_veredicto():
    from app.services.brain_technical_tools import _technical_score, _verdict_line

    # RSI: 60 suma, 40 resta, en medio no vota.
    snap60 = _snapshot_para_veredicto(rsi=60.0)
    snap40 = _snapshot_para_veredicto(rsi=40.0)
    snap50 = _snapshot_para_veredicto(rsi=50.0)
    assert _technical_score(snap60)[0] == 1
    assert _technical_score(snap40)[0] == -1
    assert _technical_score(snap50)[0] == 0
    # Posición en el rango: 0.9 suma, 0.1 resta, por dentro no vota.
    snap_alto = _snapshot_para_veredicto(rango=(110.0, 10.0))
    assert _technical_score(snap_alto)[0] == 1  # 100 sobre 10..110 = 0.9
    snap_bajo = _snapshot_para_veredicto(rango=(1000.0, 90.9090909090909))
    assert _technical_score(snap_bajo)[0] == -1  # 100 sobre 90.909... = 0.01
    # Borde inferior EXACTO: posición == 0.1 resta (<=); un "<" mutado la dejaría en 0.
    snap_borde = _snapshot_para_veredicto(rango=(1000.0, 0.0))
    assert _technical_score(snap_borde)[0] == -1  # 100 sobre 0..1000 = 0.1 exacto
    snap_medio = _snapshot_para_veredicto(rango=(150.0, 50.0))
    assert _technical_score(snap_medio)[0] == 0
    # Rango plano (high == low) no cuenta como señal medida.
    snap_plano = _snapshot_para_veredicto(rango=(100.0, 100.0))
    assert _technical_score(snap_plano)[1] == 0
    # Etiqueta: -2 es bajista, -1 es neutral.
    snap_m2 = _snapshot_para_veredicto(sma={20: 101.0, 50: 101.0})
    assert _technical_score(snap_m2)[0] == -2
    assert "**bajista**" in _verdict_line(snap_m2, False)
    snap_m1 = _snapshot_para_veredicto(sma={20: 101.0})
    assert _technical_score(snap_m1)[0] == -1
    assert "**neutral**" in _verdict_line(snap_m1, False)
    # Confianza: 3 señales medidas = media, 2 = baja.
    snap_3 = _snapshot_para_veredicto(sma={20: 101.0, 50: 101.0, 200: 101.0})
    assert "Confianza: media" in _verdict_line(snap_3, False)
    snap_2 = _snapshot_para_veredicto(sma={20: 101.0, 50: 101.0})
    assert "Confianza: baja" in _verdict_line(snap_2, False)
    # MACD con histograma None no cuenta como medida.
    snap_sin_macd = _snapshot_para_veredicto(macd_hist=None)
    assert _technical_score(snap_sin_macd)[1] == 0
    # Neutral por votos mezclados (no todos a 0): la confianza sigue la cobertura.
    snap_mix = _snapshot_para_veredicto(
        sma={20: 99.0, 50: 101.0}, rsi=60.0, macd_hist=-1.0, rango=(150.0, 50.0)
    )
    puntos, medidas, votos = _technical_score(snap_mix)
    assert puntos == 0 and medidas == 5 and votos == 4
    assert "Confianza: alta" in _verdict_line(snap_mix, False)
    # El rango de 52 semanas también cuenta como señal cuando es el único
    # voto: nonzero=1, y la confianza es baja por cobertura (1 medida), no
    # por empate a 0. Quitando su incremento de nonzero el test muere.
    solo_rango_alto = _snapshot_para_veredicto(rango=(110.0, 10.0))
    assert _technical_score(solo_rango_alto) == (1, 1, 1)
    assert "Confianza: baja" in _verdict_line(solo_rango_alto, False)
    assert "**neutral**" in _verdict_line(solo_rango_alto, False)
    solo_rango_bajo = _snapshot_para_veredicto(rango=(1000.0, 90.9090909090909))
    assert _technical_score(solo_rango_bajo) == (-1, 1, 1)
    assert "Confianza: baja" in _verdict_line(solo_rango_bajo, False)
    # Cada señal no nula se cuenta también sola (MACD positivo, RSI bajo).
    assert _technical_score(_snapshot_para_veredicto(macd_hist=1.0))[2] == 1
    assert _technical_score(_snapshot_para_veredicto(rsi=40.0))[2] == 1
    # Todo lo medido a 0 (serie plana): confianza baja aunque haya 5 señales.
    snap_ceros = _snapshot_para_veredicto(sma={20: 100.0, 50: 100.0, 200: 100.0}, rsi=50.0, macd_hist=0.0)
    puntos, medidas, votos = _technical_score(snap_ceros)
    assert puntos == 0 and medidas == 5 and votos == 0
    assert "Confianza: baja" in _verdict_line(snap_ceros, False)
