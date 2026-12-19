"""Narrativa extensa de tesis redactada por el modelo (OpenCode Go).

El modelo SI escribe, pero anclado al paquete determinista de hechos: cualquier
cifra fuera del paquete, URL, veredicto de compra/venta, seccion obligatoria
ausente o JSON invalido rechaza la salida y deja la narrativa base intacta.
Sin red ni BD real: proveedor y presupuesto falsos.
"""

import json
import re
from types import SimpleNamespace

from app.services import thesis_deep_narrative as svc


def _company():
    return SimpleNamespace(ticker="META", name="Meta Platforms", currency="USD")


def _valuation():
    return {
        "status": "ok",
        "current_price": 733.12,
        "base_value": 800.0,
        "bear_value": 600.0,
        "bull_value": 950.0,
        "expected_value": 810.0,
        "margin_of_safety": 0.091,
        "value_currency": "USD",
        "currency": {"price_currency": "USD", "price_comparable": True, "price_origin": "declared"},
        "missing_inputs": ["daily_active_people"],
        "reverse_dcf": {"required_revenue_growth": 0.125},
    }


def _long_term_model():
    return {
        "framework": {
            "key": "advertising_platform",
            "label": "Advertising / attention platform",
            "primary_question": "Can ad impressions, price per ad and daily engagement compound advertising revenue without eroding the user experience?",
        },
        "missing_mandatory_drivers": [],
    }


NEWS = [{
    "id": 17,
    "source_headline": "Meta eleva el capex de IA y el mercado se lo cuestiona",
    "date": "2026-10-08T10:00:00+00:00",
    "source": "Medio",
    "date_source": "source",
    "url": "https://example.org/news/123",
}]


def _facts():
    return svc.fact_pack(_company(), _valuation(), _long_term_model(), "La publicidad sigue monetizando.", NEWS)


def _model_output(facts, **overrides):
    ids = [f["id"] for f in facts]
    out = {
        "secciones": [
            {"id": "que_sabemos", "titulo": "Lo que sabemos",
             "parrafos": ["Meta Platforms cotiza a 733.12 USD frente a un escenario base del modelo de 800.00 USD por accion, con un rango que va del escenario pesimista de 600.00 USD al optimista de 950.00 USD y un valor esperado de 810.00 USD. Ese cruce deja un margen de seguridad del 9,1 % respecto del valor esperado registrado en esta tesis, siempre con los supuestos del motor interno."],
             "fact_ids": ids[:7]},
            {"id": "como_se_construye", "titulo": "Como se construye la valoracion",
             "parrafos": ["Con los supuestos de este DCF inverso, el precio actual exigiria un crecimiento de ingresos del 12,5 % anual; esa exigencia se interpreta dentro del marco Advertising / attention platform, que ordena los drivers de impresiones publicitarias, precio por anuncio y audiencia diaria en lugar de metricas de pagos."],
             "fact_ids": ids[7:10]},
            {"id": "fuentes_y_anclaje", "titulo": "Fuentes y anclaje",
             "parrafos": ["Las cifras de valoracion salen del motor interno de la seccion 13 del memo y el titular citado lo publico Medio el 8 de octubre de 2026; un titular acredita su publicacion, no que sea cierto, y la disponibilidad de un filing no implica la verificacion de su contenido."],
             "fact_ids": ids[:2] + ids[-1:]},
            {"id": "lo_que_no_sabemos", "titulo": "Lo que aun no sabemos",
             "parrafos": ["Falta el input daily_active_people: mientras no este, la valoracion queda provisional y no debe leerse como veredicto publicable, y la hipotesis registrada sobre la monetizacion publicitaria sigue siendo una interpretacion pendiente de contraste con el proximo filing."],
             "fact_ids": ids[8:11]},
        ]
    }
    out.update(overrides)
    return out


class Provider:
    name = "fake"

    def __init__(self, payload=None, error=None, degraded=False, executed_model="deepseek-v4.1-flash", fallback_trail=()):
        self.payload = payload
        self.error = error
        self.degraded = degraded
        self.executed_model = executed_model
        self.fallback_trail = tuple(fallback_trail)
        self.calls = 0
        self.requests = []
        self.model_router = SimpleNamespace(resolve=lambda request: "deepseek-v4.1-flash")

    async def complete(self, request):
        self.calls += 1
        self.requests.append(request)
        if self.error:
            raise self.error
        return SimpleNamespace(
            text=json.dumps(self.payload, ensure_ascii=False),
            model=self.executed_model,
            provider="opencode-go",
            degraded=self.degraded,
            fallback_trail=self.fallback_trail,
            usage=SimpleNamespace(input_tokens=100, output_tokens=50, total_tokens=150),
        )


import pytest


@pytest.fixture
def context(monkeypatch):
    monkeypatch.delenv("THESIS_DEEP_NARRATIVE_LLM_ENABLED", raising=False)
    records = []

    class Budget:
        def can_spend(self, db, amount):
            return True

        def record(self, db, model, workflow, cost, tokens, *, commit):
            records.append((model, workflow, cost, tokens, commit))

        def estimate_cost_eur(self, model, input_tokens, output_tokens):
            return 0

    monkeypatch.setattr(svc, "BudgetController", Budget)
    return SimpleNamespace(flush=lambda: None), records


def _is_fallback(result):
    """Degradacion LLM = sintesis determinista factual, nunca tesis vacia."""
    return (
        result is not None
        and result.get("mode") == "factual"
        and result.get("model") is None
        and result.get("provider") == "deterministic"
        and len(result.get("sections") or []) >= 3
        and not svc.is_sin_datos(result["sections"])
    )


def _call(context, provider, **kw):
    db, _ = context
    return svc.maybe_deep_narrative(
        db, _company(), _valuation(), _long_term_model(),
        "La publicidad sigue monetizando.", NEWS, provider=provider, **kw)


def test_deep_narrative_returns_sections_with_code_owned_citations_and_model_trace(context):
    facts = _facts()
    provider = Provider(payload=_model_output(facts))
    result = _call(context, provider)
    assert result is not None
    assert result["model"] == "deepseek-v4.1-flash"
    assert result["requested_model"] == "deepseek-v4.1-flash"
    assert result["fallback_trail"] == []
    assert result["provider"] == "opencode-go"
    titles = [s["titulo"] for s in result["sections"]]
    assert titles[:4] == ["Lo que sabemos", "Como se construye la valoracion", "Fuentes y anclaje", "Lo que aun no sabemos"]
    assert titles[-1] == "Salvedad"
    # Citas puestas por el codigo con los localizadores reales del paquete.
    assert any("Fuentes citadas:" in p and "https://example.org/news/123" in p for p in result["sections"][2]["parrafos"])
    # La ruta pide el workflow profundo, no el selector de 200 tokens.
    assert provider.requests[0].task == "deep_thesis"
    # 16000: deja sitio al razonamiento de la tabla por seccion (tesis_profunda).
    assert provider.requests[0].max_tokens == 16000
    db, records = context
    assert records == [("deepseek-v4.1-flash", "thesis_deep_narrative", 0, 150, False)]


def test_rag_pack_exposes_only_locator_never_chunk_text(context):
    rag = [{"type": "knowledge_chunk", "title": "Carta de Fundsmith 2024",
            "knowledge_document_id": 42, "text": "TEXTO INTERNO QUE NO DEBE SALIR"}]
    facts = svc.fact_pack(_company(), _valuation(), _long_term_model(), None, [], None, rag)
    joined = json.dumps(facts, ensure_ascii=False)
    assert "TEXTO INTERNO QUE NO DEBE SALIR" not in joined
    assert any("Fundsmith" in f["texto"] and "Biblioteca 42" in f["fuente"] for f in facts)


def test_unanchored_number_is_rejected_and_falls_back(context):
    facts = _facts()
    bad = _model_output(facts)
    bad["secciones"][0]["parrafos"] = ["La empresa cotiza a 999.99 USD con un margen enorme para el escenario base registrado en esta tesis provisional."]
    provider = Provider(payload=bad)
    result = _call(context, provider)
    assert _is_fallback(result)
    assert provider.calls == 2  # un reintento y fuera


def test_url_verdict_and_missing_mandatory_section_are_rejected(context):
    facts = _facts()
    with_url = _model_output(facts)
    with_url["secciones"][2]["parrafos"] = ["Segun https://evil.example.com la empresa vale mucho mas que el escenario base del modelo registrado en esta tesis."]
    assert _is_fallback(_call(context, Provider(payload=with_url)))

    verdict = _model_output(facts)
    verdict["secciones"][0]["parrafos"] = ["Recomendamos comprar porque el escenario base de 800.00 USD supera al precio actual registrado en el modelo de valoracion."]
    assert _is_fallback(_call(context, Provider(payload=verdict)))

    missing = _model_output(facts)
    missing["secciones"] = [s for s in missing["secciones"] if s["id"] != "lo_que_no_sabemos"]
    assert _is_fallback(_call(context, Provider(payload=missing)))


def test_flag_off_disabled_provider_budget_and_error_all_degrade_to_deterministic(context, monkeypatch):
    facts = _facts()
    monkeypatch.setenv("THESIS_DEEP_NARRATIVE_LLM_ENABLED", "0")
    assert _is_fallback(_call(context, Provider(payload=_model_output(facts))))
    monkeypatch.delenv("THESIS_DEEP_NARRATIVE_LLM_ENABLED")

    disabled = Provider(payload=_model_output(facts))
    disabled.name = "disabled"
    assert _is_fallback(_call(context, disabled))

    class BrokeBudget:
        def can_spend(self, db, amount):
            return False
    monkeypatch.setattr(svc, "BudgetController", BrokeBudget)
    assert _is_fallback(_call(context, Provider(payload=_model_output(facts))))

    assert _is_fallback(_call(context, Provider(error=RuntimeError("red"))))


def test_short_or_template_like_output_is_rejected(context):
    facts = _facts()
    short = _model_output(facts)
    for section in short["secciones"]:
        section["parrafos"] = [p[:60] for p in section["parrafos"][:1]]
    assert _is_fallback(_call(context, Provider(payload=short)))


def test_is_sin_datos_marker():
    assert svc.is_sin_datos([{"titulo": "Análisis narrativo", "parrafos": ["Sin datos"]}])
    assert not svc.is_sin_datos([{"titulo": "X", "parrafos": ["Contenido real de la narrativa."]}])
    assert not svc.is_sin_datos(None)

def test_trace_never_declares_go_when_fallback_executed(context):
    """Si el adaptador cayó al fallback, la traza dice el modelo que ejecutó
    de verdad y la cadena de fallos: jamás se declara Go habiendo usado otro."""
    facts = _facts()
    provider = Provider(payload=_model_output(facts), executed_model="space-bunny-free",
                        fallback_trail=("opencode-go:deepseek-v4.1-flash:ProviderHTTPError",))
    result = _call(context, provider)
    assert result is not None
    assert result["model"] == "space-bunny-free"
    assert result["requested_model"] == "deepseek-v4.1-flash"
    assert result["fallback_trail"] == ["opencode-go:deepseek-v4.1-flash:ProviderHTTPError"]


def test_degraded_provider_response_is_rejected(context):
    facts = _facts()
    provider = Provider(payload=_model_output(facts), degraded=True)
    assert _is_fallback(_call(context, provider))
    assert provider.calls == 2


