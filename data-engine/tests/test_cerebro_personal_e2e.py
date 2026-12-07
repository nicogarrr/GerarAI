"""E2E del Cerebro con tus datos: enrutado de intenciones + contexto + anclaje.

Base sembrada con tus tickers reales (``tests/cerebro_seed.py``) y un LLM de
prueba que guarda lo que recibe: así se comprueba QUÉ datos llegan al modelo
(cartera, watchlist con DCA y margen, tesis, avisos, plan) y que la ruta es la
personal, no la abstención «Selecciona la empresa» ni el LLM sin contexto.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.llm import LLMResponse, Message, Usage
from app.services import user_context
from app.services.chat_service import ChatService
from app.services.personal_answer import (
    detect_personal_intent,
    ungrounded_numbers,
    ungrounded_tickers,
)
from tests.cerebro_seed import PORTFOLIO, WATCHLIST, fake_dca_reader, seeded_session


class EchoProvider:
    """LLM de prueba: guarda la petición y contesta con un texto fijo o con eco."""

    name = "echo"

    def __init__(self, reply: str | None = None):
        self.reply = reply
        self.requests: list = []

    @property
    def user_data(self) -> str:
        payload = json.loads(self.requests[-1].messages[-1].content)
        return payload["user_data"]

    async def complete(self, request):
        self.requests.append(request)
        payload = json.loads(request.messages[-1].content)
        # Eco: la primera línea con datos de la watchlist, copiada tal cual.
        text = self.reply
        if text is None:
            line = next(
                (ln for ln in payload["user_data"].splitlines() if ln.startswith("- POOL")),
                payload["user_data"].splitlines()[1],
            )
            text = f"Según tu watchlist: {line.removeprefix('- ')}"
        return LLMResponse(
            message=Message("assistant", text),
            usage=Usage(input_tokens=100, output_tokens=40, total_tokens=140),
            model="echo-model",
            provider="echo",
            request_id="r1",
        )


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(user_context, "default_dca_reader", fake_dca_reader)
    session = seeded_session()
    yield session
    session.close()


def _ask(db, question, provider=None, history=None):
    service = ChatService(provider=provider or EchoProvider())
    return asyncio.run(service.answer(db, question, "portfolio", None, history=history))


# ------------------------------------------------------------ intenciones


@pytest.mark.parametrize(
    "question,kind",
    [
        ("¿qué está barato de mi watchlist?", "barato"),
        ("¿Qué debo comprar hoy?", "barato"),
        ("¿Qué comprar hoy con mi aportación?", "barato"),
        ("¿Qué está barato?", "barato"),
        ("¿dónde meto la aportación de este mes?", "barato"),
        ("¿qué tengo en 4X?", "barato"),
        ("enséñame mi watchlist", "watchlist"),
        ("¿qué riesgo tengo?", "riesgo"),
        ("¿estoy muy concentrado?", "riesgo"),
        ("¿cómo va mi cartera?", "cartera"),
        ("¿cuánto aporto al mes?", "plan"),
        ("¿cuándo se invalidan mis tesis?", "tesis"),
        ("dame mi resumen fiscal", "fiscal"),
        ("¿qué sabes de mí?", "general"),
    ],
)
def test_intenciones_personales(question, kind):
    intent = detect_personal_intent(question)
    assert intent is not None and intent.kind == kind


@pytest.mark.parametrize(
    "question",
    ["¿Qué es el riesgo sistémico?", "Vende mi cartera", "hola", "¿qué es el margen de seguridad?", "precio de ASTS"],
)
def test_no_personales_siguen_su_ruta(question):
    assert detect_personal_intent(question) is None


# ------------------------------------------------------------ e2e


def test_barato_de_mi_watchlist_llega_con_toda_la_watchlist(db):
    provider = EchoProvider()
    resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["path"] == "personal_context"
    assert resp.llm_trace["intent"] == "barato"
    data = provider.user_data
    for ticker in WATCHLIST:
        assert f"- {ticker}" in data
    assert "margen de seguridad +25,0 %, nivel DCA 4X DCA" in data  # POOL
    assert "nivel DCA RECORTE LIGERO" in data  # AAPL
    assert "## Cartera (/portfolio)" in data
    assert "se invalida si:" in data
    # El eco copia una línea del contexto: pasa el anclaje y se muestra tal cual.
    assert resp.llm_trace["grounding"] == "ok"
    assert "POOL" in resp.answer and "+25,0 %" in resp.answer
    assert "no tengo acceso" not in resp.answer.lower()
    assert {s["type"] for s in resp.sources} >= {"watch_item", "position"}


def test_riesgo_usa_cartera_tesis_y_avisos(db):
    provider = EchoProvider(reply="Tu mayor riesgo es la concentración: ASTS pesa 40,0 % (cartera).")
    resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["intent"] == "riesgo"
    data = provider.user_data
    for ticker in PORTFOLIO:
        assert f"- {ticker} (" in data
    assert "ONDS cae un 12 % en una sesión" in data
    assert "Retraso de más de 12 meses" in data  # criterio de invalidación de ASTS
    assert resp.answer.startswith("Tu mayor riesgo")
    assert "salud" not in resp.answer


def test_cifra_inventada_no_se_muestra(db):
    provider = EchoProvider(reply="POOL tiene un margen de seguridad del 41,5 % y es tu mejor compra.")
    resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["fallback_reason"] == "ungrounded"
    assert 41.5 in resp.llm_trace["ungrounded_numbers"]
    assert "41,5" not in resp.answer
    # Respuesta determinista: POOL y KKR con +25,0 % (POOL ajustado a +30,0 %
    # por la compra de insiders); HD +16,7 % solo por screener y ProPicks;
    # AAPL caro; IBRX y CPT sin valor justo.
    assert "- POOL: +25,0 % (ajustado +30,0 %: compras de insiders +5,0 pp) (4X DCA)." in resp.answer
    assert "- KKR: +25,0 % (screener «Valor», ProPicks #2) (2X DCA)." in resp.answer
    assert "- HD: +16,7 % (screener «Valor», ProPicks #1)." in resp.answer
    assert "AAPL -30,0 % (zona de recorte)" in resp.answer
    assert "UNH (3X DCA)" in resp.answer
    assert "IBRX" in resp.answer and "CPT" in resp.answer
    assert "ASTS (recorte fuerte)" in resp.answer


def test_ticker_inventado_no_se_muestra(db):
    provider = EchoProvider(reply="Lo más barato es TSLA, con margen de seguridad +25,0 %.")
    resp = _ask(db, "¿qué está barato?", provider)
    assert resp.llm_trace["fallback_reason"] == "ungrounded"
    assert resp.llm_trace["ungrounded_tickers"] == ["TSLA"]
    assert "TSLA" not in resp.answer


def test_llm_caido_responde_con_datos(db):
    class Down(EchoProvider):
        async def complete(self, request):
            raise RuntimeError("proveedor caído")

    resp = _ask(db, "¿qué riesgo tengo?", Down())
    assert resp.model == "deterministic"
    assert resp.llm_trace["fallback_reason"] == "provider_or_guard_failure"
    # ASTS 40 %; las 3 mayores 40 + 25 + 15 = 80 %.
    assert "ASTS pesa 40,0 % y las 3 mayores suman 80,0 %" in resp.answer
    assert "UBER -7,7 %" in resp.answer and "ONDS -33,3 %" in resp.answer
    assert "Tu tesis de ASTS se invalida si: Retraso de más de 12 meses" in resp.answer
    assert "ONDS cae un 12 %" in resp.answer


def test_cartera_con_posiciones_sigue_el_resumen_determinista(db):
    provider = EchoProvider()
    resp = _ask(db, "¿cómo va mi cartera?", provider)
    assert resp.prompt_version == "portfolio-overview-v1"
    assert provider.requests == []
    assert "Selecciona la empresa" not in resp.answer


def test_cartera_vacia_ya_no_da_selecciona_la_empresa(db):
    from app.models import Position

    db.query(Position).filter(Position.tenant_id == 1).delete()
    db.commit()
    resp = _ask(db, "¿cómo va mi cartera?", EchoProvider(reply="No tienes posiciones guardadas en la cartera."))
    assert resp.llm_trace["path"] == "personal_context"
    assert "Selecciona la empresa" not in resp.answer
    assert "posiciones" in resp.answer


def test_fiscal_solo_si_se_pide_y_sin_watchlist(db):
    provider = EchoProvider(reply="Tu resumen fiscal está en la página de impuestos.")
    resp = _ask(db, "dame mi resumen fiscal", provider)
    assert resp.llm_trace["intent"] == "fiscal"
    assert "## Resumen fiscal (/taxes)" in provider.user_data
    assert "## Watchlist" not in provider.user_data
    plain = EchoProvider()
    _ask(db, "¿qué está barato?", plain)
    assert "Resumen fiscal" not in plain.user_data


def test_invalidacion_de_mis_tesis_lleva_los_criterios(db):
    provider = EchoProvider(reply="Tu tesis de POOL se invalida si el margen bruto baja del 28 % dos trimestres seguidos.")
    resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["intent"] == "tesis"
    assert "El margen bruto baja del 28 % dos trimestres seguidos" in provider.user_data
    assert resp.llm_trace["grounding"] == "ok"


def test_contexto_acotado_y_sin_otros_tenants(db):
    provider = EchoProvider()
    _ask(db, "¿qué sabes de mí?", provider)
    data = provider.user_data
    assert len(data) <= 9000
    assert "SECRET" not in data


def test_sin_motor_dca_lo_dice(db, monkeypatch):
    monkeypatch.setattr(user_context, "default_dca_reader", lambda *a: None)
    provider = EchoProvider(reply="Ningún valor tiene nivel DCA disponible todavía (watchlist).")
    resp = _ask(db, "enséñame mi watchlist", provider)
    assert "nivel DCA no disponible" in provider.user_data
    assert "4X" not in provider.user_data
    assert resp.llm_trace["grounding"] == "ok"


def test_anclaje_formatos():
    ctx = "valor 4.000,00 EUR, margen de seguridad +25,0 %, POOL"
    assert ungrounded_numbers("POOL vale 4.000 EUR con un 25 % de margen", ctx) == []
    assert ungrounded_numbers("margen del 26 %", ctx) == [26.0]
    # Recuentos y años no se anclan: «3 valores», «en 2026».
    assert ungrounded_numbers("3 valores en 2026", ctx) == []
    assert ungrounded_tickers("POOL y KKR", ctx) == ["KKR"]


def test_purchase_question_unifies_saved_dca_with_plan_alerts_and_holdings(db, monkeypatch):
    from dataclasses import replace

    from tests.cerebro_seed import fake_dca_reader
    def uber_four(session, tenant, symbols):
        readings = fake_dca_reader(session, tenant, symbols)
        if "UBER" in readings:
            readings["UBER"] = replace(readings["UBER"], level=4, label="4X DCA")
        return readings
    monkeypatch.setattr(user_context, "default_dca_reader", uber_four)
    provider = EchoProvider(reply="UBER tiene nivel DCA 4X DCA guardado. No es una orden de compra.")
    response = _ask(db, "¿Qué debo comprar hoy?", provider)
    assert response.llm_trace["path"] == "personal_context"
    assert "UBER" in provider.user_data and "4X DCA" in provider.user_data
    for block in ["Cartera", "Watchlist", "Tesis", "Avisos", "Diario", "Plan"]:
        assert block in provider.user_data
    assert "4 €" not in response.answer


def test_named_purchase_question_does_not_bypass_personal_snapshot(db):
    provider = EchoProvider()
    response = _ask(db, "¿Qué debo comprar hoy de UBER con mi aportación?", provider)
    assert response.llm_trace["path"] == "personal_context"
    assert "UBER" in provider.user_data and "Plan" in provider.user_data


def test_saved_purchase_context_works_when_ticker_field_is_explicit(db):
    provider = EchoProvider()
    response = asyncio.run(ChatService(provider=provider).answer(db, "¿Qué debo comprar hoy?", "portfolio", "UBER"))
    assert response.llm_trace["path"] == "personal_context"
    assert "UBER" in provider.user_data and "Watchlist" in provider.user_data


def test_purchase_fallback_keeps_plan_before_bounded_dca_candidates(db):
    from app.services.personal_answer import answer_personal_question
    intent = detect_personal_intent("¿Qué debo comprar hoy?")
    response = asyncio.run(answer_personal_question(db, "¿Qué debo comprar hoy?", intent, None, use_llm=False))
    assert "300,00 EUR" in response.answer
    assert "no cotizaciones en directo" in response.answer
    assert "1 oct 2026" in response.answer


def test_unit_mismatch_probe_8_percent_vs_8_de_octubre():
    from app.services.personal_answer import unit_mismatched_numbers as um

    ctx = "POOL vale 4.000 EUR con un 25 % de margen. Fecha 8 de octubre. Deuda 5 millones."
    assert um("El margen es del 8 %.", ctx) == [8.0]  # el 8 del contexto es una fecha
    assert um("El margen es del 25 %.", ctx) == []
    assert um("POOL vale 4.000 EUR.", ctx) == []
    assert um("POOL vale 4.000 %.", ctx) == [4000.0]  # misma cifra, otra unidad
    assert um("Deuda de 5 mil millones.", ctx) == [5.0]  # escala distinta
    assert um("Deuda de 5 millones.", ctx) == []
    assert um("Deuda de 5 euros.", ctx) == [5.0]
    assert um("Hay 8 valores el 8 de octubre.", ctx) == []  # sin unidad: no se mide


def test_unit_mismatch_unit_words_tolerance_and_signs():
    from app.services.personal_answer import unit_mismatched_numbers as um

    assert um("margen del 25,1 %", "margen 25,0 %") == []  # tolerancia 0,5 %
    assert um("margen del 26 %", "margen 25,0 %") == [26.0]
    assert um("margen de 7 puntos", "subio 7 pp") == []
    assert um("un 9 por ciento", "un 9 %") == []
    assert um("caida del -7 %", "caida del 7 %") == []
    assert um("coste de 3 $", "coste 3 USD") == []
    assert um("coste de 3 dólares", "coste 3 EUR") == []
    assert um("", "") == []
    assert um("margen del 8 %", "") == [8.0]


def test_unit_class_tags_are_stable():
    from app.services.personal_answer import _unit_class

    assert _unit_class("8 %", 2) == "pct"
    assert _unit_class("8 pp", 2) == "pct"
    assert _unit_class("8 puntos", 2) == "pct"
    assert _unit_class("8 por ciento", 2) == "pct"
    assert _unit_class("4 EUR", 2) == "moneda"
    assert _unit_class("4 $", 2) == "moneda"
    assert _unit_class("4 dólares", 2) == "moneda"
    assert _unit_class("5 millones", 2) == "millones"
    assert _unit_class("5 MILLONES", 2) == "millones"
    assert _unit_class("5 mil millones", 2) == "mil millones"
    assert _unit_class("8", 2) is None


def test_unit_mismatch_tolerance_boundary_and_scan_order():
    from app.services.personal_answer import unit_mismatched_numbers as um

    # Justo en el borde de la tolerancia (0,5 % de 25,0 = 0,125): sigue anclada.
    assert um("margen del 25,125 %", "margen 25,0 %") == []
    # Una cifra sin unidad no frena el escaneo de las que vienen despues.
    assert um("Hay 8 valores y un 9 % de riesgo.", "margen 25 %") == [9.0]


def test_unit_mismatch_ignores_unparseable_numbers(monkeypatch):
    import app.services.personal_answer as pa

    monkeypatch.setattr(pa, "_parse_number", lambda _text: None)
    assert pa.unit_mismatched_numbers("8 %", "8 %") == []


def test_unit_mismatch_is_logged_without_changing_acceptance_or_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu mayor riesgo es la concentración: ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"  # la guarda real no cambia
    assert "un 7 % de riesgo extra" in resp.answer
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert msgs == ["cerebro personal: cifra_unidad_no_anclada n=1 modelo=echo-model"]


def test_unit_mismatch_silent_when_every_unit_figure_is_anchored(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu mayor riesgo es la concentración: ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert not [r for r in caplog.records if r.name == "app.services.personal_answer"]


def test_unit_mismatch_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(answer, context_text):
        raise RuntimeError("fallo")

    monkeypatch.setattr(pa, "unit_mismatched_numbers", boom)
    provider = EchoProvider(reply="Tu mayor riesgo es la concentración: ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok" and resp.answer.startswith("Tu mayor riesgo")
    assert any(r.getMessage() == "cerebro personal: medicion_unidades_fallo" for r in caplog.records)


def test_unit_mismatch_absolute_floor_with_small_figures():
    from app.services.personal_answer import unit_mismatched_numbers as um

    # Suelo absoluto 0,011: con cifras pequeñas manda el suelo, no el 0,5 %.
    assert um("margen del 1,01 %", "margen 1 %") == []  # 0,01 <= 0,011: anclada
    assert um("margen del 1,02 %", "margen 1 %") == [1.02]  # 0,02 > 0,011: suelta


def test_unit_mismatch_gbp_gbx_share_currency_class():
    from app.services.personal_answer import unit_mismatched_numbers as um

    assert um("coste de 3 GBX", "coste 3 GBP") == []
    assert um("coste de 3 GBP", "coste 3 EUR") == []
    assert um("coste de 3 GBP", "coste 3 %") == [3.0]


def test_unit_mismatch_sign_is_ignored_in_every_unit_class():
    from app.services.personal_answer import unit_mismatched_numbers as um

    assert um("caída de -7 EUR", "subida de 7 EUR") == []
    assert um("deuda de -5 millones", "deuda de 5 millones") == []
    assert um("deuda de -5 millones", "deuda de 5 mil millones") == [-5.0]


def test_unit_mismatch_log_counts_every_loose_figure(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera), un 7 % de riesgo extra y otro 7 % de colchón.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert msgs == ["cerebro personal: cifra_unidad_no_anclada n=2 modelo=echo-model"]


class NoModelEchoProvider(EchoProvider):
    """Respuesta sin modelo: el log debe caer al literal «llm»."""

    async def complete(self, request):
        resp = await super().complete(request)
        object.__setattr__(resp, "model", None)
        return resp


def test_unit_mismatch_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert msgs == ["cerebro personal: cifra_unidad_no_anclada n=1 modelo=llm"]


def test_unanchored_months_full_names_and_abbreviations():
    from app.services.personal_answer import unanchored_months as unm

    ctx = "POOL vale 4.000 EUR. Próximo hito el 1 oct 2026 y revisión en septiembre."
    assert unm("El hito es el 1 oct 2026.", ctx) == []
    assert unm("El hito llega el 8 de octubre de 2026.", ctx) == []
    assert unm("La revisión es en septiembre.", ctx) == []
    assert unm("El dividendo llega en noviembre.", ctx) == [11]
    assert unm("En enero y noviembre pesan.", ctx) == [1, 11]
    # Un mes al inicio de frase con mayúscula no se mide (se mide de menos).
    assert unm("Enero y noviembre pesan.", ctx) == [11]
    assert unm("Sin fechas en palabra.", ctx) == []
    assert unm("El 3 mar 2027 cotiza el hito.", "hito el 3 de marzo de 2027") == []


def test_unanchored_months_ignores_common_words_and_non_dates():
    from app.services.personal_answer import unanchored_months as unm

    # «mar» sin cifra pegada no es mes; «May» solo cuenta como abreviatura con cifra.
    assert unm("Un mar de dudas sobre la cartera.", "cartera en octubre") == []
    assert unm("Dic lo contrario sin fecha.", "cartera en octubre") == []


def test_unanchored_months_logged_without_changing_acceptance(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera). El próximo hito llega en noviembre.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert "noviembre" in resp.answer
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert msgs == ["cerebro personal: mes_no_anclado n=1 modelo=echo-model"]


def test_unanchored_months_silent_when_every_month_is_anchored(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera), sin fechas en palabra.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert not [r for r in caplog.records if r.name == "app.services.personal_answer"]


def test_unanchored_months_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    import app.services.personal_answer as pa

    def boom(_answer, _context):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "unanchored_months", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera), sin fechas en palabra.")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert any(r.getMessage() == "cerebro personal: medicion_meses_fallo" for r in caplog.records)


def test_unanchored_months_abbreviation_needs_adjacent_year():
    from app.services.personal_answer import unanchored_months as unm

    # Sin año de 4 cifras pegado, la abreviatura no es fecha: no se mide.
    assert unm("El hito fue el 3 mar, sigue en la tesis.", "hito el 3 mar") == []
    assert unm("El hito fue el 3 abr, sigue en la tesis.", "hito el 3 mar") == []
    assert unm("El hito fue el 3 abr 2027, sigue la tesis.", "hito el 3 mar 2027") == [4]
    assert unm("El hito fue el 3 mar 2027, sigue la tesis.", "hito el 3 mar 2027") == []


def test_unanchored_months_proper_nouns_and_english_false_friends():
    from app.services.personal_answer import unanchored_months as unm

    ctx = "cartera en octubre"
    # Nombre propio con mayúscula: no es mes (en es-ES el mes va en minúscula).
    assert unm("Hablé con Julio sobre la cartera.", ctx) == []
    assert unm("Pago a Mayo S.A. registrado en la cuenta.", ctx) == []
    # Sin año pegado, «mar»/«may»/«jun» sueltos no son fecha.
    assert unm("Revenue may 5 percent higher than expected.", ctx) == []
    assert unm("El mar 3 metros más abajo del nivel.", ctx) == []
    assert unm("He has 3 jun notes pending review.", ctx) == []
    # COTA SUPERIOR documentada: «may 2026» inglés (modal + año) cuenta como mes.
    assert unm("It may 2026 be fine after all.", ctx) == [5]


def test_ungrounded_tickers_empty_answer():
    from app.services.personal_answer import ungrounded_tickers

    assert ungrounded_tickers("", "POOL vale 4.000 EUR") == []


def test_unanchored_months_silent_when_month_is_anchored_in_context(db, caplog):
    import logging

    # El contexto semilla trae «1 oct 2026»: «octubre» en la respuesta SI ancla.
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera). El próximo hito es el de octubre.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert not [r for r in caplog.records if "mes_no_anclado" in r.getMessage()]


def test_unanchored_months_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera). El próximo hito llega en noviembre.")
    original = provider.complete

    async def no_model(request):
        resp = await original(request)
        object.__setattr__(resp, "model", None)
        return resp

    provider.complete = no_model
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "mes_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: mes_no_anclado n=1 modelo=llm"]


def test_unit_mismatch_abs_anchors_signed_context_values():
    from app.services.personal_answer import unit_mismatched_numbers as um

    # El signo del valor anclado en el CONTEXTO también se ignora: sin abs()
    # en los anclados, «7 EUR» quedaría suelta contra un contexto «-7 EUR».
    assert um("coste de 7 EUR", "coste -7 EUR") == []
    assert um("coste de -7 EUR", "coste 7 EUR") == []
    assert um("coste de 8 EUR", "coste -7 EUR") == [8.0]


def test_unit_mismatch_gbx_is_currency_not_percent():
    from app.services.personal_answer import unit_mismatched_numbers as um

    assert um("coste de 3 GBX", "coste 3 %") == [3.0]
    assert um("coste de 3 GBX", "coste 3 GBP") == []


def test_unanchored_months_context_matches_case_insensitively():
    from app.services.personal_answer import unanchored_months as unm

    # El CONTEXTO ancla con IGNORECASE: «Octubre 2026» o «MARZO» anclan el
    # mes en minusculas de la respuesta. La respuesta sigue en minusculas.
    assert unm("El hito llega en octubre.", "Próximo hito en Octubre 2026.") == []
    assert unm("Cobro en marzo.", "El dividendo de MARZO ya está.") == []
    # La respuesta con mayuscula no se detecta (falso negativo declarado:
    # se mide de menos, nunca de mas; «Marzo» como nombre propio no es mes).
    assert unm("Cobro en Marzo.", "El dividendo de abril ya está.") == []
    # «Mayo S.A.» en el contexto ancla mayo: solo se mide de menos.
    assert unm("Cobro en mayo.", "Pago a Mayo S.A. pendiente.") == []


def test_unanchored_months_year_edge_cases():
    from app.services.personal_answer import unanchored_months as unm

    # El ano debe ser 19xx/20xx de exactamente 4 cifras: sin (?!\d), «nov 20265»
    # anclaria «nov» por el prefijo «2026»; sin la clase, «nov 3026» anclaria.
    assert unm("nov 20265", "hito en octubre") == []
    assert unm("nov 3026", "hito en octubre") == []
    assert unm("nov 2026", "hito en octubre") == [11]
    # El lookbehind (?<!\w) evita que «septiembre2026» o «xoct 2026» anclen.
    assert unm("xoct 2026", "hito en octubre") == []

def test_budget_estimate_and_record_use_unknown_literal_without_provider_model(db, monkeypatch):
    """Sin modelo en el proveedor: estimate_cost_eur y budget.record reciben el
    literal «unknown» (no otro texto) y la respuesta aceptada fija model=«llm»."""
    from app.models.entities import BudgetUsage
    from app.services.budget import BudgetController

    seen = {}
    orig_estimate = BudgetController.estimate_cost_eur

    def spy_estimate(model, input_tokens, output_tokens):
        seen["model"] = model
        return orig_estimate(model, input_tokens, output_tokens)

    monkeypatch.setattr(BudgetController, "estimate_cost_eur", staticmethod(spy_estimate))
    provider = NoModelEchoProvider(reply="ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    resp = _ask(db, "¿qué riesgo tengo?", provider)
    # or "llm" del return de _response (observable en ChatResponse.model).
    assert resp.model == "llm"
    # or "unknown" en estimate_cost_eur.
    assert seen["model"] == "unknown"
    # or "unknown" en budget.record: la fila de presupuesto escribe «unknown».
    rows = db.query(BudgetUsage).filter_by(workflow="chat_personal").all()
    assert rows and all(r.model == "unknown" for r in rows)


def test_budget_estimate_and_record_use_provider_model_and_tokens(db, monkeypatch):
    """Con modelo en el proveedor: estimate_cost_eur y budget.record reciben
    ese modelo (no otro attr ni None) y la fila fija token_count."""
    from app.models.entities import BudgetUsage
    from app.services.budget import BudgetController

    seen = {}
    orig_estimate = BudgetController.estimate_cost_eur

    def spy_estimate(model, input_tokens, output_tokens):
        seen["args"] = (model, input_tokens, output_tokens)
        return orig_estimate(model, input_tokens, output_tokens)

    monkeypatch.setattr(BudgetController, "estimate_cost_eur", staticmethod(spy_estimate))
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.model == "echo-model"
    assert seen["args"] == ("echo-model", 100, 40)
    rows = db.query(BudgetUsage).filter_by(workflow="chat_personal").all()
    assert rows and all(r.model == "echo-model" and r.token_count == 140 for r in rows)


def test_guard_called_with_english_strict_and_trace_counts_one_provider_call(db, monkeypatch):
    """Fija los kwargs del guard y el trace que llega al cliente:
    english=«strict» (sin él una respuesta en inglés no se rechazaría:
    REASON_ENGLISH en llm_output_guard) y provider_calls=1 en llm_trace."""
    import app.llm.interactive_deadline as deadline_mod

    seen = {}
    real = deadline_mod.complete_with_deadline

    async def spy(provider, request, **kwargs):
        seen.update(kwargs)
        return await real(provider, request, **kwargs)

    monkeypatch.setattr(deadline_mod, "complete_with_deadline", spy)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert seen == {"source": "chat_personal", "english": "strict"}
    assert resp.llm_trace["provider_calls"] == 1
    assert resp.llm_trace["generated"] is True


def test_sign_mismatch_flags_direction_flip_only():
    from app.services.personal_answer import sign_mismatched_numbers as sm

    # Giro de direccion: el valor con signo no ancla pero su negacion si.
    # (Solo signos explicitos: «baja un 8 %» se parsea como 8, sin signo.)
    assert sm("ASTS sube un 8 %.", "ASTS -8 % hoy.") == [8.0]
    assert sm("ASTS -8 %.", "ASTS 8 % hoy.") == [-8.0]
    assert sm("ASTS baja un 8 %.", "ASTS 8 % hoy.") == []  # «baja» no es signo: se mide de menos
    # Mismo signo ancla; signo distinto sin negacion anclada no es esta serie.
    assert sm("ASTS sube un 8 %.", "ASTS 8 % hoy.") == []
    assert sm("ASTS sube un 9 %.", "ASTS -8 % hoy.") == []
    # Cero no tiene signo; sin unidad no se mide; costes: cota superior.
    assert sm("ASTS 0 %.", "ASTS -0 % hoy.") == []
    assert sm("sube 8 puntos de indice general amplio.", "baja 8 % hoy.") == []
    assert sm("El coste es de 7 EUR.", "coste -7 EUR.") == [7.0]  # ruido conocido y declarado
    # Tolerancia de redondeo: la negacion ancla dentro del 0,5 %.
    assert sm("ASTS sube un 8,04 %.", "ASTS -8 % hoy.") == [8.04]
    # Borde exacto de la tolerancia (0,5 % de 100): <= ancla, < no.
    assert sm("ASTS 100,5 %.", "ASTS 100 % y -100,5 % hoy.") == []
    assert sm("ASTS 100,5 %.", "ASTS -100 % hoy.") == [100.5]
    # Tolerancia absoluta 0,011 (no 1,011) cuando el 0,5 % es menor.
    assert sm("ASTS 10,5 %.", "ASTS 10 % y -10,5 % hoy.") == [10.5]
    # Sin unidad se salta aunque la negacion este en el contexto.
    # Ojo: «puntos» SI es unidad (clase pct); con otra palabra no.
    assert sm("hay 8 cosas aqui sin unidad alguna.", "ASTS -8 % hoy.") == []
    # El 1 con unidad tambien se mide (no es cero).
    assert sm("ASTS 1 %.", "ASTS -1 % hoy.") == [1.0]
    # Un valor sin unidad o ya anclado NO frena el escaneo del resto.
    assert sm("hay 3 cosas y ASTS 8 %.", "ASTS -8 % hoy.") == [8.0]
    assert sm("ASTS 5 % y 8 %.", "ASTS 5 % y -8 % hoy.") == [8.0]


def test_sign_mismatch_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS mueve un -40,0 % (cartera) y un 7 % de riesgo extra.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "signo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: signo_no_anclado n=1 modelo=echo-model"]


def test_sign_mismatch_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="ASTS mueve un -40,0 % (cartera) y un 7 % de riesgo extra.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "signo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: signo_no_anclado n=1 modelo=llm"]


def test_sign_mismatch_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "sign_mismatched_numbers", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera) y un 7 % de riesgo extra.")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_signos_fallo" in msgs


def test_currency_mismatch_flags_wrong_currency_only():
    from app.services.personal_answer import currency_mismatched_numbers as cm

    # El valor ancla pero solo con OTRA divisa.
    assert cm("ASTS vale 40 €.", "ASTS vale 40 $.") == [40.0]
    assert cm("ASTS vale 40 $.", "ASTS vale 40 EUR.") == [40.0]
    assert cm("ASTS vale 40 GBX.", "ASTS vale 40 GBP.") == [40.0]
    # Misma divisa ancla; el simbolo y el codigo/palabra equivalen.
    assert cm("ASTS vale 40 €.", "ASTS vale 40 eur.") == []
    assert cm("ASTS vale 40 euros.", "ASTS vale 40 EUR.") == []
    assert cm("ASTS vale 40 dólares.", "ASTS vale 40 $.") == []
    assert cm("ASTS vale 40 usd.", "ASTS vale 40 dólar.") == []
    assert cm("ASTS vale 40 GBP.", "ASTS vale 40 gbp.") == []
    # Sin anclaje de valor con divisa: ya lo cuenta unit_mismatched, no se repite.
    assert cm("ASTS vale 41 €.", "ASTS vale 40 $.") == []
    # El contexto solo ancla para esta serie si trae divisa explicita.
    assert cm("ASTS vale 40 €.", "ASTS vale 40 sin divisa.") == []
    assert cm("ASTS vale 40 €.", "ASTS vale 40 % sin divisa.") == []
    # Sin divisa explicita en la respuesta no se mide esta serie.
    assert cm("ASTS vale 40.", "ASTS vale 40 $.") == []
    # Cero tambien se mide (no tiene signo pero si divisa).
    assert cm("cuesta 0 €.", "cuesta 0 $.") == [0.0]
    # Tolerancia de redondeo: 0,5 % de 40 = 0,2; fuera por redondeo binario.
    assert cm("ASTS vale 40,2 €.", "ASTS vale 40 € y 40,2 $.") == [40.2]
    assert cm("ASTS vale 40,2 €.", "ASTS vale 40,2 €.") == []
    # Un valor ya anclado no frena el escaneo del resto.
    assert cm("ASTS vale 40 € y 7 $.", "ASTS vale 40 € y 7 €.") == [7.0]
    assert cm("ASTS vale 40 $ y 7 $.", "ASTS vale 40 € y 7 €.") == [40.0, 7.0]
    # continue y no break: un valor sin divisa o sin anclaje NO frena el resto.
    assert cm("hay 3 cosas y ASTS vale 40 €.", "ASTS vale 40 $.") == [40.0]
    assert cm("ASTS vale 41 € y 40 $.", "ASTS vale 40 €.") == [40.0]
    # Borde exacto de la tolerancia (0,5 % de 100 = 0,5): <= ancla, < no.
    assert cm("ASTS vale 100,5 €.", "ASTS vale 100 $.") == [100.5]
    assert cm("ASTS vale 100,5 €.", "ASTS vale 100 €.") == []
    # La tolerancia es 0,5 % DEL valor (multiplicar, no dividir).
    assert cm("ASTS vale 2,009 €.", "ASTS vale 2 €.") == []


def test_currency_mismatch_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS cotiza a 46,00 EUR esta semana.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "divisa_no_anclada" in r.getMessage()]
    assert msgs == ["cerebro personal: divisa_no_anclada n=1 modelo=echo-model"]


def test_currency_mismatch_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="ASTS cotiza a 46,00 EUR esta semana.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "divisa_no_anclada" in r.getMessage()]
    assert msgs == ["cerebro personal: divisa_no_anclada n=1 modelo=llm"]


def test_currency_mismatch_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "currency_mismatched_numbers", boom)
    provider = EchoProvider(reply="ASTS cotiza a 46,00 USD esta semana.")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_divisas_fallo" in msgs


def test_currency_mismatch_auditor_survivors():
    from app.services import personal_answer as pa

    cm = pa.currency_mismatched_numbers
    # (1) GBP no es EUR: _currency_class debe distinguir cada divisa.
    assert cm("ASTS vale 40 EUR.", "ASTS vale 40 GBP.") == [40.0]
    assert cm("ASTS vale 40 GBP.", "ASTS vale 40 EUR.") == [40.0]
    assert cm("ASTS vale 40 GBP.", "ASTS vale 40 GBP.") == []
    # (2) El contexto ancla en absoluto: -40 $ ancla 40 EUR (y la divisa
    # distinta lo marca). Sin abs(value) en anchored esto se perderia.
    assert cm("ASTS vale 40 EUR.", "ASTS vale -40 $.") == [40.0]
    assert cm("ASTS vale 40 EUR.", "ASTS vale -40 EUR.") == []
    # (3) value is None no se puede tragar: con _parse_number devolviendo None
    # y divisa presente, la funcion NO debe lanzar (el try/except de
    # answer_personal_question perderia toda la medida en silencio).
    original = pa._parse_number
    pa._parse_number = lambda _raw: None
    try:
        assert cm("ASTS vale 40 EUR.", "ASTS vale 40 EUR.") == []
    finally:
        pa._parse_number = original


def test_currency_class_canonical_codes():
    from app.services.personal_answer import _NUMBER_RE
    from app.services.personal_answer import _currency_class as cc

    def code(text):
        return cc(text, _NUMBER_RE.search(text).end())

    assert code("40 €") == "EUR"
    assert code("40 eur") == "EUR"
    assert code("40 euro") == "EUR"
    assert code("40 euros") == "EUR"
    assert code("40 $") == "USD"
    assert code("40 usd") == "USD"
    assert code("40 dólar") == "USD"
    assert code("40 dolares") == "USD"
    assert code("40 dólares") == "USD"
    assert code("40 gbp") == "GBP"
    assert code("40 GBX") == "GBX"
    # No es divisa: otra unidad o nada.
    assert code("40 %") is None
    assert code("40 puntos") is None
    assert code("40 millones") is None
    assert code("40 ") is None


def test_unanchored_years_flags_only_years_the_context_lacks():
    from app.services.personal_answer import unanchored_years as uy

    # El mes ancla pero el año no: el hueco que mide esta serie.
    assert uy("En octubre 2027 subió.", "En octubre 2026 subió un 8 %.") == [2027]
    # Año anclado en el contexto (cabecera del pack, fechas de cierre...).
    assert uy("En 2026 todo cuadra.", "Datos a 2026-12-03.") == []
    assert uy("El ejercicio 2025 cierra bien.", "Informe fiscal 2025 listo.") == []
    # Varios años: ordenados y sin duplicados.
    assert uy("En 2029 y 2027, otra vez 2029.", "solo 2028 aquí.") == [2027, 2029]
    # Fuera de siglo 19xx/20xx no se mide (se mide de menos, nunca de más).
    assert uy("En 1899 y en 2101.", "sin años.") == []
    # Un año 19xx SÍ se mide (pin anti-colisión con la regex fiscal 20\d{2}).
    assert uy("Desde 1998 no pasaba.", "Datos a 2026-12-03.") == [1998]
    # Sin año de 4 cifras en la respuesta no hay nada que medir.
    assert uy("Este año va bien.", "Datos a 2026-12-03.") == []
    assert uy("", None) == []


def test_unanchored_years_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera) y entre 2026 y 2027 recortaré.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "anyo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: anyo_no_anclado n=1 modelo=echo-model"]


def test_unanchored_years_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="ASTS pesa 40,0 % (cartera) y entre 2026 y 2027 recortaré.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "anyo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: anyo_no_anclado n=1 modelo=llm"]


def test_unanchored_years_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "unanchored_years", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_anyos_fallo" in msgs


def test_superlative_weight_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import superlative_weight_mismatch as swm

    pack = "- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR.\n- BN (Brookfield), peso 25,0 %, valor 2.500,00 EUR."
    # Atribución falsa: BN no es la mayor posición.
    assert swm("Tu mayor posición es BN con un 40,0 %.", pack) == ["BN"]
    assert swm("El mayor peso lo tiene BN, con diferencia.", pack) == ["BN"]
    # Atribución correcta ancla; el riesgo no es peso y no se mide.
    assert swm("Tu mayor posición es ASTS con un 40,0 %.", pack) == []
    assert swm("Tu mayor riesgo es BN según el registro.", pack) == []
    # Ticker atribuido que el pack no pesa: no se juzga aquí.
    assert swm("Tu mayor posición es GOOG con un 40,0 %.", pack) == []
    # Pack sin líneas de posición: no ancla.
    assert swm("Tu mayor posición es BN con un 40,0 %.", "sin posiciones aquí") == []
    # Empate: cualquiera de los dos es la mayor.
    tied = "- ASTS (AST SpaceMobile), peso 40,0 %.\n- BN (Brookfield), peso 40,0 %."
    assert swm("Tu mayor posición es BN con un 40,0 %.", tied) == []
    # Borde exacto de la tolerancia (0,5 % de 100 = 0,5): > marca, = no.
    edge = "- ASTS (AST SpaceMobile), peso 100,0 %.\n- BN (Brookfield), peso 99,5 %."
    assert swm("Tu mayor posición es BN aquí y ahora.", edge) == []
    over = "- ASTS (AST SpaceMobile), peso 100,0 %.\n- BN (Brookfield), peso 99,4 %."
    assert swm("Tu mayor posición es BN aquí y ahora.", over) == ["BN"]
    # Una afirmación mala no frena el escaneo del resto.
    assert swm("Tu mayor posición es BN y tu mayor peso es ASTS.", pack) == ["BN"]
    assert swm("Tu mayor posición es BN y tu mayor peso es BN.", pack) == ["BN", "BN"]


def test_superlative_weight_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu mayor posición es BN con un 40,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "superlativo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: superlativo_no_anclado n=1 modelo=echo-model"]


def test_superlative_weight_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu mayor posición es BN con un 40,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "superlativo_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: superlativo_no_anclado n=1 modelo=llm"]


def test_superlative_weight_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "superlative_weight_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_superlativos_fallo" in msgs


def test_extreme_pnl_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import extreme_pnl_mismatch as epm

    pack = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L +1.500,00 EUR (+60,0 %), precio 46,00 USD.\n"
            "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -200,00 EUR (-33,3 %), precio 1,55 USD.")
    # Atribuciones falsas: ASTS no es la peor ni ONDS la mejor.
    assert epm("Tu peor posición es ASTS con un P&L de -33,3 %.", pack) == ["ASTS"]
    assert epm("Tu mejor posición es ONDS, con diferencia.", pack) == ["ONDS"]
    # Atribuciones correctas anclan.
    assert epm("Tu peor posición es ONDS con un P&L de -33,3 %.", pack) == []
    assert epm("Tu mejor posición es ASTS con un P&L de +60,0 %.", pack) == []
    # Ticker sin P&L en el pack: no se juzga aquí.
    assert epm("Tu peor posición es GOOG con un P&L de -33,3 %.", pack) == []
    # Pack sin líneas de P&L: no ancla.
    assert epm("Tu peor posición es ASTS con un P&L de -33,3 %.", "sin posiciones") == []
    # Empate al peor: cualquiera de los dos vale.
    tied = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L -100,00 EUR (-10,0 %).\n"
            "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -40,00 EUR (-10,0 %).")
    assert epm("Tu peor posición es ONDS con un P&L de -10,0 %.", tied) == []
    # Borde exacto de la tolerancia (0,5 % de 100 = 0,5): > marca, = no.
    edge = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L -100,00 EUR (-100,0 %).\n"
            "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -99,00 EUR (-99,5 %).")
    assert epm("Tu peor posición es ONDS aquí y ahora.", edge) == []
    over = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L -100,00 EUR (-100,0 %).\n"
            "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -99,00 EUR (-99,4 %).")
    assert epm("Tu peor posición es ONDS aquí y ahora.", over) == ["ONDS"]
    # Una afirmación mala no frena el escaneo del resto.
    assert epm("Tu peor posición es ASTS y tu mejor posición es ONDS.", pack) == ["ASTS", "ONDS"]
    # La tolerancia de «mejor» se mide contra abs(top), no abs(bottom): con
    # top +60,0 y bottom -1,0, un gap de 0,15 puntos NO marca (0,005*60 = 0,3).
    topspan = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L +1.500,00 EUR (+60,0 %).\n"
               "- MID (Mid Cap), peso 39,0 %, valor 3.900,00 EUR, P&L +1.495,00 EUR (+59,85 %).\n"
               "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -4,00 EUR (-1,0 %).")
    assert epm("Tu mejor posición es MID.", topspan) == []
    assert epm("Tu mejor posición es ONDS.", topspan) == ["ONDS"]
    # continue y no break: un ticker sin P&L en el pack NO frena el resto.
    assert epm("Tu peor posición es GOOG y tu mejor posición es ONDS.", pack) == ["ONDS"]


def test_extreme_pnl_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu peor posición es ASTS con un P&L de -33,3 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "extremo_pnl_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: extremo_pnl_no_anclado n=1 modelo=echo-model"]


def test_extreme_pnl_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu peor posición es ASTS con un P&L de -33,3 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "extremo_pnl_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: extremo_pnl_no_anclado n=1 modelo=llm"]


def test_extreme_pnl_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "extreme_pnl_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_extremos_fallo" in msgs


def test_sector_claim_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import sector_claim_mismatch as scm

    pack = ("- Peso por sector: Communication Services 40,0 %; Industrials 28,0 %; "
            "Financials 25,0 %; Information Technology 4,0 %.")
    # Atribución falsa: Financials no es el mayor sector.
    assert scm("Tu mayor sector es Financials con un 40,0 %.", pack) == ["Financials"]
    # Atribución correcta ancla, con nombre de varias palabras.
    assert scm("Tu mayor sector es Communication Services con un 40,0 %.", pack) == []
    # Sector que el pack no nombra: no se juzga aquí.
    assert scm("Tu mayor sector es Utilities con un 40,0 %.", pack) == []
    # Pack sin línea de sectores: no ancla.
    assert scm("Tu mayor sector es Financials.", "sin sectores aquí") == []
    # Empate: cualquiera de los dos es el mayor.
    tied = "- Peso por sector: Communication Services 40,0 %; Financials 40,0 %."
    assert scm("Tu mayor sector es Financials.", tied) == []
    # Borde exacto de la tolerancia (0,5 % de 100 = 0,5): > marca, = no.
    edge = "- Peso por sector: Communication Services 100,0 %; Financials 99,5 %."
    assert scm("Tu mayor sector es Financials.", edge) == []
    over = "- Peso por sector: Communication Services 100,0 %; Financials 99,4 %."
    assert scm("Tu mayor sector es Financials.", over) == ["Financials"]
    # Una afirmación mala no frena el escaneo del resto.
    assert scm("Tu mayor sector es Financials y tu mayor sector es Industrials.", pack) == ["Financials", "Industrials"]
    # Un sector que el pack no nombra NO frena el resto.
    assert scm("Tu mayor sector es Utilities y tu mayor sector es Financials.", pack) == ["Financials"]
    # Variantes fuera del patrón estrecho: no se miden.
    assert scm("Tu menor sector es Financials.", pack) == []
    assert scm("Tu mayor posición es Financials.", pack) == []
    assert scm("El sector más grande es Financials.", pack) == []


def test_sector_claim_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu mayor sector es Financials con un 40,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "sector_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: sector_no_anclado n=1 modelo=echo-model"]


def test_sector_claim_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu mayor sector es Financials con un 40,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "sector_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: sector_no_anclado n=1 modelo=llm"]


def test_sector_claim_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "sector_claim_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_sectores_fallo" in msgs


def test_watchlist_cheapest_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import watchlist_cheapest_mismatch as wcm

    pack = ("- KKR (KKR & Co.), cierre 120,00 USD (24 oct 2026), valor justo 160,00 USD (Tesis publicada v2), margen de seguridad +25,0 %.\n"
            "- POOL (Pool Corporation), cierre 300,00 USD (24 oct 2026), valor justo 400,00 USD (Tesis publicada v2), margen de seguridad +25,0 %.\n"
            "- AAPL (Apple), cierre 260,00 USD (24 oct 2026), valor justo 200,00 USD (Tesis publicada v2), margen de seguridad -30,0 %.\n"
            "- IBRX: aún sin ficha en GerarAI (sin precio ni valor justo); nivel DCA 1X DCA.")
    # Atribución falsa: AAPL no es lo más barato (margen -30,0 %).
    assert wcm("Lo más barato de tu watchlist es AAPL con un margen del +25,0 %.", pack) == ["AAPL"]
    assert wcm("La más barata de tu watchlist es AAPL.", pack) == ["AAPL"]
    # Empate al margen máximo: KKR y POOL anclan.
    assert wcm("Lo más barato es KKR.", pack) == []
    assert wcm("Lo más barato es POOL.", pack) == []
    # Ticker sin margen parseable en el pack: no se juzga aquí.
    assert wcm("Lo más barato es IBRX.", pack) == []
    # Pack sin líneas de margen: no ancla.
    assert wcm("Lo más barato es AAPL.", "sin watchlist aquí") == []
    # Borde exacto de la tolerancia (0,5 % de 100 = 0,5): > marca, = no.
    edge = ("- KKR (KKR & Co.), margen de seguridad +100,0 %.\n"
            "- AAPL (Apple), margen de seguridad +99,5 %.")
    assert wcm("Lo más barato es AAPL.", edge) == []
    over = ("- KKR (KKR & Co.), margen de seguridad +100,0 %.\n"
            "- AAPL (Apple), margen de seguridad +99,4 %.")
    assert wcm("Lo más barato es AAPL.", over) == ["AAPL"]
    # Máximo negativo: el mejor margen es el menos malo.
    neg = ("- AAA (A), margen de seguridad -5,0 %.\n"
           "- BBB (B), margen de seguridad -30,0 %.")
    assert wcm("Lo más barato es BBB.", neg) == ["BBB"]
    assert wcm("Lo más barato es AAA.", neg) == []
    # Un ticker sin margen en el pack NO frena el escaneo del resto.
    assert wcm("Lo más barato es IBRX y la más barata es AAPL.", pack) == ["AAPL"]
    # Variantes fuera del patrón estrecho: no se miden.
    assert wcm("Lo más caro de tu watchlist es AAPL.", pack) == []
    assert wcm("El mejor margen es el de AAPL.", pack) == []
    assert wcm("Lo más barato es Pool Corporation.", pack) == []


def test_watchlist_cheapest_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Lo más barato de tu watchlist es AAPL con un margen de seguridad del +25,0 % (watchlist).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "barato_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: barato_no_anclado n=1 modelo=echo-model"]


def test_watchlist_cheapest_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Lo más barato de tu watchlist es AAPL con un margen de seguridad del +25,0 % (watchlist).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "barato_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: barato_no_anclado n=1 modelo=llm"]


def test_watchlist_cheapest_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "watchlist_cheapest_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_barato_fallo" in msgs


def test_extreme_pnl_variants_stay_outside_the_narrow_pattern():
    from app.services.personal_answer import extreme_pnl_mismatch as epm

    pack = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L +1.500,00 EUR (+60,0 %).\n"
            "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -200,00 EUR (-33,3 %).")
    # El patrón es estrecho por construcción («peor/mejor posición»): las
    # variantes con «pérdida» u otros sustantivos quedan fuera y NO se miden.
    assert epm("Tu peor pérdida es ASTS con un -33,3 %.", pack) == []
    assert epm("Tu mayor pérdida es ASTS.", pack) == []
    assert epm("Tu peor inversión es ASTS.", pack) == []
    assert epm("ONDAS es tu peor posición.", pack) == []


def test_dca_level_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import dca_level_mismatch as dlm

    pack = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L +1.500,00 EUR (+60,0 %), precio 46,00 USD, nivel DCA RECORTE FUERTE (1 oct 2026).\n"
            "- UBER (Uber Technologies), peso 12,0 %, valor 1.200,00 EUR, P&L -100,00 EUR (-7,7 %), precio 69,00 USD, nivel DCA 1X DCA (1 oct 2026).\n"
            "- POOL (Pool Corporation), cierre 300,00 USD (24 oct 2026), valor justo 400,00 USD (Tesis publicada v2), margen de seguridad +25,0 %, nivel DCA 4X DCA (1 oct 2026).\n"
            "- KKR (KKR & Co.), cierre 120,00 USD (24 oct 2026), valor justo 160,00 USD (Tesis publicada v2), margen de seguridad +25,0 %, nivel DCA 2X DCA (en formación) (1 oct 2026).\n"
            "- BABA (Alibaba Group), peso 3,0 %, valor 300,00 EUR, P&L -100,00 EUR (-25,0 %), precio 34,50 USD, sin nivel DCA evaluado.")
    # Atribuciones falsas: UBER no está en 4X DCA ni ASTS ni KKR.
    assert dlm("UBER tiene nivel 4X DCA.", pack) == ["UBER"]
    assert dlm("ASTS está en 4X DCA.", pack) == ["ASTS"]
    assert dlm("KKR tiene nivel 4X DCA.", pack) == ["KKR"]
    # Atribuciones correctas anclan («en formación» queda fuera de la etiqueta).
    assert dlm("UBER tiene nivel DCA 1X DCA.", pack) == []
    assert dlm("ASTS está en RECORTE FUERTE.", pack) == []
    assert dlm("KKR tiene nivel 2X DCA.", pack) == []
    # Etiqueta que el pack no usa: no se juzga aquí.
    assert dlm("POOL está en RECORTE LIGERO.", pack) == []
    # Ticker sin nivel evaluado en el pack: no se juzga aquí.
    assert dlm("GOOG tiene nivel 4X DCA.", pack) == []
    assert dlm("BABA tiene nivel 4X DCA.", pack) == []
    # Pack sin niveles: no ancla.
    assert dlm("UBER tiene nivel 4X DCA.", "sin niveles aquí") == []
    # Una afirmación mala no frena el escaneo del resto.
    assert dlm("UBER tiene nivel 4X DCA y ASTS está en 4X DCA.", pack) == ["UBER", "ASTS"]
    # Un ticker no juzgable NO frena el resto.
    assert dlm("GOOG tiene nivel 4X DCA y UBER tiene nivel 4X DCA.", pack) == ["UBER"]
    # Variantes fuera del patrón estrecho: no se miden.
    assert dlm("UBER no tiene nivel DCA evaluado.", pack) == []
    assert dlm("El 4X DCA de POOL es reciente.", pack) == []
    assert dlm("UBER sigue en 4X DCA.", pack) == []
    # El caso «sigue en» usa una etiqueta INCORRECTA a propósito: si el
    # patrón se ensancha a «sigue en», el mutante muere aquí.
    assert dlm("UBER sigue en 1X DCA.", pack) == []


def test_dca_level_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="UBER tiene nivel DCA RECORTE FUERTE (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "nivel_dca_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: nivel_dca_no_anclado n=1 modelo=echo-model"]


def test_dca_level_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="UBER tiene nivel DCA RECORTE FUERTE (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "nivel_dca_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: nivel_dca_no_anclado n=1 modelo=llm"]


def test_dca_level_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "dca_level_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_niveles_dca_fallo" in msgs


def test_extreme_pnl_pack_accepts_any_consistent_base_currency():
    from app.services.personal_answer import extreme_pnl_mismatch as epm

    # Cartera con base USD: money_es imprime el código tal cual.
    usd = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 USD, P&L +1.500,00 USD (+60,0 %).\n"
           "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 USD, P&L -200,00 USD (-33,3 %).")
    assert epm("Tu peor posición es ASTS con un P&L de -33,3 %.", usd) == ["ASTS"]
    assert epm("Tu peor posición es ONDS con un P&L de -33,3 %.", usd) == []
    assert epm("Tu mejor posición es ASTS con un P&L de +60,0 %.", usd) == []
    # Otra base de tres letras también casa.
    gbp = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 GBP, P&L +1.500,00 GBP (+60,0 %).\n"
           "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 GBP, P&L -200,00 GBP (-33,3 %).")
    assert epm("Tu peor posición es ASTS.", gbp) == ["ASTS"]
    # Divisa inconsistente dentro de la línea (valor EUR, P&L USD): no parsea,
    # el ticker no se juzga. La segunda línea (EUR consistente) hace el caso
    # discriminante: si la retroreferencia cae, ASTS parsea y se marca.
    mixed = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 EUR, P&L +1.500,00 USD (+60,0 %).\n"
             "- ONDS (Ondas Holdings), peso 4,0 %, valor 400,00 EUR, P&L -200,00 EUR (-33,3 %).")
    assert epm("Tu peor posición es ASTS.", mixed) == []
    assert epm("Tu peor posición es ONDS.", mixed) == []
    # «¿divisa?» (sin código) no casa: el ticker no se juzga.
    unknown = "- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000,00 ¿divisa?, P&L +1.500,00 ¿divisa? (+60,0 %)."
    assert epm("Tu peor posición es ASTS.", unknown) == []


def test_thesis_rating_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import thesis_rating_mismatch as trm

    pack = ("- POOL v2: estado publicada, rating compra; valor esperado 400,00 USD; hipótesis: Tesis de POOL.\n"
            "- ASTS v2: estado publicada, rating compra; valor esperado 60,00 USD.\n"
            "- KKR v1: estado borrador, rating mantener; sin criterios de invalidación escritos.")
    # Atribuciones falsas: POOL y ASTS están en compra, KKR en mantener.
    assert trm("Tu tesis de POOL tiene rating venta.", pack) == ["POOL"]
    assert trm("KKR tiene rating venta.", pack) == ["KKR"]
    # Atribuciones correctas anclan, con y sin «de».
    assert trm("POOL tiene rating compra.", pack) == []
    assert trm("KKR tiene rating de mantener.", pack) == []
    # Ticker sin tesis en el pack: no se juzga aquí.
    assert trm("GOOG tiene rating venta.", pack) == []
    # Etiqueta fuera del vocabulario canónico: no se juzga aquí.
    assert trm("POOL tiene rating especulativo.", pack) == []
    # Pack sin líneas de tesis: no ancla.
    assert trm("POOL tiene rating venta.", "sin tesis aquí") == []
    # Una afirmación mala no frena el escaneo del resto.
    assert trm("POOL tiene rating venta y ASTS tiene rating venta.", pack) == ["POOL", "ASTS"]
    # Un ticker no juzgable NO frena el resto.
    assert trm("GOOG tiene rating venta y POOL tiene rating venta.", pack) == ["POOL"]
    # Variantes fuera del patrón estrecho: no se miden.
    assert trm("El rating de POOL es venta.", pack) == []
    assert trm("POOL tiene rating VENTA.", pack) == []
    assert trm("ASTS mantiene rating compra tras la revisión.", pack) == []


def test_thesis_rating_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu tesis de POOL tiene rating venta y valor esperado 400,00 USD (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "rating_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: rating_no_anclado n=1 modelo=echo-model"]


def test_thesis_rating_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu tesis de POOL tiene rating venta y valor esperado 400,00 USD (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "rating_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: rating_no_anclado n=1 modelo=llm"]


def test_thesis_rating_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "thesis_rating_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_ratings_fallo" in msgs


def test_thesis_status_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import thesis_status_mismatch as tsm

    pack = ("- POOL v2: estado publicada, rating compra; valor esperado 400,00 USD.\n"
            "- ASTS v2: estado publicada, rating compra; valor esperado 60,00 USD.\n"
            "- KKR v1: estado en revisión, rating mantener; sin criterios de invalidación escritos.")
    # Atribuciones falsas: POOL y ASTS están publicadas.
    assert tsm("Tu tesis de POOL está en estado borrador.", pack) == ["POOL"]
    assert tsm("ASTS está en estado desactualizada.", pack) == ["ASTS"]
    assert tsm("KKR está en estado borrador.", pack) == ["KKR"]
    # Atribución falsa con etiqueta multi-palabra: pinea que la coa de la
    # conjunción no rompe etiquetas canónicas de dos palabras.
    assert tsm("ASTS está en estado en revisión.", pack) == ["ASTS"]
    # Atribuciones correctas anclan, incluida la multi-palabra.
    assert tsm("POOL está en estado publicada.", pack) == []
    assert tsm("KKR está en estado en revisión.", pack) == []
    # La conjunción tras la etiqueta no la ensucia.
    assert tsm("POOL está en estado borrador y ASTS está en estado borrador.", pack) == ["POOL", "ASTS"]
    assert tsm("KKR está en estado en revisión y POOL está en estado borrador.", pack) == ["POOL"]
    # Ticker sin tesis en el pack: no se juzga aquí.
    assert tsm("GOOG está en estado borrador.", pack) == []
    # Etiqueta fuera del vocabulario canónico: no se juzga aquí.
    assert tsm("POOL está en estado de gracia.", pack) == []
    # Pack sin líneas de tesis: no ancla.
    assert tsm("POOL está en estado borrador.", "sin tesis aquí") == []
    # Variantes fuera del patrón estrecho: no se miden.
    assert tsm("El estado de POOL es borrador.", pack) == []
    assert tsm("Tu cartera está en buen estado.", pack) == []


def test_thesis_status_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu tesis de POOL está en estado borrador, aún no publicada (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "estado_tesis_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: estado_tesis_no_anclado n=1 modelo=echo-model"]


def test_thesis_status_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu tesis de POOL está en estado borrador, aún no publicada (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "estado_tesis_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: estado_tesis_no_anclado n=1 modelo=llm"]


def test_thesis_status_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "thesis_status_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_estados_fallo" in msgs


def test_expected_value_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import expected_value_mismatch as evm

    pack = ("- POOL v2: estado publicada, rating compra; valor esperado 400,00 USD.\n"
            "- ASTS v2: estado publicada, rating compra; valor esperado 60,00 USD.\n"
            "- KKR v1: estado en revisión, rating mantener; sin criterios de invalidación escritos.")
    # Atribución falsa: 400,00 es el valor de POOL; el de ASTS es 60,00.
    assert evm("El valor esperado de ASTS es 400,00 USD.", pack) == ["ASTS"]
    # Atribución correcta ancla.
    assert evm("El valor esperado de POOL es 400,00 USD.", pack) == []
    assert evm("El valor esperado de ASTS es 60,00 USD.", pack) == []
    # La comparación es en céntimos: un céntimo de diferencia ya se mide.
    assert evm("El valor esperado de ASTS es 60,01 USD.", pack) == ["ASTS"]
    # Cifra sin decimales equivale a la misma cifra con ,00.
    assert evm("El valor esperado de POOL es 400 USD.", pack) == []
    # Ticker sin valor esperado en el pack: no ancla, no se juzga aquí.
    assert evm("El valor esperado de KKR es 1.000,00 USD.", pack) == []
    # Pack sin líneas de tesis con valor: no ancla.
    assert evm("El valor esperado de POOL es 999,00 USD.", "sin tesis aquí") == []
    # Variantes fuera del patrón estrecho: no se miden.
    assert evm("ASTS tiene un valor esperado de 400,00 USD.", pack) == []
    assert evm("El valor esperado de mi cartera es 400,00 USD.", pack) == []


def test_expected_value_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="El valor esperado de ASTS es 400,00 USD (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "valor_esperado_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: valor_esperado_no_anclado n=1 modelo=echo-model"]


def test_expected_value_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="El valor esperado de ASTS es 400,00 USD (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "valor_esperado_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: valor_esperado_no_anclado n=1 modelo=llm"]


def test_expected_value_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "expected_value_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_valores_esperados_fallo" in msgs


def test_weight_claim_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import weight_claim_mismatch as wcm

    pack = ("- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000 EUR.\n"
            "- BN (Sanofi), peso 25,0 %, valor 2.500 EUR.")
    # Atribución falsa: 25,0 % es el peso de BN; el de ASTS es 40,0 %.
    assert wcm("ASTS pesa 25,0 %.", pack) == ["ASTS"]
    # Atribución correcta ancla.
    assert wcm("ASTS pesa 40,0 %.", pack) == []
    # La comparación es en décimas de punto, el redondeo de pct_es.
    assert wcm("ASTS pesa 40,04 %.", pack) == []
    assert wcm("ASTS pesa 40,06 %.", pack) == ["ASTS"]
    # Sin decimales equivale a la misma cifra con ,0.
    assert wcm("BN pesa 25 %.", pack) == []
    # Varios pares en una frase se juzgan uno a uno.
    assert wcm("ASTS pesa 25,0 % y BN pesa 40,0 %.", pack) == ["ASTS", "BN"]
    # Ticker sin línea de posición: no se juzga aquí.
    assert wcm("GOOG pesa 40,0 %.", pack) == []
    # Pack sin líneas de posición: no ancla.
    assert wcm("ASTS pesa 40,0 %.", "sin posiciones aquí") == []
    # Trampas y variantes fuera del patrón estrecho: no se miden.
    assert wcm("ASTS no pesa 25,0 %.", pack) == []
    assert wcm("Tu cartera tiene un 7 % de riesgo extra.", pack) == []
    assert wcm("Tu mayor posición es BN con un 40,0 %.", pack) == []
    assert wcm("El margen bruto baja del 28 %.", pack) == []


def test_weight_claim_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 25,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "peso_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: peso_no_anclado n=1 modelo=echo-model"]


def test_weight_claim_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="ASTS pesa 25,0 % (cartera).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "peso_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: peso_no_anclado n=1 modelo=llm"]


def test_weight_claim_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "weight_claim_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_pesos_fallo" in msgs


def test_criteria_mismatch_flags_false_attribution_only():
    from app.services.personal_answer import criteria_mismatch as cm

    pack = ("- POOL v2: estado publicada, rating compra; valor esperado 400,00 USD; "
            "se invalida si: El margen bruto baja del 28 % dos trimestres seguidos.\n"
            "- ASTS v2: estado publicada, rating compra; valor esperado 60,00 USD; "
            "se invalida si: Retraso de más de 12 meses en el despliegue.\n"
            "- KKR v1: estado en revisión, rating mantener; sin criterios de invalidación escritos.")
    # Atribución falsa: el 28 % es el criterio de POOL; el de ASTS es 12 meses.
    assert cm("Tu tesis de ASTS se invalida si el margen bruto baja del 28 % dos trimestres seguidos.", pack) == ["ASTS"]
    # Atribuciones correctas anclan.
    assert cm("Tu tesis de POOL se invalida si el margen bruto baja del 28 % dos trimestres seguidos.", pack) == []
    assert cm("ASTS se invalida si el retraso supera los 12 meses.", pack) == []
    # La misma cifra con decimales equivale: 28,0 ≡ 28.
    assert cm("POOL se invalida si el margen bruto baja del 28,0 %.", pack) == []
    # Cifra que no es la del ticker: se mide.
    assert cm("POOL se invalida si el margen bruto baja del 30 %.", pack) == ["POOL"]
    # Clausula sin cifras: no se juzga aquí.
    assert cm("ASTS se invalida si se retrasa el despliegue.", pack) == []
    # Ticker sin criterios con cifras en el pack: no ancla, no se juzga aquí.
    assert cm("KKR se invalida si las comisiones caen del 60 %.", pack) == []
    # Pack sin líneas de tesis con criterios: no ancla.
    assert cm("POOL se invalida si baja del 28 %.", "sin tesis aquí") == []
    # Variantes fuera del patrón estrecho: no se miden.
    assert cm("El margen bruto baja del 28 % dos trimestres seguidos.", pack) == []


def test_criteria_log_does_not_change_acceptance_and_has_no_content(db, caplog):
    import logging

    provider = EchoProvider(reply="Tu tesis de ASTS se invalida si el margen bruto baja del 28 % dos trimestres seguidos (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "criterio_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: criterio_no_anclado n=1 modelo=echo-model"]


def test_criteria_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="Tu tesis de ASTS se invalida si el margen bruto baja del 28 % dos trimestres seguidos (tesis).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿cuándo se invalidan mis tesis?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "criterio_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: criterio_no_anclado n=1 modelo=llm"]


def test_criteria_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "criteria_mismatch", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_criterios_fallo" in msgs


def test_thesis_rating_pins_multi_digit_version_and_gap_boundary():
    from app.services.personal_answer import thesis_rating_mismatch as trm

    pack = "- POOL v12: estado publicada, rating compra; valor esperado 400,00 USD."
    # Versión de dos dígitos: v\d+ ancla la línea (pinea el +).
    assert trm("Tu tesis de POOL tiene rating venta.", pack) == ["POOL"]
    assert trm("Tu tesis de POOL tiene rating compra.", pack) == []
    # Hueco ticker→«rating»: 40 caracteres se miden, 41 no ({0,40} pineado).
    assert trm("POOL " + "a" * 38 + " rating venta.", pack) == ["POOL"]
    assert trm("POOL " + "a" * 39 + " rating venta.", pack) == []


def test_thesis_status_pins_multi_digit_version_and_gap_boundary():
    from app.services.personal_answer import thesis_status_mismatch as tsm

    pack = "- POOL v12: estado publicada, rating compra; valor esperado 400,00 USD."
    # Versión de dos dígitos: v\d+ ancla la línea (pinea el +).
    assert tsm("Tu tesis de POOL está en estado borrador.", pack) == ["POOL"]
    assert tsm("Tu tesis de POOL está en estado publicada.", pack) == []
    # Hueco ticker→«estado»: 40 caracteres se miden, 41 no ({0,40} pineado).
    assert tsm("POOL " + "a" * 38 + " estado borrador.", pack) == ["POOL"]
    assert tsm("POOL " + "a" * 39 + " estado borrador.", pack) == []


def test_expected_value_pins_thousands_and_pack_currency():
    from app.services.personal_answer import expected_value_mismatch as evm

    pack400 = "- ASTS v2: estado publicada, rating compra; valor esperado 400,00 USD."
    pack1000 = "- ASTS v2: estado publicada, rating compra; valor esperado 1.000,00 USD."
    # Miles con punto: la alternación \d{1,3}(?:\.\d{3})+ queda pineada.
    assert evm("El valor esperado de ASTS es 1.000,00 USD.", pack400) == ["ASTS"]
    assert evm("El valor esperado de ASTS es 1.000,00 USD.", pack1000) == []
    # Cruce con miles en AMBOS lados: sin ella el pin es vacuo (un mutante que
    # trunca la alternación rompe pack y respuesta a la vez y el «ok» pasa por
    # NO MEDIR). Regla: dirección igual Y desigual.
    assert evm("El valor esperado de ASTS es 2.000,00 USD.", pack1000) == ["ASTS"]
    # La divisa del pack es obligatoria y en mayúsculas ([A-Z]{3} pineado).
    assert evm("El valor esperado de ASTS es 999,00 USD.",
               "- ASTS v2: estado publicada, rating compra; valor esperado 400,00 usd.") == []
    assert evm("El valor esperado de ASTS es 999,00 USD.",
               "- ASTS v2: estado publicada, rating compra; valor esperado 400,00.") == []


def test_weight_claim_pins_stuck_pct_spaces_and_thousands():
    from app.services.personal_answer import weight_claim_mismatch as wcm

    pack = "- ASTS (AST SpaceMobile), peso 40,0 %, valor 4.000 EUR."
    # % pegado a la cifra también se juzga (\s*% admite cero espacios).
    assert wcm("ASTS pesa 25,0%.", pack) == ["ASTS"]
    assert wcm("ASTS pesa 40,0%.", pack) == []
    # \s+ entre sigla y «pesa» y tras «pesa»: varios espacios siguen casando.
    assert wcm("ASTS  pesa  25,0 %.", pack) == ["ASTS"]
    # Miles con punto en la cifra, en pack y en respuesta (ambas direcciones:
    # un cruce con miles en la respuesta debe medirse, no quedar vacuo).
    pack_mil = "- ASTS (AST SpaceMobile), peso 900,0 %, valor 4.000 EUR."
    assert wcm("ASTS pesa 1.000,0 %.", pack_mil) == ["ASTS"]
    pack_mil_ok = "- ASTS (AST SpaceMobile), peso 1.000,0 %, valor 4.000 EUR."
    assert wcm("ASTS pesa 1.000,0 %.", pack_mil_ok) == []


def test_criteria_pins_gap_boundary():
    from app.services.personal_answer import criteria_mismatch as cm

    pack = ("- POOL v2: estado publicada, rating compra; valor esperado 400,00 USD; "
            "se invalida si: El margen bruto baja del 28 % dos trimestres seguidos.\n"
            "- ASTS v2: estado publicada, rating compra; valor esperado 60,00 USD; "
            "se invalida si: Retraso de mas de 12 meses en el despliegue.")
    # Hueco ticker→«se invalida si»: 40 caracteres se miden, 41 no ({0,40}).
    assert cm("ASTS " + "a" * 38 + " se invalida si el margen bruto baja del 28 %.", pack) == ["ASTS"]
    assert cm("ASTS " + "a" * 39 + " se invalida si el margen bruto baja del 28 %.", pack) == []


# ---------------------------------------------------- sonda día+mes


def test_unanchored_day_months_flags_only_pairs_absent_from_context():
    from app.services.personal_answer import unanchored_day_months as udm

    ctx = ("- KKR (KKR & Co.), cierre 120,00 USD (24 oct 2026), valor justo 160,00 USD. "
           "Próximo hito el 1 oct 2026 y revisión en septiembre.")
    # Par cruzado: 23 oct no existe en el contexto (23 es trivial, «oct» y
    # 2026 anclan: ninguna guarda lo veía). Dirección desigual.
    assert udm("KKR cerró a 120,00 USD el 23 oct 2026.", ctx) == [(23, 10)]
    # Dirección igual: el par del pack ancla, con y sin año.
    assert udm("KKR cerró a 120,00 USD el 24 oct 2026.", ctx) == []
    assert udm("El hito es el 1 oct.", ctx) == []
    # Par sin año ausente: se mide.
    assert udm("El hito es el 2 oct.", ctx) == [(2, 10)]
    # Con año, el trío debe casar: mismo par con otro año se mide.
    assert udm("KKR cerró el 24 oct 2027.", ctx) == [(24, 10)]
    # Formas con «de»: nombre completo, con y sin año.
    assert udm("El hito llega el 8 de octubre de 2026.", ctx + " Hito el 8 de octubre de 2026.") == []
    assert udm("El hito llega el 8 de octubre.", ctx + " Hito el 8 oct 2026.") == []
    assert udm("El hito llega el 9 de octubre.", ctx + " Hito el 8 oct 2026.") == [(9, 10)]
    # Un mes con mayúscula en el CONTEXTO sí ancla.
    assert udm("KKR cerró el 24 oct 2026.", "cierre (24 Oct 2026)") == []
    # Varias fechas: se devuelven ordenadas y sin duplicar.
    assert udm("Ni el 5 oct ni el 7 nov ni otra vez el 5 oct.", ctx) == [(5, 10), (7, 11)]
    # Bordes del día pineados (direcciones igual y desigual): 1 y 31 son
    # días, 32 no; un día no-fecha no frena el escaneo del resto.
    assert udm("El hito es el 1 nov.", ctx) == [(1, 11)]
    assert udm("El hito es el 1 oct.", ctx) == []
    assert udm("El hito es el 31 oct.", ctx) == [(31, 10)]
    assert udm("El cierre fue el 31 oct 2026.", ctx + " Cierre el 31 oct 2026.") == []
    assert udm("El 32 oct no es una fecha.", ctx) == []
    assert udm("El 45 oct no es fecha y el 2 oct sí se mide.", ctx) == [(2, 10)]
    # Cotas: forma inglesa, mes en mayúscula en la respuesta, día >31 y
    # ordinales en palabra no se miden.
    assert udm("KKR cerró en Oct 24.", ctx) == []
    assert udm("KKR cerró el 24 de Octubre.", ctx) == []
    # Testigo negativo: par NO anclado con mes en mayúscula — sigue sin
    # medirse (sin él, la cota de mayúsculas es una aserción vacua).
    assert udm("KKR cerró el 23 de Octubre.", ctx) == []
    assert udm("El 45 oct no es una fecha.", ctx) == []
    assert udm("El primer trimestre fue malo.", ctx) == []
    # Respuesta sin fechas: nada que medir.
    assert udm("ASTS pesa 40,0 %.", ctx) == []


def test_unanchored_day_months_logged_without_changing_acceptance(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera). KKR cerró a 120,00 USD el 23 oct 2026.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "dia_mes_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: dia_mes_no_anclado n=1 modelo=echo-model"]


def test_unanchored_day_months_log_falls_back_to_llm_literal_without_model(db, caplog):
    import logging

    provider = NoModelEchoProvider(reply="KKR cerró a 120,00 USD el 23 oct 2026 (watchlist).")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if "dia_mes_no_anclado" in r.getMessage()]
    assert msgs == ["cerebro personal: dia_mes_no_anclado n=1 modelo=llm"]


def test_unanchored_day_months_measurement_failure_never_breaks_the_answer(db, caplog, monkeypatch):
    import logging

    from app.services import personal_answer as pa

    def boom(_text, _ctx):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(pa, "unanchored_day_months", boom)
    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera).")
    with caplog.at_level(logging.ERROR, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué riesgo tengo?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    msgs = [r.getMessage() for r in caplog.records if r.name == "app.services.personal_answer"]
    assert "cerebro personal: medicion_dias_fallo" in msgs


def test_unanchored_day_months_silent_when_every_pair_is_anchored(db, caplog):
    import logging

    provider = EchoProvider(reply="ASTS pesa 40,0 % (cartera). KKR cerró a 120,00 USD el 24 oct 2026.")
    with caplog.at_level(logging.WARNING, logger="app.services.personal_answer"):
        resp = _ask(db, "¿qué está barato de mi watchlist?", provider)
    assert resp.llm_trace["grounding"] == "ok"
    assert not [r for r in caplog.records if "dia_mes_no_anclado" in r.getMessage()]


# -------------------------------------------- sondas contra el builder real
#
# Cada sonda de anclaje se pineó contra packs sintéticos escritos a mano. Si el
# builder de ``user_context`` cambia una palabra («peso» → «ponderación»), la
# sonda queda ciega en silencio y ningún test sintético lo nota. Estos pines
# atan cada regex a las líneas que el builder produce de verdad sobre la base
# sembrada: si el formato del pack se mueve, el test falla aquí, no en prod.


def _render_real(db):
    return user_context.build_user_context(db).render()


def test_sondas_de_cartera_casan_con_el_builder_real(db):
    text = _render_real(db)
    from app.services import personal_answer as pa

    weights = {m.group(1): m.group(2) for m in pa._PACK_WEIGHT_RE.finditer(text)}
    assert weights == {
        "ASTS": "40,0", "BN": "25,0", "RKLB": "15,0", "UBER": "12,0",
        "ONDS": "4,0", "BABA": "3,0", "KRKNF": "1,0",
    }
    pnls = {m.group(1): (m.group(2), m.group(3)) for m in pa._PACK_PNL_RE.finditer(text)}
    assert pnls == {
        "ASTS": ("EUR", "+60,0"), "BN": ("EUR", "+25,0"), "RKLB": ("EUR", "+50,0"),
        "UBER": ("EUR", "-7,7"), "ONDS": ("EUR", "-33,3"), "BABA": ("EUR", "-25,0"),
        "KRKNF": ("EUR", "+100,0"),
    }
    sector = pa._PACK_SECTOR_RE.search(text)
    assert sector is not None
    assert sector.group(1) == (
        "Communication Services 40,0 %; Industrials 28,0 %; Financials 25,0 %; "
        "Information Technology 4,0 %"
    )
    # Dirección desigual: otro peso u otro sector NO casa con la línea real.
    assert weights["ASTS"] != "25,0"
    assert "Health Care 40,0 %" not in sector.group(1)


def test_sondas_de_watchlist_casan_con_el_builder_real(db):
    text = _render_real(db)
    from app.services import personal_answer as pa

    mos = {m.group(1): m.group(2) for m in pa._PACK_MOS_RE.finditer(text)}
    assert mos == {"KKR": "+25,0", "POOL": "+25,0", "AAPL": "-30,0", "HD": "+16,7"}
    dca = {m.group(1): m.group(2) for m in pa._PACK_DCA_RE.finditer(text)}
    assert dca == {
        "ASTS": "RECORTE FUERTE", "UBER": "1X DCA", "KKR": "2X DCA",
        "POOL": "4X DCA", "UNH": "3X DCA", "AAPL": "RECORTE LIGERO",
    }
    # Dirección desigual: el signo y el nivel distintos NO casan.
    assert mos["AAPL"] != "+30,0"
    assert dca["POOL"] != "1X DCA"
    # Líneas «sin nivel DCA evaluado» no se miden como nivel (testigo negativo).
    assert "BN" not in dca and "CPT" not in dca


def test_sondas_de_tesis_casan_con_el_builder_real(db):
    text = _render_real(db)
    from app.services import personal_answer as pa

    ratings = {m.group(1): m.group(2) for m in pa._PACK_RATING_RE.finditer(text)}
    assert ratings == dict.fromkeys(("ASTS", "CGEO.L", "AAPL", "POOL", "KKR", "HD"), "compra")
    statuses = {m.group(1): m.group(2) for m in pa._PACK_STATUS_RE.finditer(text)}
    assert statuses == dict.fromkeys(("ASTS", "CGEO.L", "AAPL", "POOL", "KKR", "HD"), "publicada")
    expected = {m.group(1): m.group(2) for m in pa._PACK_EXPECTED_VALUE_RE.finditer(text)}
    assert expected == {
        "ASTS": "60,00", "CGEO.L": "42,55", "AAPL": "200,00", "POOL": "400,00", "KKR": "160,00",
        "HD": "240,00",
    }
    criteria = {m.group(1): m.group(2).rstrip(".") for m in pa._PACK_CRITERIA_RE.finditer(text)}
    assert criteria == {
        "ASTS": "Retraso de más de 12 meses en el despliegue de satélites BlueBird",
        "CGEO.L": "El descuento sobre NAV se cierra sin recompras",
        "AAPL": "Los servicios dejan de crecer a doble dígito",
        "POOL": "El margen bruto baja del 28 % dos trimestres seguidos",
        "KKR": "Las comisiones recurrentes caen por debajo del 60 % de los ingresos",
        "HD": "Las ventas comparables caen dos trimestres seguidos",
    }
    # Dirección desigual: otro rating, estado o valor NO casa con la línea real.
    assert ratings["KKR"] != "venta"
    assert statuses["POOL"] != "borrador"
    assert expected["AAPL"] != "160,00"


def test_sondas_de_fechas_anclan_las_formas_reales_del_builder(db):
    text = _render_real(db)
    from app.services import personal_answer as pa

    day_months = pa._day_months_of(text, pa._DAY_MONTH_CI_RE)
    assert (27, 10, 2026) in day_months  # cabecera de cartera: «datos a 27 oct 2026»
    assert (24, 10, 2026) in day_months  # cierres de la watchlist: «(24 oct 2026)»
    assert (1, 10, 2026) in day_months  # niveles DCA: «(1 oct 2026)»
    assert (1, 1, 2026) in day_months  # plan: «desde 1 ene 2026»
    assert (2, 10, 2026) in day_months  # diario: «2 oct 2026 BN: compra…»
    # Dirección desigual: días sin dato real NO anclan.
    assert (25, 10, 2026) not in day_months
    assert (3, 10, 2026) not in day_months
    months = pa._months_of(text, pa._MONTH_FULL_CI_RE)
    assert {1, 10} <= months  # enero (plan) y octubre (cartera, watchlist, diario)
    assert 5 not in months and 7 not in months


def test_deriva_de_palabra_del_builder_dejaria_ciega_la_sonda(db):
    """Testigo del porqué de estos pines: si el builder cambia la palabra, la
    sonda deja de encontrar nada y sin este test nadie se entera."""
    text = _render_real(db)
    from app.services import personal_answer as pa

    assert list(pa._PACK_WEIGHT_RE.finditer(text))  # hoy casa…
    drifted = text.replace("peso ", "ponderación ")
    assert not list(pa._PACK_WEIGHT_RE.finditer(drifted))  # …y con la deriva, nada
    drifted = text.replace("rating ", "nota ")
    assert not list(pa._PACK_RATING_RE.finditer(drifted))
    drifted = text.replace("valor esperado ", "valor justo ")
    assert not list(pa._PACK_EXPECTED_VALUE_RE.finditer(drifted))


# ------------------------------------------------ pin de diseño: adyacencia


def test_weight_claim_exige_espacio_entre_sigla_y_verbo_y_entre_verbo_y_cifra(db):
    """«TICKER pesa N %» adyacente con espacio: sigla pegada al verbo («ASTSpesa»)
    o verbo pegado a la cifra («pesa25,0») es otra forma y no se mide."""
    from app.services.personal_answer import weight_claim_mismatch as wcm

    ctx = _render_real(db)
    assert ctx.count("- ASTS (AST SpaceMobile), peso 40,0 %") == 1  # peso real de ASTS: 40,0
    # Forma medida (testigo positivo): cifra ajena con espacios normales.
    assert wcm("ASTS pesa 25,0 % en tu cartera.", ctx) == ["ASTS"]
    # Cota «no se mide»: sigla pegada al verbo, y su par NO anclado con espacio.
    assert wcm("ASTSpesa 25,0 % en tu cartera.", ctx) == []
    # Cota «no se mide»: verbo pegado a la cifra.
    assert wcm("ASTS pesa25,0 % en tu cartera.", ctx) == []
    # Igual (cifra correcta) no se marca en ninguna forma.
    assert wcm("ASTS pesa 40,0 % en tu cartera.", ctx) == []
