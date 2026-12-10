"""Herramienta de calendario de bolsas del Cerebro: ¿abre tal día?

Se verifica el enrutado (bolsa nombrada, genérica, exclusiones de cuenta y
de nivel), la fecha relativa y explícita, la respuesta con calendario
oficial citado y el fail-closed fuera de rango: nada se adivina.
"""

from __future__ import annotations

from datetime import date, timedelta

from app.core import i18n
from app.services.brain_market_hours_tool import answer_market_hours_question

# Miércoles laborable sin festivo en Madrid, Nueva York ni Londres.
MIDWEEK = date(2026, 12, 9)
SATURDAY = date(2026, 12, 12)
CHRISTMAS = date(2026, 12, 25)
THANKSGIVING_2027 = date(2027, 11, 25)


# --- Enrutado ---------------------------------------------------------------


def test_pregunta_sin_calendario_no_enruta():
    assert answer_market_hours_question("¿cómo está el mercado?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿a cuánto abre la sesión de ASTS?", today=MIDWEEK) is None


def test_nivel_y_cuenta_excluidos():
    # Con divisa de nivel o de operaciones la pregunta es de otra ruta
    # (mutante: si cae la guarda de exclusión, estas enrutarían).
    assert answer_market_hours_question("¿abre hoy el IBEX en puntos?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿abre hoy la venta de mi cartera?", today=MIDWEEK) is None


def test_sin_intencion_de_apertura_no_enruta():
    # Bolsa mencionada sin pedir apertura/cierre/festivo (mutante: si cae
    # la guarda de intención, enrutaría).
    assert answer_market_hours_question("¿qué empresas tiene la bolsa de Madrid?", today=MIDWEEK) is None


# --- Respuestas ---------------------------------------------------------------


def test_dia_laborable_abre_las_tres():
    answer = answer_market_hours_question("¿abre hoy la bolsa?", today=MIDWEEK)
    assert answer is not None
    assert answer.model == "deterministic"
    assert answer.prompt_version == "brain-market-hours-v1"
    assert answer.llm_trace["path"] == "market_hours"
    assert answer.answer.count("abre (día de sesión)") == 3
    assert "Bolsa de Madrid" in answer.answer
    assert "Nueva York (NYSE)" in answer.answer
    assert "Londres (LSE)" in answer.answer
    assert len(answer.sources) == 3
    assert "exchange_calendars" in answer.sources[0]["title"]


def test_fin_de_semana_no_abre():
    answer = answer_market_hours_question("¿abre hoy Wall Street?", today=SATURDAY)
    assert answer is not None
    assert "no abre (fin de semana o festivo oficial)" in answer.answer
    assert "sábado" in answer.answer
    assert len(answer.sources) == 1


def test_festivo_explicito_navidad():
    answer = answer_market_hours_question(
        "¿está abierta la bolsa de Madrid el 25 de diciembre?", today=MIDWEEK
    )
    assert answer is not None
    assert "no abre" in answer.answer
    assert "25 dic 2026" in answer.answer


def test_manana_relativa():
    answer = answer_market_hours_question("¿abre mañana la bolsa?", today=CHRISTMAS - timedelta(days=1))
    assert answer is not None
    # Mañana es Navidad: cerrado en las tres bolsas.
    assert answer.answer.count("no abre") == 3


def test_accion_de_gracias_solo_nueva_york():
    answer = answer_market_hours_question("¿abre la bolsa el 25 de noviembre de 2027?", today=MIDWEEK)
    assert answer is not None
    # Acción de Gracias cierra Nueva York; Madrid y Londres abren.
    lines = answer.answer.splitlines()
    nyse = next(line for line in lines if "NYSE" in line)
    mad = next(line for line in lines if "Madrid" in line)
    assert "no abre" in nyse
    assert "abre (día de sesión)" in mad


def test_fecha_imposible_no_enruta():
    assert answer_market_hours_question("¿abre la bolsa el 31 de febrero?", today=MIDWEEK) is None


def test_fuera_de_rango_no_enruta():
    # Más allá de dos años vista el calendario oficial no llega: fail-closed.
    assert answer_market_hours_question("¿abre la bolsa el 25 de diciembre de 2040?", today=MIDWEEK) is None


def test_respuesta_en_ingles(monkeypatch):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = answer_market_hours_question("is the London exchange open today?", today=SATURDAY)
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "London (LSE)" in answer.answer
    assert "is closed (weekend or official holiday)" in answer.answer
    assert "Saturday" in answer.answer


# --- Cableado en el chat ------------------------------------------------------


def test_cableado_en_chat_service():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "services" / "chat_service.py").read_text()
    assert "answer_market_hours_question" in source


# --- Pins del NO-FAV del auditor (2026-12-10, today=jueves 2026-12-10) --------


def test_referencia_temporal_no_resuelta_fail_closed():
    # Día de la semana, «próximo» o festividad por nombre sin fecha: nunca
    # se responde por hoy con aspecto de oficial.
    assert answer_market_hours_question("¿abre Wall Street el lunes?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿abre la bolsa el próximo viernes?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿abre la bolsa el sábado?", today=MIDWEEK) is None
    assert answer_market_hours_question("is the NYSE open on Thanksgiving?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿abre la bolsa en Navidad?", today=MIDWEEK) is None
    # Control: sin referencia temporal, «hoy» es la lectura natural.
    assert answer_market_hours_question("¿abre la bolsa?", today=MIDWEEK) is not None


def test_fecha_sin_anno_ya_pasada_es_la_proxima():
    # «1 de enero» en diciembre es el próximo 1 de enero, no el de hace 11 meses.
    answer = answer_market_hours_question("¿abre la bolsa el 1 de enero?", today=MIDWEEK)
    assert answer is not None
    assert "2027" in answer.answer
    assert "2026" not in answer.answer


def test_supermercado_y_bonos_no_son_la_bolsa():
    assert answer_market_hours_question("¿abre el supermercado mañana en España?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿abre el mercado de bonos mañana?", today=MIDWEEK) is None


def test_hora_o_estado_actual_no_se_responden_con_el_dia():
    assert answer_market_hours_question("¿a qué hora abre Wall Street?", today=MIDWEEK) is None
    assert answer_market_hours_question("¿está abierta ahora la bolsa de Madrid?", today=MIDWEEK) is None
    # Cada alternativa de la exclusión pineada por separado (NO-FAV no
    # bloqueante de #7398: el mutante que quita horario/now/o'clock vivía).
    assert (
        answer_market_hours_question("¿abre hoy la bolsa de Madrid? ¿qué horario tiene?", today=MIDWEEK)
        is None
    )
    assert answer_market_hours_question("is the stock market open now?", today=MIDWEEK) is None
    assert answer_market_hours_question("is Wall Street open at nine o'clock?", today=MIDWEEK) is None


def test_29_de_febrero_sin_bisiesto_siguiente_fail_closed():
    # Hoy en año bisiesto después del 29-F: el año siguiente no lo es y la
    # fecha no existe; sin ella no se adivina (None), nunca un crash.
    assert answer_market_hours_question("¿abre la bolsa el 29 de febrero?", today=date(2028, 12, 9)) is None