def test_rejection_logs_exact_rule_executed_model_and_fallback_trail(context, caplog):
    import logging

    facts = _facts()
    bad = _model_output(facts)
    bad["secciones"][0]["parrafos"] = ["La empresa cotiza a 999.99 USD con un margen enorme para el escenario base registrado en esta tesis provisional."]
    provider = Provider(payload=bad, executed_model="deepseek-v4.1-flash", fallback_trail=("modelo-previo",))
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, provider))
    rejection_logs = [r.getMessage() for r in caplog.records if "rechazada" in r.getMessage()]
    assert rejection_logs, "debe registrar el rechazo"
    for msg in rejection_logs:
        assert "cifra_no_anclada" in msg
        assert "deepseek-v4.1-flash" in msg
        assert "modelo-previo" in msg
        # Nunca contenido: ni prosa del modelo ni hechos del paquete.
        assert "999.99" not in msg
        assert "margen enorme" not in msg
        for fact in facts:
            assert fact["texto"][:40] not in msg


def test_retry_note_is_specific_to_the_rejected_rule(context):
    facts = _facts()
    bad = _model_output(facts)
    bad["secciones"][0]["parrafos"] = ["La empresa cotiza a 999.99 USD con un margen enorme para el escenario base registrado en esta tesis provisional."]
    provider = Provider(payload=bad)
    assert _is_fallback(_call(context, provider))
    assert provider.calls == 2
    second_request = provider.requests[1]
    note = json.loads(second_request.messages[-1].content).get("nota", "")
    assert "rechazada" in note
    assert "redondeos" in note  # instruccion especifica de cifra_no_anclada
    # El reintento nunca relaja: sigue exigiendo hechos del paquete.
    assert "hechos del paquete" in note


def test_markup_emphasis_is_normalized_not_rejected(context):
    facts = _facts()
    marked = _model_output(facts)
    marked["secciones"][1]["parrafos"] = [
        "**Negrita** con el escenario base de 800.00 USD y el precio actual "
        "de 733.12 USD anclados al paquete de hechos de esta tesis provisional."
    ]
    marked["secciones"][2]["parrafos"] = [
        "## Fuentes\nEl escenario base de 800.00 USD sale del motor interno "
        "de valoracion registrado en la seccion 13 del memo de esta tesis."
    ]
    marked["secciones"][1]["fact_ids"] += ["fB", "fC"]
    marked["secciones"][2]["fact_ids"] += ["fC"]
    provider = Provider(payload=marked)
    result = _call(context, provider)
    assert result is not None
    published = json.dumps(result["sections"], ensure_ascii=False)
    assert "**" not in published and "##" not in published
    assert "Negrita" in published


def test_url_and_verdict_are_rejected_even_inside_markup(context, caplog):
    import logging

    facts = _facts()
    linked = _model_output(facts)
    linked["secciones"][2]["parrafos"] = [
        '<a href="https://evil.example.com">El escenario base</a> de 800.00 '
        "USD queda registrado en el memo de esta tesis provisional explicativa."
    ]
    provider = Provider(payload=linked)
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, provider))
    msgs = [r.getMessage() for r in caplog.records if "rechazada" in r.getMessage()]
    assert any("url_detectada" in m for m in msgs)

    caplog.clear()
    verdict = _model_output(facts)
    verdict["secciones"][0]["parrafos"] = [
        "**Recomendamos comprar**: el escenario base de 800.00 USD supera al "
        "precio actual de 733.12 USD registrado en el modelo de valoracion."
    ]
    provider2 = Provider(payload=verdict)
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, provider2))
    msgs = [r.getMessage() for r in caplog.records if "rechazada" in r.getMessage()]
    assert any("lenguaje_veredicto" in m for m in msgs)


def test_retry_note_for_url_failure_and_parse_failures(context):
    facts = _facts()
    linked = _model_output(facts)
    linked["secciones"][2]["parrafos"] = [
        "Segun https://evil.example.com el escenario base de 800.00 USD queda "
        "registrado en el memo de esta tesis provisional explicativa anclada."
    ]
    provider = Provider(payload=linked)
    assert _is_fallback(_call(context, provider))
    note = json.loads(provider.requests[1].messages[-1].content).get("nota", "")
    assert "URL" in note

    class BadJson(Provider):
        async def complete(self, request):
            self.calls += 1
            self.requests.append(request)
            return SimpleNamespace(
                text="no-json", model="deepseek-v4.1-flash", provider="opencode-go",
                degraded=False, fallback_trail=(),
                usage=SimpleNamespace(input_tokens=100, output_tokens=50, total_tokens=150),
            )

    provider2 = BadJson(payload=None)
    assert _is_fallback(_call(context, provider2))
    note2 = json.loads(provider2.requests[1].messages[-1].content).get("nota", "")
    assert "JSON valido" in note2


def test_validate_sections_reports_rule_codes():
    facts = _facts()
    ok = _model_output(facts)
    sections, reason = svc._validate_sections(ok, facts)
    assert sections is not None and reason is None

    short = _model_output(facts)
    short["secciones"][0]["parrafos"] = ["corto"]
    _, reason = svc._validate_sections(short, facts)
    assert reason == "parrafo_invalido"

    missing = _model_output(facts)
    missing["secciones"] = [s for s in missing["secciones"] if s["id"] != "fuentes_y_anclaje"]
    _, reason = svc._validate_sections(missing, facts)
    assert reason == "obligatorias_ausentes"

    bad_ids = _model_output(facts)
    bad_ids["secciones"][0]["fact_ids"] = ["f999"]
    _, reason = svc._validate_sections(bad_ids, facts)
    assert reason == "fact_ids_invalidos"


def test_fact_ids_have_no_digits_and_scale_past_26():
    facts = _facts()
    assert facts, "el pack debe tener hechos"
    for fact in facts:
        assert re.fullmatch(r"f[A-Z]+", fact["id"]), fact["id"]
    assert svc._fact_id(1) == "fA"
    assert svc._fact_id(26) == "fZ"
    assert svc._fact_id(27) == "fAA"


def test_model_never_sees_urls_but_citations_keep_real_locator(context):
    facts = _facts()
    assert any("example.org" in f["fuente"] for f in facts), "el pack de prueba debe tener una fuente con URL"
    provider = Provider(payload=_model_output(facts))
    result = _call(context, provider)
    assert result is not None
    # Lo que ve el modelo: sin URL ni host en el paquete visible.
    prompt_json = provider.requests[0].messages[-1].content
    assert "example.org" not in prompt_json
    assert "https://" not in prompt_json
    # Lo que publica el código: la cita conserva el localizador real.
    published = json.dumps(result["sections"], ensure_ascii=False)
    assert "example.org" in published


def test_model_writing_pack_domain_is_still_rejected(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][2]["parrafos"] = [
        "El medio example.org publicó el titular citado y el escenario base "
        "de 800.00 USD queda anclado al motor interno de valoracion del memo."
    ]
    provider = Provider(payload=out)
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, provider))
    msgs = [r.getMessage() for r in caplog.records if "rechazada" in r.getMessage()]
    assert any("url_detectada" in m for m in msgs)


def test_fact_id_digits_in_prose_are_rejected_as_unanchored(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][0]["parrafos"] = [
        "Según el hecho 15 del paquete, Meta Platforms cotiza a 733.12 USD "
        "frente al escenario base de 800.00 USD registrado por el motor."
    ]
    provider = Provider(payload=out)
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, provider))
    msgs = [r.getMessage() for r in caplog.records if "rechazada" in r.getMessage()]
    assert any("cifra_no_anclada" in m for m in msgs)


# --- Suministro de datos del paquete (fixtures offline con la forma real del
# --- objeto verificada 2026-10-26; valores sintéticos, nunca datos de tenant).

from decimal import Decimal

from app.models.entities import FinancialFact


def _ltm_full():
    return {
        "framework": {
            "key": "advertising_platform",
            "label": "Advertising / attention platform",
            "primary_question": "Can ad impressions compound advertising revenue?",
        },
        "missing_mandatory_drivers": [],
        "horizon_years": 5,
        "as_of_period": "2025-12-31:FY",
        "assumptions": {
            "revenue_growth": {"value": 0.12, "unit": "decimal", "source_type": "financial_facts",
                               "basis": "annual revenue CAGR across available history",
                               "source_fact_ids": [101, 102], "confidence": 0.9},
            "fcf_margin": {"value": 0.25, "unit": "decimal", "source_type": "financial_facts",
                           "basis": "median of latest annual FCF margins",
                           "source_fact_ids": [103], "confidence": 0.9},
            "wacc": {"value": 0.10, "unit": "decimal", "source_type": "calculated_metric",
                     "basis": "WACC_STANDARD_V1", "source_fact_ids": [104],
                     "source_urls": ["https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=META"]},
            "terminal_growth": {"value": 0.03, "unit": "decimal", "source_type": "model_policy",
                                "basis": "terminal growth policy", "source_fact_ids": []},
        },
        "driver_model": [
            {"key": "daily_active_people", "status": "sourced", "value": 2.1e9, "unit": "people",
             "period": "2025-12", "source_fact_ids": [777]},
            {"key": "ad_impressions", "status": "missing", "value": None, "unit": "unknown",
             "period": "unknown", "source_fact_ids": []},
        ],
    }


def _ff(metric, value, unit, period, source_id=None, is_reported=True):
    return FinancialFact(metric=metric, value=Decimal(str(value)), unit=unit,
                         period=period, source_type="sec_companyfacts", source_id=source_id,
                         is_reported=is_reported)


def test_pack_includes_fundamentals_with_period_unit_and_source():
    facts = svc.fact_pack(
        _company(), _valuation(), _long_term_model(), None, [], None, None,
        financial_facts=[
            _ff("revenue", 100000000000, "USD", "2025-12-31:FY"),
            _ff("fcf_margin", "0.25", "decimal", "2025-12-31:FY", is_reported=False),
        ],
    )
    textos = [f["texto"] for f in facts]
    assert any("periodos distintos NO son comparables" in t for t in textos)
    assert any("Ingresos de META: 100 mil M USD (periodo 2025-12-31:FY; dato reportado (fuente sec_companyfacts; la fuente acredita publicación, no veracidad))" in t for t in textos)
    assert any("Margen de FCF de META: 25,0 % (periodo 2025-12-31:FY; cifra derivada de partidas sec_companyfacts; no es un dato reportado)" in t for t in textos)
    # Cada cifra nueva queda anclada por construcción: el validador las admite.
    allowed, _ambiguas = svc._allowed_numbers(facts)
    assert "100" in allowed and "25" in allowed


def test_dcf_assumptions_are_labeled_model_assumptions_not_data():
    facts = svc.fact_pack(_company(), _valuation(), _ltm_full(), None, [])
    sup = next(f["texto"] for f in facts if f["texto"].startswith("Supuestos del motor"))
    assert "supuestos del modelo, no datos realizados ni fuentes externas" in sup
    assert "12,0 % anual" in sup and "25,0 %" in sup and "10,0 %" in sup and "3,0 %" in sup
    assert "horizonte de proyección de 5 años" in sup and "datos de corte 2025-12-31:FY" in sup


def test_assumption_source_urls_stay_in_locator_never_visible(context):
    # El paquete interno de la llamada usa el objeto completo: la URL de un
    # supuesto va al localizador (cita del código), nunca al prompt visible.
    facts = svc.fact_pack(_company(), _valuation(), _ltm_full(),
                          "La publicidad sigue monetizando.", NEWS)
    url_fact = next(f for f in facts if "sec.gov" in f["fuente"])
    assert "no implica verificación de su contenido" in url_fact["texto"]
    payload = _model_output(facts)
    payload["secciones"][2]["fact_ids"].append(url_fact["id"])
    provider = Provider(payload=payload)
    db, _ = context
    result = svc.maybe_deep_narrative(
        db, _company(), _valuation(), _ltm_full(),
        "La publicidad sigue monetizando.", NEWS, provider=provider)
    assert result is not None
    prompt_json = provider.requests[0].messages[-1].content
    assert "sec.gov" not in prompt_json
    # La cita insertada por el código conserva la URL real del supuesto.
    published = json.dumps(result["sections"], ensure_ascii=False)
    assert "sec.gov" in published


