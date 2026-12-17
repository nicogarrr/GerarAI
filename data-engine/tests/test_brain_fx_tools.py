"""Herramienta de divisas del Cerebro: tipo de cambio oficial del BCE.

Se verifica el enrutado (preguntas de tipo de cambio con una o dos divisas,
conversiones de cantidad, exclusiones de cuenta), la respuesta en vivo con
fuente y fecha citadas, el respaldo del último tipo guardado con aviso de
desfase y el fail-closed: sin tipo en vivo ni guardado, nada inventado.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core import i18n
from app.models import FXRate
from app.models.entities import Base
from app.services import brain_fx_tools


def _freeze_today(monkeypatch: pytest.MonkeyPatch, frozen: date) -> None:
    """Congela date.today() en el servicio y en este módulo de test.

    Mecanismo sin dependencias (el repo no usa freezegun): sustituye el
    símbolo ``date`` por una subclase cuya classmethod today() devuelve la
    fecha fijada. Cubre seed_rate, las aserciones del test y el servicio.
    """

    class FrozenDate(date):
        @classmethod
        def today(cls) -> date:
            return frozen

    monkeypatch.setattr(brain_fx_tools, "date", FrozenDate)
    monkeypatch.setitem(globals(), "date", FrozenDate)

_MONTH_NAME_ES = {
    1: "enero",
    2: "febrero",
    3: "marzo",
    4: "abril",
    5: "mayo",
    6: "junio",
    7: "julio",
    8: "agosto",
    9: "septiembre",
    10: "octubre",
    11: "noviembre",
    12: "diciembre",
}
from app.services.brain_fx_tools import answer_fx_question
from app.services.brain_live_tools import LIVE_FAILURES


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def seed_rate(db, *, base="EUR", quote="USD", rate="0.92", days_ago=1, source="ECB"):
    row = FXRate(
        tenant_id=1,
        base_currency=base,
        quote_currency=quote,
        rate=Decimal(rate),
        rate_date=date.today() - timedelta(days=days_ago),
        source=source,
    )
    db.add(row)
    db.flush()
    return row


@dataclass(frozen=True)
class FakeSnapshot:
    rate_date: date
    rates: dict[str, Decimal]


class FakeECB:
    """Sustituto del cliente BCE: tipos fijos sin red."""

    calls: list[set[str]] = []

    async def conversion_rates(self, *, base_currency: str, quote_currencies: set[str]) -> FakeSnapshot:
        FakeECB.calls.append(set(quote_currencies))
        assert base_currency == "EUR"
        return FakeSnapshot(
            rate_date=date.today(),
            rates={currency: Decimal("0.92") for currency in quote_currencies}
            | {
                "GBP": Decimal("0.86"),
                "JPY": Decimal("0.0066"),
                "CNY": Decimal("0.127"),
                "SEK": Decimal("0.088"),
                "TRY": Decimal("0.026"),
            },
        )


class FailingECB:
    async def conversion_rates(self, *, base_currency: str, quote_currencies: set[str]) -> FakeSnapshot:
        raise RuntimeError("BCE caído en el test")


class DelayedECB(FakeECB):
    """El XML oficial llega atrasado: la fecha del tipo vivo tiene 10 días."""

    async def conversion_rates(self, *, base_currency: str, quote_currencies: set[str]) -> FakeSnapshot:
        snapshot = await super().conversion_rates(base_currency=base_currency, quote_currencies=quote_currencies)
        return FakeSnapshot(rate_date=date.today() - timedelta(days=10), rates=snapshot.rates)


@pytest.fixture
def live_ok(monkeypatch):
    monkeypatch.setattr(brain_fx_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_fx_tools, "ECBClient", FakeECB)
    FakeECB.calls = []


@pytest.fixture
def live_fail(monkeypatch):
    monkeypatch.setattr(brain_fx_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_fx_tools, "ECBClient", FailingECB)


@pytest.fixture
def live_delayed(monkeypatch):
    monkeypatch.setattr(brain_fx_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(brain_fx_tools, "ECBClient", DelayedECB)
    FakeECB.calls = []


# --- Enrutado ---------------------------------------------------------------


def test_pregunta_sin_divisa_no_enruta(db):
    assert asyncio.run(answer_fx_question(db, "¿cómo está el mercado hoy?")) is None


def test_solo_euro_no_enruta_a_nada_raro(db):
    # Con «euro» a secas el par de referencia es EUR/USD: hay respuesta.
    seed_rate(db)
    answer = asyncio.run(answer_fx_question(db, "¿cuánto vale un euro?"))
    assert answer is not None
    assert "EUR" in answer.answer and "USD" in answer.answer


def test_pregunta_de_cuenta_excluida(db):
    # El tipo aplicado a operaciones del tenant lo responde la ruta de
    # cuenta, no esta. Preguntas CON divisa y tipo guardado disponible: si
    # la guarda de exclusión cae (mutante M1), enrutarían y darían cifra.
    seed_rate(db)
    assert (
        asyncio.run(answer_fx_question(db, "¿qué tipo de cambio me aplicaste en mis compras de dólares?"))
        is None
    )
    assert asyncio.run(answer_fx_question(db, "¿qué tipo de cambio usaste en mi cartera en euros?")) is None
    assert (
        asyncio.run(answer_fx_question(db, "what exchange rate did you apply in my dollar purchases?"))
        is None
    )


def test_divisa_sin_intencion_fx_no_enruta(db):
    # Divisa mencionada sin pedir tipo ni conversión: si la guarda de
    # intención cae (mutante M2), enrutaría con el tipo guardado.
    seed_rate(db)
    assert asyncio.run(answer_fx_question(db, "¿qué empresas pagan dividendos en dólares?")) is None


def test_sin_tipo_guardado_y_sin_vivo_no_enruta(db):
    # En APP_ENV=test la consulta en vivo no corre y no hay tipo guardado:
    # fail-closed, la ruta normal sigue.
    assert asyncio.run(answer_fx_question(db, "¿a cómo está el dólar?")) is None


# --- Respaldo guardado (sin salir a red) ------------------------------------


def test_tipo_guardado_euro_dolar(db):
    seed_rate(db)
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el euro-dólar?"))
    assert answer is not None
    assert answer.model == "deterministic"
    assert answer.prompt_version == "brain-fx-v1"
    assert answer.llm_trace["path"] == "fx_saved"
    # 1 EUR = 1/0.92 USD = 1.087 USD; 1 USD = 0.92 EUR.
    assert "1 EUR = 1.087 USD" in answer.answer
    assert "1 USD = 0.92 EUR" in answer.answer
    assert (date.today() - timedelta(days=1)).isoformat() in answer.answer
    assert "BCE" in answer.answer
    assert answer.sources and "eurofxref" in answer.sources[0]["url"]


def test_tipo_guardado_desfasado_no_se_usa(db):
    # Fail-closed: un tipo guardado fuera de la ventana fresca
    # (MAX_FX_AGE_DAYS) no se responde como tipo actual; la pregunta sigue
    # la ruta normal del chat antes que dar un tipo viejo.
    seed_rate(db, days_ago=30)
    assert asyncio.run(answer_fx_question(db, "¿a cómo está el dólar?")) is None


def test_conversion_de_cantidad(db):
    seed_rate(db)
    answer = asyncio.run(answer_fx_question(db, "¿cuántos euros son 100 dólares?"))
    assert answer is not None
    assert "100.00 USD = 92.00 EUR" in answer.answer


def test_fuente_no_bce_se_cita_sin_url(db):
    seed_rate(db, source="manual")
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el dólar?"))
    assert answer is not None
    assert "manual" in answer.answer
    assert answer.sources == []


# --- Consulta en vivo al BCE -------------------------------------------------


def test_en_vivo_euro_dolar(db, live_ok):
    seed_rate(db, rate="0.50", days_ago=1)  # el tipo guardado NO debe usarse habiendo vivo
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el euro dólar?"))
    assert answer is not None
    assert answer.llm_trace["path"] == "fx_live"
    # En vivo: 1 EUR = 1/0.92 USD; el guardado (0.50) no se muestra.
    assert "1 EUR = 1.087 USD" in answer.answer
    assert "0.5" not in answer.answer
    assert "pedido ahora a la fuente" in answer.answer
    assert answer.sources and "eurofxref" in answer.sources[0]["url"]
    assert FakeECB.calls == [{"USD"}]


def test_en_vivo_cruce_sin_euro(db, live_ok):
    answer = asyncio.run(answer_fx_question(db, "cómo está el USD/JPY"))
    assert answer is not None
    # 1 USD = 0.92 EUR; 1 JPY = 0.0066 EUR → 1 USD = 0.92/0.0066 JPY = 139.3939 JPY.
    assert "1 USD = 139.3939 JPY" in answer.answer
    assert FakeECB.calls == [{"USD", "JPY"}]


def test_en_vivo_libra(db, live_ok):
    answer = asyncio.run(answer_fx_question(db, "¿cómo va la libra?"))
    assert answer is not None
    assert "1 GBP = 0.86 EUR" in answer.answer


def test_en_vivo_falla_y_cae_al_guardado(db, live_fail):
    seed_rate(db)
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el dólar?"))
    assert answer is not None
    assert answer.llm_trace["path"] == "fx_saved"
    assert "último tipo oficial guardado" in answer.answer


def test_en_vivo_atrasado_declara_el_desfase(db, live_delayed):
    # El cliente BCE valida fecha ISO y valores pero no la EDAD: si el XML
    # oficial llega atrasado, el tipo vivo viejo se responde con el desfase
    # declarado (avisar en vez de ocultar), no con el cap de 7 días del
    # respaldo guardado.
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el euro-dólar?"))
    assert answer is not None
    assert answer.llm_trace["path"] == "fx_live"
    assert "10 días" in answer.answer
    assert "festivos TARGET" in answer.answer
    assert "pedido ahora a la fuente" in answer.answer


def test_en_vivo_falla_y_sin_guardado_fail_closed(db, live_fail):
    failures: list[str] = []
    token = LIVE_FAILURES.set(failures)
    try:
        assert asyncio.run(answer_fx_question(db, "¿a cómo está el dólar?")) is None
    finally:
        LIVE_FAILURES.reset(token)
    assert failures == ["los tipos de referencia del BCE"]


# --- Inglés ------------------------------------------------------------------


def test_respuesta_en_ingles(db, live_ok, monkeypatch):
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_fx_question(db, "how much is a euro in dollars?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is not None
    assert "official rate of" in answer.answer
    assert "Source: ECB" in answer.answer


def test_tipo_desfasado_tampoco_se_usa_en_ingles(db, monkeypatch):
    seed_rate(db, days_ago=30)
    monkeypatch.setattr(i18n, "language_enabled", lambda: True)
    token = i18n.set_language_scope("en")
    try:
        answer = asyncio.run(answer_fx_question(db, "how is the dollar doing?"))
    finally:
        i18n.reset_language_scope(token)
    assert answer is None


# --- Cableado en el chat ------------------------------------------------------


def test_cableado_en_chat_service():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "services" / "chat_service.py").read_text()
    assert "answer_fx_question" in source


# --- Divisas ampliadas e histórico -------------------------------------------


def test_yuan_reconocido(db, live_ok):
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el yuan?"))
    assert answer is not None
    assert "CNY" in answer.answer
    assert "EUR" in answer.answer


def test_corona_sueca_reconocida(db, live_ok):
    answer = asyncio.run(answer_fx_question(db, "tipo de cambio de la corona sueca"))
    assert answer is not None
    assert "SEK" in answer.answer


def test_codigo_solo_mayusculas(db, live_ok):
    # «try» en minúscula es la palabra inglesa, no la lira turca: no enruta.
    assert asyncio.run(answer_fx_question(db, "try the exchange rate please")) is None
    answer = asyncio.run(answer_fx_question(db, "tipo de cambio TRY"))
    assert answer is not None
    assert "TRY" in answer.answer


def test_historico_usa_tipo_guardado_no_el_vivo(db, live_ok):
    # Con fecha pasada pedida, la consulta en vivo (que solo tiene hoy) NO
    # se usa: responde el último tipo oficial a esa fecha, con ella citada.
    # Fecha Y AÑO explícitos derivados de hoy (pedida 35 días, semilla 40):
    # un «1 de noviembre» fijo rompió el 11-dic al quedar la fecha pedida
    # antes de la semilla, y sin año, entre enero y comienzos de febrero
    # «hoy-35» cae en el año anterior y el parser lo leería como futuro.
    asked = date.today() - timedelta(days=35)
    seed_rate(db, rate="0.95", days_ago=40)
    answer = asyncio.run(
        answer_fx_question(
            db,
            f"¿a cómo estaba el euro-dólar el {asked.day} de {_MONTH_NAME_ES[asked.month]} de {asked.year}?",
        )
    )
    assert answer is not None
    assert answer.llm_trace["path"] == "fx_saved"
    assert (date.today() - timedelta(days=40)).isoformat() in answer.answer
    assert "en o antes de esa fecha" in answer.answer
    # Sin aviso de desfase: el tipo viejo es lo pedido.
    assert "Ojo:" not in answer.answer
    assert FakeECB.calls == []


def test_ayer_es_historico(db):
    seed_rate(db, rate="0.91", days_ago=3)
    answer = asyncio.run(answer_fx_question(db, "¿a cómo estaba el dólar ayer?"))
    assert answer is not None
    assert answer.llm_trace["path"] == "fx_saved"
    assert (date.today() - timedelta(days=3)).isoformat() in answer.answer


def test_historico_sin_tipo_no_enruta(db):
    assert asyncio.run(answer_fx_question(db, "¿a cómo estaba el euro-dólar el 1 de noviembre?")) is None


# --- Pins del NO-FAV del auditor (2026-12-10) --------------------------------


def test_nombre_largo_no_suma_dolar_generico(db, live_ok):
    # «dólares canadienses/australianos» contiene «dólares»: la divisa es
    # una, no dos. El genérico USD dentro del nombre largo se descarta.
    answer = asyncio.run(answer_fx_question(db, "¿cuántos dólares canadienses son 100 euros?"))
    assert answer is not None
    assert "CAD" in answer.answer and "EUR" in answer.answer
    assert "USD" not in answer.answer
    answer = asyncio.run(answer_fx_question(db, "¿a cómo está el dólar australiano?"))
    assert answer is not None
    assert "AUD" in answer.answer and "EUR" in answer.answer
    assert "USD" not in answer.answer


def test_won_verbo_ingles_no_enruta(db, live_ok):
    # «won» suelto es un verbo corriente en inglés, no el won surcoreano.
    assert asyncio.run(answer_fx_question(db, "we won the exchange rate dispute")) is None
    # Con calificador o plural, la divisa sí casa.
    assert asyncio.run(answer_fx_question(db, "¿a cómo está el won surcoreano?")) is not None


def test_fecha_futura_fail_closed(db, live_ok):
    # El tipo oficial de un día futuro no existe: nunca el de hoy.
    tomorrow = date.today() + timedelta(days=5)
    question = f"¿a cómo está el dólar el {tomorrow.day} de {_MONTH_NAME_ES[tomorrow.month]}?"
    assert asyncio.run(answer_fx_question(db, question)) is None


def test_referencia_no_resuelta_fail_closed(db, live_ok):
    assert asyncio.run(answer_fx_question(db, "¿a cómo estaba el dólar el viernes pasado?")) is None
    assert asyncio.run(answer_fx_question(db, "¿a cómo estaba el euro la semana pasada?")) is None
    assert asyncio.run(answer_fx_question(db, "what was the euro rate in 2024?")) is None
    assert asyncio.run(answer_fx_question(db, "¿a cómo estaba el dólar en noviembre?")) is None


def test_fecha_sin_anno_ya_pasada_sin_pasado_verbal(db, live_ok, monkeypatch):
    # «el 3 de enero» dicho en diciembre SIN pasado verbal es el próximo
    # 3 de enero (futuro) → fail-closed. Con «estaba» es el de este año:
    # lo cubre test_historico_usa_tipo_guardado_no_el_vivo. El tipo sembrado
    # tiene más de un año: si el mutante NO rola el año, la fecha cae en
    # 2026-01-03 y respondería con ese tipo viejo (el mutante moriría aquí).
    # Reloj congelado al 10-dic-2026: sin congelar, el propio 3 de enero la
    # fecha literal es HOY (ni pasada ni futura) y el stub vivo responde.
    _freeze_today(monkeypatch, date(2026, 12, 10))
    seed_rate(db, rate="0.85", days_ago=400)
    assert asyncio.run(answer_fx_question(db, "¿a cómo está el dólar el 3 de enero?")) is None


def test_historico_exige_ultimo_tipo_a_la_fecha_pedida(db):
    # Pin del mutante M2 (as_of=hoy): con dos tipos guardados, la histórica
    # responde el último tipo EN O ANTES de la fecha pedida, no el de hoy.
    # Fecha y año explícitos derivados de hoy (mismo motivo que
    # test_historico_usa_tipo_guardado_no_el_vivo: el «20 de noviembre»
    # fijo podría dejar de ser posterior a la semilla de 40 días).
    asked = date.today() - timedelta(days=35)
    seed_rate(db, rate="0.95", days_ago=40)  # único tipo en o antes de la fecha pedida
    seed_rate(db, rate="0.90", days_ago=5)  # posterior a la fecha pedida
    answer = asyncio.run(
        answer_fx_question(
            db,
            f"¿a cómo estaba el euro-dólar el {asked.day} de {_MONTH_NAME_ES[asked.month]} de {asked.year}?",
        )
    )
    assert answer is not None
    assert "1 USD = 0.95 EUR" in answer.answer
    assert (date.today() - timedelta(days=40)).isoformat() in answer.answer
    assert "0.90" not in answer.answer


# --- Residuales del FAV de #7412 (2026-12-10) --------------------------------


def test_fecha_sin_de_antes_del_anno(db, monkeypatch):
    # «el 3 de enero 2025» sin «de» también lee el año. Pin con dos tipos:
    # si el año no se leyera, «estaba» anclaría la fecha a enero de ESTE
    # año y respondería el tipo de jun-2025 en vez del de dic-2024.
    # Reloj congelado al 10-dic-2026 (las fechas del comentario son exactas):
    # sin congelar, desde el 4-ene-2027 la semilla hoy−730 cruza el
    # 3-ene-2025 y ya no queda ningún tipo a la fecha pedida.
    _freeze_today(monkeypatch, date(2026, 12, 10))
    seed_rate(db, rate="0.95", days_ago=730)  # 2024-12-10: único ≤ 2025-01-03
    seed_rate(db, rate="0.90", days_ago=548)  # 2025-06-10
    answer = asyncio.run(answer_fx_question(db, "¿a cómo estaba el euro-dólar el 3 de enero 2025?"))
    assert answer is not None
    assert "1 USD = 0.95 EUR" in answer.answer
    assert (date.today() - timedelta(days=730)).isoformat() in answer.answer
    assert "0.90" not in answer.answer


def test_divisa_en_otra_divisa_sin_cantidad(db, live_ok):
    answer = asyncio.run(answer_fx_question(db, "a canadian dollar in euros"))
    assert answer is not None
    assert "CAD" in answer.answer and "EUR" in answer.answer
    answer = asyncio.run(answer_fx_question(db, "un dólar canadiense en euros"))
    assert answer is not None
    assert "CAD" in answer.answer and "EUR" in answer.answer
    answer = asyncio.run(answer_fx_question(db, "indian rupees to pounds"))
    assert answer is not None
    assert "INR" in answer.answer and "GBP" in answer.answer
    answer = asyncio.run(answer_fx_question(db, "pesos mexicanos en euros"))
    assert answer is not None
    assert "MXN" in answer.answer and "EUR" in answer.answer


def test_divisa_en_divisa_exige_par_inequivoco(db, live_ok):
    # Pins negativos del NO-FAV (2026-12-10): frases que NO son de cambio o
    # con divisas sin soporte no pueden responder un tipo oficial de otro
    # par. Cada una respondía un par inventado antes del arreglo.
    assert asyncio.run(answer_fx_question(db, "we won the game in dollars")) is None
    assert asyncio.run(answer_fx_question(db, "the real estate market in euros")) is None
    assert asyncio.run(answer_fx_question(db, "what is a won in euros")) is None
    assert asyncio.run(answer_fx_question(db, "a rupee in euros")) is None
    assert asyncio.run(answer_fx_question(db, "rupees to pounds")) is None
    assert asyncio.run(answer_fx_question(db, "un real en euros")) is None
    assert asyncio.run(answer_fx_question(db, "un peso en dolares")) is None
    assert asyncio.run(answer_fx_question(db, "a pesos in dollars")) is None
    assert asyncio.run(answer_fx_question(db, "50000 won a euros")) is None


def test_plural_los_wons_surcoreanos(db, live_ok):
    # Residual de #7449: «están LOS wons» no entraba en (el|la) del ASK.
    answer = asyncio.run(answer_fx_question(db, "¿a cómo están los wons surcoreanos?"))
    assert answer is not None
    assert "KRW" in answer.answer and "EUR" in answer.answer