def test_sourced_driver_uses_resolved_real_url_locator():
    facts = svc.fact_pack(
        _company(), _valuation(), _ltm_full(), None, [], None, None,
        fact_locators={777: "https://www.sec.gov/Archives/edgar/data/1326801/x/meta-20261231.htm"},
    )
    driver_fact = next(f for f in facts if "personas activas al día" in f["texto"])
    assert "2,1 mil M" in driver_fact["texto"] and "periodo 2025-12" in driver_fact["texto"]
    assert driver_fact["fuente"] == "https://www.sec.gov/Archives/edgar/data/1326801/x/meta-20261231.htm"
    # El driver sin dato NO genera hecho: el hueco honesto se mantiene.
    assert not any("impresiones publicitarias:" in f["texto"] for f in facts)


def test_reverse_dcf_solved_value_is_model_output():
    valuation = _valuation()
    valuation["reverse_dcf"] = {"required_revenue_growth": 0.1, "market_price": 640.0,
                                 "solved_value_per_share": 640.0, "out_of_bounds": False, "status": "ok"}
    facts = svc.fact_pack(_company(), valuation, _long_term_model(), None, [])
    assert any("el DCF inverso resuelve un valor de 640.00 USD" in f["texto"] for f in facts)


def test_no_supply_facts_when_objects_absent_and_gaps_stay_honest():
    ltm = _long_term_model()
    ltm["missing_mandatory_drivers"] = ["daily_active_people"]
    facts = svc.fact_pack(_company(), _valuation(), ltm, None, [], None, None)
    textos = [f["texto"] for f in facts]
    assert not any(t.startswith("Supuestos del motor") for t in textos)
    assert not any("periodos distintos NO son comparables" in t for t in textos)
    assert not any("Driver del marco con dato" in t for t in textos)
    gap = next(t for t in textos if "Datos operativos del marco sin dato" in t)
    assert "personas activas al día" in gap and "daily_active_people" not in gap


def test_visible_fuente_label_avoids_false_verification_claim():
    label = svc._visible_fuente("https://www.sec.gov/Archives/x.htm")
    assert "verificada" not in label
    assert "registrada" in label and "no veracidad" in label


def test_wacc_formula_without_technical_class_tokens():
    # Forma real observada 2026-10-26: la base del WACC trae la fórmula Y
    # clases técnicas («CalculatedMetric #66426:», «; definition=...»).
    # La explicación ancha explicita la fórmula, nunca las clases.
    ltm = _ltm_full()
    ltm["assumptions"]["wacc"] = {
        "value": 0.0995, "unit": "decimal", "source_type": "calculated_metric",
        "basis": ("CalculatedMetric #66426: equity_weight * (risk_free_rate + "
                  "beta * equity_risk_premium) + debt_weight * cost_of_debt * "
                  "(1 - tax_rate); definition=WACC_STANDARD_V1"),
        "source_fact_ids": [1], "confidence": 0.7,
    }
    facts = svc.fact_pack(_company(), _valuation(), ltm, None, [])
    sup = next(f["texto"] for f in facts if f["texto"].startswith("Supuestos del motor"))
    assert "equity_weight * (risk_free_rate + beta * equity_risk_premium)" in sup
    assert "CalculatedMetric" not in sup and "WACC_STANDARD_V1" not in sup


def test_model_policy_assumption_marked_without_external_basis():
    # terminal_growth existe como parámetro (0,03) pero es política del
    # modelo: «sin base documentada externa», distinto de «no existe».
    facts = svc.fact_pack(_company(), _valuation(), _ltm_full(), None, [])
    sup = next(f["texto"] for f in facts if f["texto"].startswith("Supuestos del motor"))
    assert "crecimiento terminal del 3,0 %" in sup
    assert "sin base documentada externa" in sup


def test_assumption_fcf_margin_not_equated_with_reported_period_margin():
    facts = svc.fact_pack(
        _company(), _valuation(), _ltm_full(), None, [], None, None,
        financial_facts=[_ff("fcf_margin", "0.23", "decimal", "2025-12-31:FY")],
    )
    sup = next(f["texto"] for f in facts if f["texto"].startswith("Supuestos del motor"))
    assert "no son la misma cifra" in sup
    rep = next(f["texto"] for f in facts if "Margen de FCF de META" in f["texto"])
    assert "23,0 %" in rep and "2025-12-31:FY" in rep


def test_wiring_usa_factoria_tesis_go_y_falla_cerrado(context, monkeypatch):
    # Con provider=None el servicio resuelve por la factoría dedicada; si esa
    # factoría dice disabled (config Go inválida), degrada a sintesis
    # determinista y la factoría GLOBAL no se toca (nunca bridge como Go).
    from app.llm.adapters import DisabledProvider

    llamadas = []

    def factoria(settings=None, *, client=None):
        llamadas.append(True)
        return DisabledProvider("thesis_go_api_key_not_configured")

    def prohibida(*a, **k):
        raise AssertionError("la factoría global no debe usarse aquí")

    monkeypatch.setattr(svc, "create_thesis_narrative_provider", factoria)
    monkeypatch.setattr("app.llm.thesis_go.create_llm_provider", prohibida)
    db, _ = context
    assert _is_fallback(svc.maybe_deep_narrative(
        db, _company(), _valuation(), _long_term_model(), "H.", NEWS))
    assert llamadas


def test_deep_narrative_rejects_cjk_output_and_paid_model_risk(context, monkeypatch):
    facts = _facts()
    cjk_out = _model_output(facts)
    cjk_out["secciones"][0]["parrafos"] = [
        "Los ingresos fueron 100000.00 USD segun el cierre publicado y texto corrupto 문화."
    ]
    provider = Provider(payload=cjk_out)
    assert _is_fallback(_call(context, provider))

    db, _ = context
    monkeypatch.setattr(svc, "paid_model_risk", lambda p, request=None: "paid_risk")
    ok_provider = Provider(payload=_model_output(facts))
    assert _is_fallback(svc.maybe_deep_narrative(
        db, _company(), _valuation(), _long_term_model(), "H.", NEWS, provider=ok_provider
    ))
    assert ok_provider.requests == []


def test_validate_sections_rejects_cjk_title_with_language_code():
    facts = _facts()
    out = _model_output(facts)
    out["secciones"][0]["titulo"] = "Lo que sabemos 文化"
    sections, reason = svc._validate_sections(out, facts)
    assert sections is None
    assert reason == "idioma_o_corrupcion"


def test_validate_sections_rejects_cjk_paragraph_with_language_code():
    facts = _facts()
    out = _model_output(facts)
    out["secciones"][0]["parrafos"][0] += " 文化"
    sections, reason = svc._validate_sections(out, facts)
    assert sections is None
    assert reason == "idioma_o_corrupcion"


def test_uncited_figures_reject_section_even_if_number_is_in_full_pack():
    facts = _facts()
    ok = _model_output(facts)
    assert svc.sections_with_uncited_figures(ok, facts) == []

    loose = _model_output(facts)
    loose["secciones"][0]["fact_ids"] = ["fJ", "fK"]  # sin cifras: el parrafo cita 733.12, 800.00...
    assert svc.sections_with_uncited_figures(loose, facts) == ["que_sabemos"]
    sections, reason = svc._validate_sections(loose, facts)
    assert sections is None and reason == "cifra_no_citada_en_seccion"


def test_uncited_figures_flag_each_section_and_only_figures_not_cited(context):
    facts = _facts()
    out = _model_output(facts)
    out["secciones"][1]["fact_ids"] = ["fJ"]  # 12,5 % viene de fH
    out["secciones"][0]["fact_ids"] = ["fJ", "fK"]
    assert svc.sections_with_uncited_figures(out, facts) == ["que_sabemos", "como_se_construye"]


def test_uncited_figure_rejection_logs_rule_without_content(context, caplog):
    import logging

    facts = _facts()
    loose = _model_output(facts)
    loose["secciones"][0]["fact_ids"] = ["fJ", "fK"]
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, Provider(payload=loose)))
    msgs = [r.getMessage() for r in caplog.records if "cifra_no_citada_en_seccion" in r.getMessage()]
    assert msgs and all("733.12" not in msg and "Meta Platforms" not in msg for msg in msgs)

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts))) is not None
    assert not [r for r in caplog.records if "cifra_no_citada_en_seccion" in r.getMessage()]


def test_uncited_figures_ambiguous_surface_needs_literal_copy_in_cited_facts():
    facts = [
        {"id": "fX", "texto": "Ratio registrado 0.021 sobre ingresos.", "fuente": "s1"},
        {"id": "fY", "texto": "Sin cifras aqui.", "fuente": "s2"},
    ]

    def parsed(cited):
        return {"secciones": [{"id": "que_sabemos", "fact_ids": cited,
                               "parrafos": ["El ratio registrado fue 0.021 en el ultimo periodo."]}]}

    assert svc.sections_with_uncited_figures(parsed(["fX"]), facts) == []
    assert svc.sections_with_uncited_figures(parsed(["fY"]), facts) == ["que_sabemos"]


def test_uncited_figures_flags_section_when_any_paragraph_is_loose():
    facts = [{"id": "fX", "texto": "Escenario base 800.00 USD.", "fuente": "s"},
             {"id": "fY", "texto": "Sin cifras aqui.", "fuente": "s2"}]
    parsed = {"secciones": [{"id": "que_sabemos", "fact_ids": ["fY"], "parrafos": [
        "Un parrafo limpio sin ninguna cifra que comprobar.",
        "Otro parrafo que menciona 800.00 USD sin citar el hecho que lo contiene."]}]}
    assert svc.sections_with_uncited_figures(parsed, facts) == ["que_sabemos"]
    parsed["secciones"][0]["parrafos"].reverse()
    assert svc.sections_with_uncited_figures(parsed, facts) == ["que_sabemos"]


def test_uncited_figures_measure_the_text_after_markup_is_stripped():
    facts = _facts()
    parsed = {"secciones": [{"id": "que_sabemos", "fact_ids": ["fF"],
                             "parrafos": ["El valor esperado es <b>81</b>0.00 USD por accion segun el modelo."]}]}
    assert svc.sections_with_uncited_figures(parsed, facts) == []


def test_measurement_failure_never_breaks_an_accepted_narrative(context, caplog, monkeypatch):
    import logging

    def boom(parsed, facts):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(svc, "sections_with_unit_mismatched_figures", boom)
    facts = _facts()
    with caplog.at_level(logging.ERROR, logger="app.services.thesis_deep_narrative"):
        result = _call(context, Provider(payload=_model_output(facts)))
    assert result is not None and result["sections"]
    assert any("medicion_cifras_fallo" in r.getMessage() for r in caplog.records)


def test_acceptance_logs_one_line_with_model_and_attempt_and_no_content(context, caplog):
    import logging

    facts = _facts()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts), executed_model="deepseek-v4.1-flash")) is not None
    msgs = [r.getMessage() for r in caplog.records if "narrativa extensa: aceptada" in r.getMessage()]
    assert len(msgs) == 1
    assert re.fullmatch(r"narrativa extensa: aceptada modelo=deepseek-v4\.1-flash intento=1", msgs[0]), msgs[0]
    # Una salida limpia emite exactamente esa linea en el logger del servicio: ningun log extra con contenido.
    every = [r.getMessage() for r in caplog.records if r.name == "app.services.thesis_deep_narrative"]
    # (el fixture sin transaccion real emite su propio aviso de plazo, ajeno a esta linea)
    assert [m for m in every if "plazo de la transacción" not in m] == msgs


def test_rejected_narrative_does_not_log_acceptance(context, caplog):
    import logging

    facts = _facts()
    bad = _model_output(facts)
    bad["secciones"][0]["parrafos"] = ["La empresa cotiza a 999.99 USD con un margen enorme para el escenario base registrado en esta tesis provisional."]
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _is_fallback(_call(context, Provider(payload=bad)))
    assert not [r for r in caplog.records if "narrativa extensa: aceptada" in r.getMessage()]
def _small(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_unanchored_small_figures(parsed, facts)


def test_small_figure_probe_8_percent_vs_12_5_is_measured():
    assert _small("El precio actual exigiria un crecimiento de ingresos del 8 % anual segun el modelo.") == ["como_se_construye"]
    assert _small("El precio actual exigiria un crecimiento de ingresos del 12,5 % anual segun el modelo.") == []


def test_small_figure_units_and_non_figures():
    assert _small("Una deuda de 5 millones segun el balance registrado en la tesis provisional.") == ["como_se_construye"]
    assert _small("Un coste de 7 USD por accion segun el modelo registrado de esta tesis.") == ["como_se_construye"]
    assert _small("Un coste de 7 EUR por accion segun el modelo registrado de esta tesis.") == ["como_se_construye"]
    assert _small("Un coste de 7€ por accion segun el modelo registrado de esta tesis.") == ["como_se_construye"]
    assert _small("Una deuda de 4 mil millones segun el balance registrado en la tesis provisional.") == ["como_se_construye"]
    # Ordinales, fechas, anos, conteos y cifras de mas de 12 no son enteros pequenos con unidad.
    assert _small("El 8 de octubre de 2026 se publico el titular citado en la seccion 3 del memo.") == []
    assert _small("Hay 3 supuestos y 2 inputs ausentes en la valoracion registrada de esta tesis.") == []
    assert _small("Un margen del 45 % segun el modelo registrado de esta tesis provisional.") == []
    assert _small("Un margen del 1.5 % segun el modelo registrado de esta tesis provisional.") == []


def test_small_figure_anchored_by_any_pack_fact_and_markup_stripped():
    facts = [{"id": "fH", "texto": "Crecimiento del 8 % anual.", "fuente": "s"}]
    assert _small("El crecimiento fue del 8 % anual segun el registro de esta tesis provisional.", facts) == []
    assert _small("El crecimiento fue del <b>8</b> % anual segun el registro de esta tesis provisional.", facts) == []
    facts_other = [{"id": "fH", "texto": "Sin cifras.", "fuente": "s"}]
    assert _small("El crecimiento fue del <b>8</b> % anual segun el registro de esta tesis.", facts_other) == ["como_se_construye"]
    zero = _small("Una caida del 0 % segun el registro de esta tesis provisional.", facts_other)
    assert zero == ["como_se_construye"]


def test_small_figure_log_does_not_change_acceptance_and_has_no_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][1]["parrafos"] = ["Con los supuestos de este DCF inverso, el precio actual exigiria un crecimiento de ingresos del 8 % anual, interpretado en el marco Advertising / attention platform del modelo."]
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out)) is not None
    msgs = [r.getMessage() for r in caplog.records if "entero_pequeno_no_anclado" in r.getMessage()]
    assert msgs == ["narrativa extensa: entero_pequeno_no_anclado secciones=['como_se_construye'] modelo=deepseek-v4.1-flash"]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts))) is not None
    assert not [r for r in caplog.records if "entero_pequeno_no_anclado" in r.getMessage()]


def test_small_figure_threshold_is_12_inclusive():
    assert _small("Un margen del 12 % segun el modelo registrado de esta tesis provisional.") == ["como_se_construye"]
    assert _small("Un margen del 13 % segun el modelo registrado de esta tesis provisional.") == []
    assert _small("Un margen del 11 % segun el modelo registrado de esta tesis provisional.") == ["como_se_construye"]


def test_small_figure_needs_same_unit_class_and_may_anchor_in_fuente():
    usd = [{"id": "fH", "texto": "Coste de 8 USD por accion.", "fuente": "s"}]
    assert _small("El crecimiento fue del 8 % anual segun el registro de esta tesis.", usd) == ["como_se_construye"]
    assert _small("El coste fue de 8 EUR por accion segun el registro de esta tesis.", usd) == []
    in_fuente = [{"id": "fH", "texto": "Sin cifras.", "fuente": "Memo: crecimiento del 8 % anual"}]
    assert _small("El crecimiento fue del 8 % anual segun el registro de esta tesis.", in_fuente) == []


def test_small_figure_reports_each_section_once():
    facts = [{"id": "fH", "texto": "Sin cifras.", "fuente": "s"}]
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": ["Margen del 8 % segun el registro.", "Otro del 9 % segun el registro."]},
        {"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": ["Texto limpio sin cifras con unidad alguna."]},
    ]}
    assert svc.sections_with_unanchored_small_figures(parsed, facts) == ["que_sabemos"]


def test_small_figure_scale_is_part_of_the_unit():
    millones = [{"id": "fH", "texto": "Deuda de 8 millones.", "fuente": "s"}]
    mil = [{"id": "fH", "texto": "Deuda de 8 mil millones.", "fuente": "s"}]
    para_mil = "La deuda registrada es de 8 mil millones segun el balance de esta tesis."
    para_mill = "La deuda registrada es de 8 millones segun el balance de esta tesis."
    assert _small(para_mil, millones) == ["como_se_construye"]
    assert _small(para_mill, mil) == ["como_se_construye"]
    assert _small(para_mil, mil) == []
    assert _small(para_mill, millones) == []


def test_small_figure_spanish_unit_words_are_measured_and_share_a_class():
    for unit in ("por ciento", "puntos porcentuales", "euros", "dólares", "dolares"):
        text = f"El dato registrado es de 7 {unit} segun el modelo de esta tesis provisional."
        assert _small(text) == ["como_se_construye"], unit
    pct = [{"id": "fH", "texto": "Margen del 7 por ciento.", "fuente": "s"}]
    assert _small("El margen registrado es de 7 puntos porcentuales segun el modelo de esta tesis.", pct) == []
    assert _small("El margen registrado es de 7 % segun el modelo de esta tesis.", pct) == []
    eur = [{"id": "fH", "texto": "Coste de 7 euros.", "fuente": "s"}]
    assert _small("El coste registrado es de 7 USD segun el modelo de esta tesis provisional.", eur) == []
    assert _small("El margen registrado es de 7 % segun el modelo de esta tesis provisional.", eur) == ["como_se_construye"]


def test_small_figure_unit_words_need_a_word_boundary():
    assert _small("El 7 eurosistema y el 5 porcientos no son unidades registradas en esta tesis.") == []
    assert _small("Habia 9 millonesimas de diferencia registradas en esta tesis provisional.") == []


def test_small_figure_mil_millones_is_not_anchored_by_a_plain_currency():
    euros = [{"id": "fH", "texto": "Coste de 8 euros.", "fuente": "s"}]
    assert _small("La deuda registrada es de 8 mil millones segun el balance de esta tesis.", euros) == ["como_se_construye"]
    assert _small("La deuda registrada es de 8 millones segun el balance de esta tesis.", euros) == ["como_se_construye"]


def test_small_figure_singular_units_count_and_tickers_do_not():
    assert _small("El coste registrado es de 1 euro segun el modelo de esta tesis provisional.") == ["como_se_construye"]
    assert _small("El coste registrado es de 1 dólar segun el modelo de esta tesis provisional.") == ["como_se_construye"]
    assert _small("El coste registrado es de 8 USDT segun el modelo de esta tesis provisional.") == []
    assert _small("El coste registrado es de 8 EURO segun el modelo de esta tesis provisional.") == []
    assert _small("El coste registrado es de 8 USDollar segun el modelo de esta tesis provisional.") == []


def _unitm(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_unit_mismatched_figures(parsed, facts)


def test_unit_mismatch_flags_same_value_with_another_unit_class():
    # El pack trae 800.00 USD: la guarda por valor acepta «800.00» siempre.
    assert _unitm("El cruce registra 800.00 USD por accion segun el modelo de esta tesis provisional.") == []
    assert _unitm("El mercado descuenta 800.00 millones segun el cruce registrado de esta tesis.") == ["como_se_construye"]
    assert _unitm("El margen registrado es del 800.00 % segun el modelo de esta tesis provisional.") == ["como_se_construye"]


def test_unit_mismatch_legit_scale_conversion_is_not_flagged():
    facts = [{"id": "fH", "texto": "Deuda de 4.000 millones EUR.", "fuente": "Balance 2025"}]
    assert _unitm("La deuda registrada es de 4 mil millones segun el balance de esta tesis.", facts) == []
    assert _unitm("La deuda registrada es de 4.000 millones segun el balance de esta tesis.", facts) == []
    assert _unitm("La deuda registrada es de 5 mil millones segun el balance de esta tesis.", facts) == ["como_se_construye"]
    assert _unitm("La deuda registrada es de 4 millones segun el balance de esta tesis.", facts) == ["como_se_construye"]
    in_fuente = [{"id": "fH", "texto": "Sin cifras.", "fuente": "Balance: 4.000 millones EUR"}]
    assert _unitm("La deuda registrada es de 4 mil millones segun el balance de esta tesis.", in_fuente) == []


def test_unit_mismatch_pct_words_and_cross_currency_underestimate():
    facts = [{"id": "fH", "texto": "Margen del 45 por ciento.", "fuente": "s"}]
    assert _unitm("El margen registrado es del 45 % segun el modelo de esta tesis provisional.", facts) == []
    assert _unitm("El margen registrado es del 45 % segun el modelo de esta tesis provisional.") == ["como_se_construye"]
    # Divisas distintas comparten clase «moneda»: el cruce USD/EUR no se mide aun.
    usd = [{"id": "fH", "texto": "Coste de 8 USD por accion.", "fuente": "s"}]
    assert _unitm("El coste registrado es de 8 EUR por accion segun el modelo de esta tesis.", usd) == []


def test_unit_mismatch_ignores_figures_without_unit_and_strips_markup():
    assert _unitm("Hay 3 supuestos y 2026 registros en la valoracion de esta tesis provisional.") == []
    facts = [{"id": "fH", "texto": "Sin cifras.", "fuente": "s"}]
    assert _unitm("El margen registrado es del <b>45</b> % segun el modelo de esta tesis provisional.", facts) == ["como_se_construye"]


def test_unit_mismatch_reports_each_section_once():
    facts = [{"id": "fH", "texto": "Sin cifras.", "fuente": "s"}]
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": ["Margen del 45 % segun el registro.", "Otro del 46 % segun el registro."]},
        {"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": ["Texto limpio sin cifras con unidad alguna."]},
    ]}
    assert svc.sections_with_unit_mismatched_figures(parsed, facts) == ["que_sabemos"]


def test_unit_mismatch_log_does_not_change_acceptance_and_has_no_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][0]["parrafos"][0] += " El mercado descuenta 800.00 millones de capitalizacion segun el cruce registrado."
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out)) is not None
    msgs = [r.getMessage() for r in caplog.records if "cifra_unidad_no_anclada" in r.getMessage()]
    assert msgs == ["narrativa extensa: cifra_unidad_no_anclada secciones=['que_sabemos'] modelo=deepseek-v4.1-flash"]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts))) is not None
    assert not [r for r in caplog.records if "cifra_unidad_no_anclada" in r.getMessage()]


def test_unit_mismatch_measurement_failure_never_breaks_the_narrative(context, caplog, monkeypatch):
    import logging

    def boom(_parsed, _facts):
        raise RuntimeError("fallo de medicion")

    monkeypatch.setattr(svc, "sections_with_unit_mismatched_figures", boom)
    facts = _facts()
    with caplog.at_level(logging.ERROR, logger="app.services.thesis_deep_narrative"):
        result = _call(context, Provider(payload=_model_output(facts)))
    assert result is not None and result["sections"]
    assert any("medicion_cifras_fallo" in r.getMessage() for r in caplog.records)


def test_scaled_unit_pairs_pin_canonical_form_and_tag():
    assert svc._scaled_unit_pairs("Deuda de 5 millones y margen del 45 %.") == {
        ("5000000", "escala"), ("45", "pct"),
    }
    assert svc._scaled_unit_pairs("Deuda de 5 mil millones.") == {("5000000000", "escala")}
    assert svc._scaled_unit_pairs("Coste de 8 USD.") == {("8", "moneda")}
    # Una cifra malformada no frena el escaneo de las que vienen despues.
    assert svc._scaled_unit_pairs("Datos 1.2.3 % y 45 %.") == {("45", "pct")}


def test_scaled_unit_pairs_decimal_scale_has_no_trailing_dot_zero():
    # Sin .normalize() la forma seria '1500000.0' y «1,5 millones» no anclaria
    # contra «1.500.000» del pack: este par fija la forma canonica exacta.
    assert svc._scaled_unit_pairs("Deuda de 1,5 millones.") == {("1500000", "escala")}
    assert svc._scaled_unit_pairs("Deuda de 2,25 mil millones.") == {("2250000000", "escala")}
    # Caso cruzado NO anclado a proposito: «1.500.000 EUR» (moneda) no ancla
    # «1,5 millones» (escala); la conversion moneda<->escala es frecuente y
    # legitima, asi que la serie puede sobrecontarla. Se decide con prod.


def _unm(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_unanchored_months(parsed, facts)


def test_unanchored_months_full_names_and_abbreviations():
    facts = [{"id": "fH", "texto": "Proximo hito el 1 oct 2026 y revision en septiembre.", "fuente": "s"}]
    assert _unm("El hito es el 1 oct 2026 segun el registro de esta tesis.", facts) == []
    assert _unm("El hito llega el 8 de octubre de 2026 segun el registro de esta tesis.", facts) == []
    assert _unm("La revision es en septiembre segun el registro de esta tesis.", facts) == []
    assert _unm("El dividendo llega en noviembre segun el registro de esta tesis.", facts) == ["como_se_construye"]
    assert _unm("En enero y noviembre pesan segun el registro de esta tesis.", facts) == ["como_se_construye"]
    # Un mes al inicio de frase con mayuscula no se mide (se mide de menos).
    assert _unm("Enero marca el cierre segun el registro de esta tesis.", [{"id": "fH", "texto": "Sin meses.", "fuente": "s"}]) == []


def test_unanchored_months_pack_accumulates_across_facts():
    # Con |= el paquete acumula todos los hechos: con = solo anclaria el
    # ultimo y «octubre» quedaria suelto aunque el primer hecho lo traiga.
    facts = [
        {"id": "fH", "texto": "Hito en octubre.", "fuente": "s"},
        {"id": "fJ", "texto": "Revision en septiembre.", "fuente": "s"},
    ]
    assert _unm("El hito llega en octubre segun el registro de esta tesis.", facts) == []
    assert _unm("La revision es en septiembre segun el registro de esta tesis.", facts) == []
    assert _unm("El dividendo llega en enero segun el registro de esta tesis.", facts) == ["como_se_construye"]


def test_unanchored_months_pack_matches_case_insensitively_and_fuente_anchors():
    # El paquete ancla con IGNORECASE: «Octubre 2026» o «MARZO» si anclan.
    facts = [{"id": "fH", "texto": "Hito en Octubre 2026.", "fuente": "s"}]
    assert _unm("El hito llega en octubre segun el registro de esta tesis.", facts) == []
    facts_upper = [{"id": "fH", "texto": "Sin meses.", "fuente": "El dividendo de MARZO ya esta."}]
    assert _unm("El cobro es en marzo segun el registro de esta tesis.", facts_upper) == []
    # La salida con mayuscula no se detecta (falso negativo declarado).
    assert _unm("El cobro es en Marzo segun el registro de esta tesis.", facts) == []


def test_unanchored_months_year_edge_cases():
    facts = [{"id": "fH", "texto": "hito en octubre", "fuente": "s"}]
    # El ano debe ser 19xx/20xx de exactamente 4 cifras.
    assert _unm("Hito en nov 20265 segun el registro de esta tesis.", facts) == []
    assert _unm("Hito en nov 3026 segun el registro de esta tesis.", facts) == []
    assert _unm("Hito en nov 2026 segun el registro de esta tesis.", facts) == ["como_se_construye"]
    # El lookbehind (?<!\w) evita que «xoct 2026» cuente como mes; el paquete
    # no debe traer ese mes, o el test no discrimina (anclaria igual).
    sin_meses = [{"id": "fH", "texto": "Sin meses.", "fuente": "s"}]
    assert _unm("Hito en xoct 2026 segun el registro de esta tesis.", sin_meses) == []
    assert _unm("Hito en oct 2026 segun el registro de esta tesis.", sin_meses) == ["como_se_construye"]


def test_unanchored_months_ignores_known_false_positive_shapes():
    facts = [{"id": "fH", "texto": "Sin meses.", "fuente": "s"}]
    # Sin ano pegado, «mar»/«may» no son mes: cota superior documentada.
    assert _unm("El mar de dudas segun el registro de esta tesis.", facts) == []
    assert _unm("Revenue may grow segun el registro de esta tesis.", facts) == []


def test_unanchored_months_reports_each_section_once_and_strips_markup():
    facts = [{"id": "fH", "texto": "Sin meses.", "fuente": "s"}]
    # Sin _strip_markup, «__noviembre__» no tendria frontera de palabra (el
    # guion bajo es \w) y el mes se perderia: fijo el caso del enfasis con _.
    assert _unm("Cobro en __noviembre__ segun el registro de esta tesis.", facts) == ["como_se_construye"]
    # El enfasis simple «_noviembre_» NO lo quita _strip_markup (solo **, __
    # y `): el mes se pierde igual. Falso negativo declarado, se mide de menos.
    assert _unm("Cobro en _noviembre_ segun el registro de esta tesis.", facts) == []
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": ["Cobro en <b>noviembre</b> segun el registro.", "Y en diciembre segun el registro."]},
        {"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": ["Texto sin mes alguno en el registro."]},
    ]}
    assert svc.sections_with_unanchored_months(parsed, facts) == ["que_sabemos"]


def test_unanchored_months_log_does_not_change_acceptance_and_has_no_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][1]["parrafos"] = ["Con los supuestos de este DCF inverso, el catalyst llegaria en noviembre, interpretado en el marco Advertising / attention platform del modelo."]
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out)) is not None
    msgs = [r.getMessage() for r in caplog.records if "mes_no_anclado" in r.getMessage()]
    assert msgs == ["narrativa extensa: mes_no_anclado secciones=['como_se_construye'] modelo=deepseek-v4.1-flash"]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts))) is not None
    assert not [r for r in caplog.records if "mes_no_anclado" in r.getMessage()]


def test_unanchored_months_measurement_failure_keeps_accepted_narrative(context, caplog, monkeypatch):
    """Un error en la medición de meses no modifica el resultado validado."""
    import logging

    def boom(_parsed, _facts):
        raise RuntimeError("fallo de medicion de meses")

    monkeypatch.setattr(svc, "sections_with_unanchored_months", boom)
    facts = _facts()
    valid = _model_output(facts)
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        result = _call(context, Provider(payload=valid))
    assert result is not None and result["sections"]
    msgs = [r.getMessage() for r in caplog.records]
    # Mensaje de error exacto: fija el literal, el modelo y sus argumentos.
    assert "narrativa extensa: medicion_cifras_fallo modelo=deepseek-v4.1-flash" in msgs


def _unt(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_unanchored_tickers(parsed, facts)


def test_unanchored_tickers_flagged_and_anchored():
    facts = [{"id": "fH", "texto": "META cotiza a 733.12 USD.", "fuente": "s"}]
    # La sigla del paquete ancla (texto o fuente); la ajena se marca.
    assert _unt("META registra un cruce razonable segun esta tesis provisional.", facts) == []
    assert _unt("ASTS aparece de repente en el analisis de esta tesis provisional.", facts) == ["como_se_construye"]
    in_fuente = [{"id": "fH", "texto": "Sin siglas en el texto.", "fuente": "Memo ASTS 2026"}]
    assert _unt("ASTS anclada en la fuente del hecho de esta tesis provisional.", in_fuente) == []


def test_unanchored_tickers_acronyms_are_known_upper_bound():
    # Cota superior declarada: un acronimo financiero que el paquete no trae
    # literalmente cuenta como sigla no anclada; NO endurecer con esta serie.
    facts = [{"id": "fH", "texto": "Sin siglas en el texto.", "fuente": "s"}]
    assert _unt("Este DCF inverso exige crecimiento segun el registro de la tesis.", facts) == ["como_se_construye"]
    facts_dcf = [{"id": "fH", "texto": "Valoracion por DCF inverso.", "fuente": "s"}]
    assert _unt("Este DCF inverso exige crecimiento segun el registro de la tesis.", facts_dcf) == []


def test_unanchored_tickers_reports_each_section_once_and_strips_markup():
    facts = [{"id": "fH", "texto": "Sin siglas en el texto.", "fuente": "s"}]
    assert _unt("Cruce de <b>ASTS</b> segun el registro de esta tesis provisional.", facts) == ["como_se_construye"]
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": ["ASTS y GOOG segun el registro.", "AMZN segun el registro."]},
        {"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": ["texto sin siglas en el registro de la tesis."]},
    ]}
    assert svc.sections_with_unanchored_tickers(parsed, facts) == ["que_sabemos"]


def test_unanchored_tickers_log_does_not_change_acceptance_and_has_no_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][1]["parrafos"] = ["Con los supuestos de este modelo, la comparacion con ASTS ilustra la exigencia de crecimiento registrada, interpretada en el marco Advertising / attention platform del motor interno de valoracion."]
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out)) is not None
    msgs = [r.getMessage() for r in caplog.records if "ticker_no_anclado" in r.getMessage()]
    assert msgs == ["narrativa extensa: ticker_no_anclado secciones=['como_se_construye'] modelo=deepseek-v4.1-flash"]


def test_unanchored_tickers_strip_markup_double_underscore():
    # Reserva R3: sin _strip_markup, «__ASTS__» no tendria frontera de palabra
    # (el guion bajo es \w) y la sigla se perderia.
    facts = [{"id": "fH", "texto": "Sin siglas en el texto.", "fuente": "s"}]
    assert _unt("Cruce de __ASTS__ segun el registro de esta tesis provisional.", facts) == ["como_se_construye"]


def test_unanchored_tickers_length_window_2_to_6_chars():
    # Reserva R1: el rango es [A-Z][A-Z0-9]{1,5}: 1 letra no es sigla, 7+ no es
    # sigla; de 2 a 6 si. Con 7+ el mutante {1,6} la contaria.
    facts = [{"id": "fH", "texto": "Sin siglas en el texto.", "fuente": "s"}]
    assert _unt("Cruce de AB segun el registro de esta tesis provisional larga.", facts) == ["como_se_construye"]
    assert _unt("Cruce de ABCDEF segun el registro de esta tesis provisional.", facts) == ["como_se_construye"]
    assert _unt("Cruce de ABCDEFG segun el registro de esta tesis provisional.", facts) == []
    assert _unt("Cruce de A largo segun el registro de esta tesis provisional.", facts) == []
    # Forma con punto (1-2 letras tras el punto): se fija sobre el regex —
    # a nivel seccion «ABCDEF.XYZ» marcaria igual por la base «ABCDEF».
    assert svc._TICKER_RE.findall("ABCDEF.XY") == ["ABCDEF.XY"]
    # Con 3 letras tras el punto no hay forma con punto: casan base y cola
    # por separado; el mutante {1,2}->{1,3} las pegaria en una sola.
    assert svc._TICKER_RE.findall("ABCDEF.XYZ") == ["ABCDEF", "XYZ"]


def test_requested_model_is_none_not_empty_string_when_router_fails(context):
    """La traza honesta distingue None (router fallo) de cualquier cadena:
    llega a narrative_model_trace como null, no como ""."""
    facts = _facts()
    provider = Provider(payload=_model_output(facts))
    # paid_model_risk (fail-closed) tambien resuelve: el router debe morir en
    # la SEGUNDA resolucion (la sonda de coste pasa, la traza falla).
    calls = {"n": 0}

    def flaky(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return "deepseek-v4.1-flash"
        raise RuntimeError("router caido")

    provider.model_router = SimpleNamespace(resolve=flaky)
    result = _call(context, provider)
    assert result is not None
    assert result["requested_model"] is None


def _cur(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_currency_mismatched_figures(parsed, facts)


def test_currency_mismatch_flagged_and_anchored():
    facts = [{"id": "fH", "texto": "META cotiza a 733.12 USD.", "fuente": "s"}]
    # El valor ancla pero solo con OTRA divisa: se marca.
    assert _cur("El precio de 733.12 EUR registrado en esta tesis provisional.", facts) == ["como_se_construye"]
    # Misma divisa ancla; el simbolo equivale al codigo.
    assert _cur("El precio de 733.12 USD registrado en esta tesis provisional.", facts) == []
    assert _cur("El precio de 733.12 $ registrado en esta tesis provisional.", facts) == []
    assert _cur("El precio de 733.12 dólares registrado en esta tesis provisional.", facts) == []
    facts_eur = [{"id": "fH", "texto": "El valor esperado es 810.00 EUR.", "fuente": "s"}]
    assert _cur("El valor esperado de 810.00 € registrado en esta tesis provisional.", facts_eur) == []
    assert _cur("El valor esperado de 810.00 euros registrado en esta tesis provisional.", facts_eur) == []
    # GBP y GBX son divisas distintas.
    facts_gbp = [{"id": "fH", "texto": "Valor justo 42.55 GBP.", "fuente": "s"}]
    assert _cur("El valor justo de 42.55 GBX registrado en esta tesis provisional.", facts_gbp) == ["como_se_construye"]
    assert _cur("El valor justo de 42.55 GBP registrado en esta tesis provisional.", facts_gbp) == []
    # GBP tampoco es EUR: el canon debe distinguir cada divisa (mutante gbp->EUR).
    assert _cur("El valor justo de 42.55 EUR registrado en esta tesis provisional.", facts_gbp) == ["como_se_construye"]
    # Cifra y divisa pegadas («810.00€») tambien cuentan (mutante \s? -> \s).
    facts_usd810 = [{"id": "fH", "texto": "El valor esperado es 810.00 USD.", "fuente": "s"}]
    assert _cur("El valor esperado de 810.00€ registrado en esta tesis provisional.", facts_usd810) == ["como_se_construye"]
    facts_eur810 = [{"id": "fH", "texto": "El valor esperado es 810.00 EUR.", "fuente": "s"}]
    assert _cur("El valor esperado de 810.00€ registrado en esta tesis provisional.", facts_eur810) == []
    # Ancla tambien por la fuente del hecho.
    in_fuente = [{"id": "fH", "texto": "Sin cifras con divisa.", "fuente": "Precio 733.12 USD"}]
    assert _cur("El precio de 733.12 USD registrado en esta tesis provisional.", in_fuente) == []
    assert _cur("El precio de 733.12 EUR registrado en esta tesis provisional.", in_fuente) == ["como_se_construye"]


def test_currency_mismatch_value_without_currency_anchor_is_not_repeated():
    facts = [{"id": "fH", "texto": "META cotiza a 733.12 USD.", "fuente": "s"}]
    # El valor no esta en el paquete con ninguna divisa: ya lo cuentan las
    # series de cifras, aqui no se repite.
    assert _cur("El precio de 999.99 EUR registrado en esta tesis provisional.", facts) == []
    # Cota superior: un valor del paquete SIN divisa no ancla para esta serie.
    facts_plain = [{"id": "fH", "texto": "El rango llega a 950.00 en el modelo.", "fuente": "s"}]
    assert _cur("El tope de 950.00 EUR registrado en esta tesis provisional.", facts_plain) == []
    # Sin divisa explicita en la salida no se mide esta serie.
    assert _cur("El precio de 733.12 a secas registrado en esta tesis provisional.", facts) == []


def test_currency_mismatch_reports_each_section_once_and_strips_markup():
    facts = [{"id": "fH", "texto": "META cotiza a 733.12 USD.", "fuente": "s"}]
    assert _cur("Cruce de <b>733.12 EUR</b> segun el registro de esta tesis provisional.", facts) == ["como_se_construye"]
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": ["733.12 EUR segun el registro.", "733.12 GBP segun el registro."]},
        {"id": "como_se_construye", "fact_ids": ["fH"], "parrafos": ["733.12 USD segun el registro de la tesis."]},
    ]}
    assert svc.sections_with_currency_mismatched_figures(parsed, facts) == ["que_sabemos"]


def test_currency_mismatch_log_does_not_change_acceptance_and_has_no_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][1]["parrafos"] = ["Con los supuestos de este modelo, el precio de 733.12 EUR registrado ilustra la exigencia de crecimiento, interpretada en el marco Advertising / attention platform del motor interno de valoracion."]
    out["secciones"][1]["fact_ids"].append("fB")
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out)) is not None
    msgs = [r.getMessage() for r in caplog.records if "divisa_no_anclada" in r.getMessage()]
    assert msgs == ["narrativa extensa: divisa_no_anclada secciones=['como_se_construye'] modelo=deepseek-v4.1-flash"]


def _fieldm(paragraph, facts=None):
    facts = facts or _facts()
    parsed = {"secciones": [{"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": [paragraph]}]}
    return svc.sections_with_field_mismatched_figures(parsed, facts)


def test_field_figure_probe_crossed_scenarios_are_measured():
    # El 600.00 es el escenario pesimista del paquete; el base es 800.00.
    assert _fieldm("El escenario base del modelo es 600.00 USD por accion segun el motor interno.") == ["que_sabemos"]
    assert _fieldm("El escenario pesimista es 800.00 USD por accion segun el motor interno de la tesis.") == ["que_sabemos"]
    # Atribuciones correctas anclan, con cualquiera de las dos superficies numericas.
    assert _fieldm("El escenario base del modelo es 800.00 USD por accion segun el motor interno.") == []
    assert _fieldm("El escenario base del modelo es 800,00 USD por accion segun el motor interno.") == []
    assert _fieldm("El margen de seguridad es del 9,1 % segun el motor interno de esta tesis.") == []
    assert _fieldm("El crecimiento de ingresos exigido es del 12,5 % anual segun el modelo interno.") == []


def test_field_figure_probe_narrow_pattern_and_no_anchor_cases():
    # La cifra mas cercana decide: la primera de la frase tras la etiqueta.
    assert _fieldm("El escenario base es 800.00 USD y el pesimista queda lejos de 600.00 USD hoy.") == []
    # Etiqueta sin cifra en la frase: no se juzga.
    assert _fieldm("El valor esperado registrado en esta tesis sigue siendo provisional y prudente.") == []
    # Parafrasis fuera del patron estrecho: no se miden.
    assert _fieldm("El precio base del modelo es 600.00 USD por accion segun el motor interno.") == []
    assert _fieldm("El margen de seguridad de la valoracion queda en terreno positivo y prudente.") == []
    # Etiqueta sin cifra en el paquete: no ancla.
    facts_nd = [{"id": "fH", "texto": "Escenario pesimista (bear) N/D. Sin dato.", "fuente": "s"}]
    assert _fieldm("El escenario pesimista es 800.00 USD por accion segun el motor interno.", facts_nd) == []
    # Paquete sin etiquetas: no ancla.
    facts_no = [{"id": "fH", "texto": "Sin etiquetas conocidas aqui.", "fuente": "s"}]
    assert _fieldm("El escenario base es 600.00 USD por accion segun el motor interno.", facts_no) == []
    # La etiqueta del paquete se reconoce con cualquier capitalizacion.
    assert _fieldm("El ESCENARIO BASE del modelo es 800.00 USD por accion segun el motor interno.") == []


def test_crossed_scenario_falls_back_to_factual_and_logs_rule_without_content(context, caplog):
    import logging

    facts = _facts()
    out = _model_output(facts)
    out["secciones"][0]["parrafos"][0] = (
        "Meta Platforms cotiza a 733.12 USD frente a un escenario base del modelo de 600.00 USD "
        "por accion, con un rango que va del escenario pesimista de 800.00 USD al optimista de "
        "950.00 USD y un valor esperado de 810.00 USD. Ese cruce deja un margen de seguridad "
        "del 9,1 % respecto del valor esperado registrado en esta tesis, siempre con los "
        "supuestos del motor interno."
    )
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        provider = Provider(payload=out)
        result = _call(context, provider)
    assert result is not None and result["mode"] == "factual"
    assert result["fallback_reason"] == "validation_failed" and provider.calls == 2
    assert any("Escenario base del modelo: 800.00 USD" in line
               for section in result["sections"] for line in section["parrafos"])
    msgs = [r.getMessage() for r in caplog.records if "escenario_importe_no_anclado" in r.getMessage()]
    assert len(msgs) == 2 and all("600.00" not in msg for msg in msgs)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=_model_output(facts)))["mode"] == "llm"
    assert not [r for r in caplog.records if "campo_cifra_no_anclada" in r.getMessage()]


def test_field_figure_measurement_reports_each_section_once():
    facts = _facts()
    parsed = {"secciones": [
        {"id": "que_sabemos", "fact_ids": ["fH"], "parrafos": [
            "El escenario base es 600.00 USD por accion segun el motor interno de la tesis.",
            "El escenario pesimista es 800.00 USD por accion segun el motor interno de hoy.",
        ]},
        {"id": "lo_que_no_sabemos", "fact_ids": ["fH"], "parrafos": [
            "El valor esperado es 600.00 USD por accion segun el motor interno de la tesis.",
        ]},
    ]}
    assert svc.sections_with_field_mismatched_figures(parsed, facts) == ["que_sabemos", "lo_que_no_sabemos"]


def test_field_figure_sentence_cut_and_ambiguous_surfaces():
    # La frase corta en punto-espacio: la cifra de la frase siguiente no se usa.
    assert _fieldm("El valor esperado sigue siendo provisional y prudente. El escenario base es 800.00 USD.") == []
    # Con la etiqueta en la segunda frase, la cifra SI se juzga (pinea el corte desde la etiqueta).
    assert _fieldm("Introduccion breve. El valor esperado es 600.00 USD por accion segun el modelo.") == ["que_sabemos"]
    # Superficie ambigua en la salida: se salta y decide la siguiente cifra de la frase.
    assert _fieldm("El escenario base es 1.250 segun el formato raro y 600.00 USD por accion.") == ["que_sabemos"]
    # Superficie ambigua en el paquete: la etiqueta no ancla (nunca decide).
    facts_amb = [{"id": "fH", "texto": "Escenario base del modelo: 1.250 USD.", "fuente": "s"}]
    assert _fieldm("El escenario base es 1,250 USD por accion segun el motor interno.", facts_amb) == []


def test_field_figure_pack_scan_and_label_not_in_pack():
    # Una etiqueta ya anclada no corta el escaneo del resto del hecho.
    facts = [
        {"id": "fB", "texto": "Escenario base del modelo: 800.00 USD por accion.", "fuente": "s"},
        {"id": "fM", "texto": "(escenario base de 800.00 USD; margen de seguridad del 9,1 %).", "fuente": "s"},
    ]
    assert _fieldm("El margen de seguridad es del 41,5 % segun el motor interno de la tesis.", facts) == ["que_sabemos"]
    # Una etiqueta sin ancla no corta el escaneo del resto del parrafo.
    facts_base = [{"id": "fB", "texto": "Escenario base del modelo: 800.00 USD por accion.", "fuente": "s"}]
    assert _fieldm("El valor esperado es provisional. El escenario base es 600.00 USD por accion.", facts_base) == ["que_sabemos"]


def _facts_fundamentals(*ffs):
    return svc.fact_pack(
        _company(), _valuation(), _long_term_model(),
        "La publicidad sigue monetizando.", NEWS,
        financial_facts=list(ffs),
    )


def test_field_figure_probe_flags_crossed_fundamental_margin():
    # Hueco verificado en main: la guarda dura admite 12,5 % porque SI esta
    # en el paquete (crecimiento del DCF); a nivel de campo es ajena.
    facts = _facts_fundamentals(
        _ff("fcf_margin", "0.25", "decimal", "2025-12-31:FY", is_reported=False)
    )
    assert _fieldm("El margen de FCF de META es del 12,5 % segun las cuentas reportadas.", facts) == ["que_sabemos"]
    assert _fieldm("El margen de FCF de META es del 25,0 % segun las cuentas reportadas.", facts) == []


def test_field_figure_probe_flags_crossed_revenue_and_passes_correct():
    facts = _facts_fundamentals(_ff("revenue", 100000000000, "USD", "2025-12-31:FY"))
    assert _fieldm("Los ingresos de META fueron de 90 mil M USD en el ano reportado.", facts) == ["que_sabemos"]
    assert _fieldm("Los ingresos de META fueron de 100 mil M USD en el ano reportado.", facts) == []


def test_field_figure_probe_skips_label_with_two_distinct_pack_figures():
    # Regla de duplicados: dos periodos de la misma metrica no anclan (cierra
    # con datos la reserva «el primer hecho gana» del auditor).
    facts = _facts_fundamentals(
        _ff("revenue", 100000000000, "USD", "2025-12-31:FY"),
        _ff("revenue", 90000000000, "USD", "2024-12-31:FY"),
    )
    assert _fieldm("Los ingresos de META fueron de 500 mil M USD en el ano reportado.", facts) == []


def test_field_figure_probe_skips_growth_when_dcf_and_fundamental_disagree():
    # «crecimiento de ingresos» del DCF (12,5 %) y del fundamental (25,0 %)
    # chocan en el paquete: dos cifras distintas, la etiqueta no ancla.
    facts = _facts_fundamentals(_ff("revenue_growth", "0.25", "decimal", "2025-12-31:FY"))
    assert _fieldm("El crecimiento de ingresos de META fue del 40,0 % segun el modelo.", facts) == []


def test_field_figure_probe_ignores_unit_class_mismatch_growth_vs_level():
    # «Los ingresos crecen un 45,0 %» no se juzga contra el NIVEL de
    # ingresos (cifra monetaria): la clase de unidad no coincide.
    facts = _facts_fundamentals(_ff("revenue", 100000000000, "USD", "2025-12-31:FY"))
    assert _fieldm("Los ingresos de META crecen un 45,0 % interanual segun el modelo.", facts) == []


def test_field_figure_probe_longest_label_wins_over_ingresos():
    # «crecimiento de ingresos» (DCF 12,5 %) gana a «ingresos» (100 mil M):
    # la frase se juzga contra el crecimiento, no contra el nivel.
    facts = _facts_fundamentals(_ff("revenue", 100000000000, "USD", "2025-12-31:FY"))
    assert _fieldm("El crecimiento de ingresos de META fue del 25,0 % segun el modelo.", facts) == ["que_sabemos"]


def test_field_figure_log_fires_for_fundamental_crossing(context, caplog):
    import logging

    ffs = [_ff("fcf_margin", "0.25", "decimal", "2025-12-31:FY", is_reported=False)]
    facts = _facts_fundamentals(*ffs)
    out = _model_output(facts)
    out["secciones"][0]["parrafos"][0] = (
        "El margen de FCF de META es del 12,5 % segun las cuentas reportadas de la empresa."
    )
    out["secciones"][0]["fact_ids"].append("fH")
    with caplog.at_level(logging.WARNING, logger="app.services.thesis_deep_narrative"):
        assert _call(context, Provider(payload=out), financial_facts=ffs) is not None
    msgs = [r.getMessage() for r in caplog.records if "campo_cifra_no_anclada" in r.getMessage()]
    assert msgs == ["narrativa extensa: campo_cifra_no_anclada secciones=['que_sabemos'] modelo=deepseek-v4.1-flash"]


def test_field_figure_probe_judges_pct_stuck_to_figure():
    # «77,0%» pegado tambien se juzga: _NUMBER_RE incluye el % en el token,
    # no solo en la cola. Regresion detectada en auditoria.
    assert _fieldm("El margen de seguridad es del 77,0% segun el modelo.") == ["que_sabemos"]
    assert _fieldm("El margen de seguridad es del 9,1% segun el modelo.") == []


def test_field_figure_probe_judges_stuck_pct_on_fundamental():
    facts = _facts_fundamentals(
        _ff("fcf_margin", "0.25", "decimal", "2025-12-31:FY", is_reported=False)
    )
    assert _fieldm("El margen de FCF de META es del 12,5% segun las cuentas reportadas.", facts) == ["que_sabemos"]
    assert _fieldm("El margen de FCF de META es del 25,0% segun las cuentas reportadas.", facts) == []


def test_field_figure_probe_ignores_last_price_form():
    # Cota declarada: «ultimo precio registrado» no es etiqueta del paquete
    # (la fecha se interpone entre etiqueta y cifra): no se mide.
    assert _fieldm("El ultimo precio registrado de META fue 999.00 USD el 3 de diciembre de 2026.") == []


# ------------------------------------------ sonda campo-cifra vs fact_pack real
#
# La sonda campo-cifra se pineó con paquetes sintéticos. Estos pines la atan al
# ``fact_pack`` REAL con valoración, fundamentales y supuestos: si el builder
# cambia una etiqueta, la sonda se queda ciega y este test falla.


def _real_pack():
    ffacts = [
        _ff("revenue", 164501000000, "USD", "FY2025"),
        _ff("free_cash_flow", 54069000000, "USD", "FY2025"),
        _ff("fcf_margin", "0.3287", "ratio", "FY2025"),
        _ff("revenue_growth", "0.21", "ratio", "FY2025"),
        _ff("operating_cash_flow", 91328000000, "USD", "FY2025"),
        _ff("capital_expenditure", 37260000000, "USD", "FY2025"),
        _ff("net_debt", -20000000000, "USD", "FY2025"),
        _ff("shares_diluted", 2565000000, "shares", "FY2025"),
        _ff("cash_and_equivalents", 77814000000, "USD", "FY2025"),
        _ff("total_debt", 58823000000, "USD", "FY2025"),
    ]
    return svc.fact_pack(_company(), _valuation(), _ltm_full(), None, [], None, None, financial_facts=ffacts)


def _real_field(paragraph):
    parsed = {"secciones": [{"id": "s", "fact_ids": [], "parrafos": [paragraph]}]}
    return svc.sections_with_field_mismatched_figures(parsed, _real_pack())


def test_campo_cifra_ancla_las_etiquetas_del_pack_real():
    # (etiqueta en la salida, cifra correcta del pack real, cifra cruzada)
    cases = [
        ("El escenario base del modelo es {} USD.", "800.00", "600.00"),
        ("El escenario pesimista es {} USD.", "600.00", "800.00"),
        ("El escenario optimista es {} USD.", "950.00", "600.00"),
        ("El valor esperado del modelo es {} USD.", "810.00", "800.00"),
        ("Los ingresos de META fueron {} USD.", "164,5 mil M", "54,07 mil M"),
        ("El flujo de caja libre fue {} USD.", "54,07 mil M", "164,5 mil M"),
        ("El flujo de caja operativo fue {} USD.", "91,33 mil M", "54,07 mil M"),
        ("El gasto de capital fue {} USD.", "37,26 mil M", "91,33 mil M"),
        ("La deuda total fue {} USD.", "58,82 mil M", "77,81 mil M"),
        ("El efectivo y equivalentes fue {} USD.", "77,81 mil M", "58,82 mil M"),
    ]
    for template, good, crossed in cases:
        assert _real_field(template.format(good)) == [], template
        assert _real_field(template.format(crossed)) == ["s"], template


def test_campo_cifra_margenes_porcentuales_del_pack_real():
    assert _real_field("El margen de seguridad es del 9,1 % hoy.") == []
    assert _real_field("El margen de seguridad es del 40,0 % hoy.") == ["s"]
    assert _real_field("El margen de fcf fue del 32,9 % en el año.") == []
    assert _real_field("El margen de fcf fue del 12,0 % en el año.") == ["s"]


def test_campo_cifra_crecimiento_de_ingresos_no_ancla_por_duplicados():
    """Testigo negativo de la regla de duplicados: el pack real trae tres cifras
    distintas (DCF inverso 12,5 %, supuestos 12,0 %, fundamental 21,0 %), así que
    la etiqueta no ancla y ninguna cifra se mide como cruzada."""
    pack = _real_pack()
    textos = " ".join(f["texto"] for f in pack)
    assert "crecimiento de ingresos del 12,5 %" in textos
    assert "crecimiento de ingresos del 12,0 %" in textos
    assert "Crecimiento de ingresos de META: 21,0 %" in textos
    assert _real_field("El crecimiento de ingresos fue del 21,0 % en el año.") == []
    assert _real_field("El crecimiento de ingresos fue del 5,0 % en el año.") == []


def test_deriva_de_etiqueta_del_builder_dejaria_ciega_la_sonda_de_tesis():
    pack = _real_pack()
    parsed = {"secciones": [{"id": "s", "fact_ids": [], "parrafos": ["El escenario base del modelo es 600.00 USD."]}]}
    assert svc.sections_with_field_mismatched_figures(parsed, pack) == ["s"]  # hoy mide
    drifted = [{**f, "texto": f["texto"].replace("Escenario base", "Caso central")} for f in pack]
    assert svc.sections_with_field_mismatched_figures(parsed, drifted) == []  # con deriva, ciega


# ------------------------------------- pin de diseño: etiquetas largas y cortas


def test_etiquetas_campo_cifra_ninguna_es_prefijo_de_otra():
    """Premisa del orden largo-primero en _FIELD_LABEL_RE: ninguna etiqueta es
    prefijo de otra, así que dos etiquetas no compiten por el mismo inicio y el
    orden de la alternancia no cambia el resultado. Si alguien añade una
    etiqueta que sea prefijo de otra («ingresos netos» vs «ingresos»), este test
    falla y obliga a decidir el orden a propósito."""
    labels = svc._FIELD_LABELS
    for a in labels:
        for b in labels:
            if a != b:
                assert not b.startswith(a + " "), (a, b)
                assert not b.startswith(a), (a, b)


def test_etiqueta_larga_consume_a_la_corta_en_su_propio_tramo():
    # «crecimiento de ingresos» no ancla (3 cifras en el pack real) y consume
    # «ingresos»: una cifra de nivel de ingresos tras ella no se juzga contra el
    # nivel de ingresos (clase pct y moneda, y tramo ya consumido).
    assert _real_field("El crecimiento de ingresos fue de 54,07 mil M USD.") == []
    # Par NO anclado: la etiqueta corta suelta sí mide su cifra cruzada.
    assert _real_field("Los ingresos fueron de 54,07 mil M USD.") == ["s"]
    assert _real_field("Los ingresos fueron de 164,5 mil M USD.") == []


def test_fact_pack_labels_figures_with_listing_currency_not_reporting():
    # ADR: cuentas en CNY, precio del listado en USD declarado por la
    # valoracion. Etiquetar con Company.currency (CNY) era el fallo P1-1.
    company = SimpleNamespace(ticker="BABA", name="Alibaba ADR", currency="CNY")
    valuation = {**_valuation(), "value_currency": "USD"}
    facts = svc.fact_pack(company, valuation, _long_term_model(), "", [])
    joined = " ".join(f["texto"] for f in facts)
    assert "733.12 USD" in joined
    assert "CNY" not in joined


def test_fact_pack_rejects_legacy_price_currency_as_value_currency():
    company = SimpleNamespace(ticker="CGEO.L", name="Georgia Capital", currency="GBP")
    valuation = {k: v for k, v in _valuation().items() if k != "value_currency"}
    valuation["currency"] = {"price_currency": "GBP"}
    facts = svc.fact_pack(company, valuation, _long_term_model(), "", [])
    joined = " ".join(f["texto"] for f in facts)
    assert "733.12 GBP" not in joined
    assert "800.00 (divisa no declarada" in joined
    assert "Margen de seguridad" not in joined and "DCF inverso" not in joined


def test_fact_pack_never_falls_back_to_reporting_currency_or_usd():
    # Sin divisa declarada por la valoracion no se etiqueta con la divisa de
    # reporte de la ficha ni con USD: la carencia se dice explicitamente.
    company = SimpleNamespace(ticker="SAN.MC", name="Banco Santander", currency="EUR")
    valuation = {k: v for k, v in _valuation().items() if k != "value_currency"}
    facts = svc.fact_pack(company, valuation, _long_term_model(), "", [])
    joined = " ".join(f["texto"] for f in facts)
    assert "733.12 EUR" not in joined
    assert "733.12 USD" not in joined
    assert "800.00 (divisa no declarada por la valoracion)" in joined
    assert "733.12" not in joined


def test_fact_pack_value_currency_none_means_no_label():
    company = SimpleNamespace(ticker="META", name="Meta", currency="USD")
    valuation = {**_valuation(), "value_currency": None}
    facts = svc.fact_pack(company, valuation, _long_term_model(), "", [])
    joined = " ".join(f["texto"] for f in facts)
    assert "733.12 USD" not in joined
    assert "divisa no declarada" in joined


def test_fact_pack_labels_real_gbx_to_gbp_conversion():
    # Camino real: cierre de Londres en peniques -> resolve_model_price lo
    # convierte a GBP -> la narrativa etiqueta GBP, nunca GBX ni x100.
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.database import Base
    from app.models import Company, MarketPrice, Portfolio, Tenant
    from app.services.valuation_service import resolve_model_price

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="t-gbx"))
        db.flush()
        db.info["tenant_id"] = 1
        company = Company(
            ticker="CGEO.L", name="Georgia Capital", exchange="LONDON STOCK EXCHANGE",
            currency="USD", company_type="standard", valuation_model="standard_dcf",
        )
        db.add(company)
        db.add(Portfolio(name="P", base_currency="EUR", is_default=True))
        db.flush()
        db.add(MarketPrice(company_id=company.id, date=date(2026, 10, 16),
                           close=Decimal("4255"), quote_currency="GBX", source="yfinance"))
        db.commit()
        resolved = resolve_model_price(db, company.id)
    assert resolved is not None and resolved.currency == "GBP"
    valuation = {"status": "ok", "current_price": resolved.value, "base_value": 50.0,
                 "value_currency": resolved.currency,
                 "currency": {"price_currency": resolved.currency, "price_comparable": True, "price_origin": "declared"}}
    facts = svc.fact_pack(
        SimpleNamespace(ticker="CGEO.L", name="Georgia Capital", currency="USD"),
        valuation, _long_term_model(), "", [])
    joined = " ".join(f["texto"] for f in facts)
    assert "42.55 GBP" in joined
    assert "GBX" not in joined
    assert "4255" not in joined


@pytest.mark.parametrize(('title', 'reason'), [
    ('Beneficio confirmado de 987654 USD', 'cifra_no_anclada'),
    ('Exigencia de crecimiento del 12,5 %', 'cifra_no_citada_en_seccion'),
    ('Escenario base de 800.00 USD', None),
])
def test_deep_title_obeys_same_figure_and_citation_gate_as_paragraphs(title, reason):
    facts = _facts()
    payload = _model_output(facts)
    payload['secciones'][0]['titulo'] = title
    sections, got = svc._validate_sections(payload, facts)
    assert got == reason
    assert (sections is None) == (reason is not None)


def test_deep_section_cannot_use_an_unprinted_seventh_locator():
    facts = _facts()
    extras = [dict(id=f'extra{n}', texto='Registro sin cifras.', fuente=f'Registro sintético {name}.')
              for n, name in enumerate(('alfa', 'beta', 'gamma', 'delta', 'épsilon', 'zeta'))]
    payload = _model_output(facts)
    section = payload['secciones'][0]
    section['fact_ids'] = [*(fact['id'] for fact in extras), *section['fact_ids']]
    assert svc._validate_sections(payload, [*facts, *extras])[1] == 'cifra_no_citada_en_seccion'


def test_deterministic_fallback_uses_real_facts_with_citations_and_no_new_figures(context):
    provider = Provider(error=RuntimeError("quota"))
    result = _call(context, provider)
    assert _is_fallback(result)
    assert result["fallback_reason"] == "provider_error"
    text = "\n".join(
        paragraph
        for section in result["sections"]
        for paragraph in section["parrafos"]
    )
    # Valoracion de la misma corrida y titular con medio/fecha/fuente.
    assert "800.00 USD" in text
    assert "Meta eleva el capex" in text
    assert "Fuente:" in text
    assert "sin modelo de lenguaje" in text
    # Ninguna cifra fuera del paquete de hechos (salvo la salvedad, sin cifras).
    facts = _facts()
    allowed, _ = svc._allowed_numbers(facts)
    for section in result["sections"]:
        for paragraph in section["parrafos"]:
            assert not svc._has_unanchored_figure(paragraph, allowed, set())


def test_deterministic_sections_require_minimum_facts():
    assert svc.deterministic_sections([], "provider_error") == []
    assert svc.deterministic_sections(_facts()[:2], "provider_error") == []


@pytest.mark.parametrize(('original', 'candidate', 'reason'), [
    ('base del modelo de 800.00 USD', 'base del modelo de 600.00 USD', 'escenario_importe_no_anclado'),
    ('base del modelo de 800.00 USD', 'base del modelo de 800.00 EUR', 'escenario_divisa_no_anclada'),
    ('base del modelo de 800.00 USD', 'base del modelo de 800,00 USD', None),
])
def test_known_scenario_value_and_currency_follow_the_same_valuation_fact(original, candidate, reason):
    facts = _facts()
    payload = _model_output(facts)
    section = payload['secciones'][0]
    section['parrafos'][0] = section['parrafos'][0].replace(original, candidate)
    assert candidate in section['parrafos'][0]
    result, actual = svc._validate_sections(payload, facts)
    assert actual == reason
    assert (result is None) == (reason is not None)


@pytest.mark.parametrize(('title', 'reason'), [
    ('Escenario base: 800.00 EUR', 'escenario_divisa_no_anclada'),
    ('Escenario base: 600.00 USD', 'escenario_importe_no_anclado'),
    ('Escenario base: 800,00 USD', None),
    ('Escenario base: 800.00 DCF', None),
    ('Escenario base: 600.00 DCF', 'escenario_importe_no_anclado'),
    ('Escenario pesimista (bear): 800.00 USD', 'escenario_importe_no_anclado'),
    ('Escenario pesimista (bear): 600.00 USD', None),
    ('Escenario optimista (bull): 950.00 EUR', 'escenario_divisa_no_anclada'),
    ('Escenario optimista (bull): 950.00 USD', None),
])
def test_known_scenario_is_checked_in_the_title_too(title, reason):
    facts = _facts()
    payload = _model_output(facts)
    payload['secciones'][0]['titulo'] = title
    assert svc._validate_sections(payload, facts)[1] == reason


@pytest.mark.parametrize(('text', 'reason'), [
    ('Base case: 800.00 USD versus the bear case at 600.00 USD.', None),
    ('Base case: 800.00 EUR versus the bear case at 600.00 USD.', 'escenario_divisa_no_anclada'),
    ('Base case: 800.00 versus the bear case at 600.00 USD.', None),
    ('Escenario base: comparado con el escenario pesimista de 600.00 USD.', None),
    ('El escenario pesimista (bear) se sitúa en 600.00 DCF.', None),
    ('El escenario pesimista (bear) se sitúa en 800.00 USD.', 'escenario_importe_no_anclado'),
    ('El escenario optimista (bull) se sitúa en 950.00 EUR.', 'escenario_divisa_no_anclada'),
])
def test_unambiguous_statements_do_not_confuse_legitimate_scenario_comparisons(text, reason):
    facts = _facts()
    assert svc._scenario_support([text], facts, facts) == reason


def test_scenario_requires_its_own_cited_fact_and_never_infers_a_missing_currency():
    facts = _facts()
    base = next(f for f in facts if f['texto'].startswith('Escenario base del modelo:'))
    same_number_elsewhere = dict(id='other', texto='Coste legal: 800.00 USD.', fuente='Otro documento')
    assert svc._scenario_support(
        ['Escenario base de 800.00 USD'], [same_number_elsewhere], [*facts, same_number_elsewhere],
    ) == 'escenario_no_citado'
    without_currency = dict(base, texto=base['texto'].replace('USD', '(divisa no declarada por la valoracion)'))
    assert svc._scenario_support(['Escenario base de 800.00'], [without_currency], [without_currency]) is None
    assert svc._scenario_support(
        ['Escenario base de 800.00 USD'], [without_currency], [without_currency],
    ) == 'escenario_divisa_no_anclada'
    assert svc._scenario_support(['Base case: $800.00'], [without_currency], [without_currency]) is None
