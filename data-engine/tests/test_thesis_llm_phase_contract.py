"""Contrato A-G en la fase LLM (PR5): pack medido QRVO + proveedor falso.

La fase LLM (narrativa extensa) queda bajo el mismo listón que el memo
determinista: toda cifra de la prosa sale del paquete de hechos, cualquier
fallo rechaza la narrativa completa (fail-closed) y una tesis ya publicada
nunca se regenera (el atajo por fingerprint ni siquiera llama al modelo).

El pack de QRVO replica la FORMA del de la medición en seco documentada
en el PR (9.229 tokens de prompt, 124 hechos): pack sintético; la
valoración, la hipótesis y los titulares están tomados de la tesis
publicada id 269 (QRVO), y los fundamentales, filings, RAG y ownership son
representativos (peor caso realista de 10 métricas × 10 ejercicios SEC).
"""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services import thesis_deep_narrative as svc
from app.services.memo_text_es import percent_es


def _qrvo_inputs():
    """Pack sintético: valoración, hipótesis y titulares tomados de la tesis publicada id 269 (QRVO)."""
    company = SimpleNamespace(ticker="QRVO", name="Qorvo Inc", currency="USD")
    valuation = {
        "status": "ok",
        "current_price": 114.17,
        "base_value": 80.8287,
        "bear_value": 34.7255,
        "bull_value": 178.2822,
        "expected_value": 88.8258,
        "margin_of_safety": -0.221987,
        "missing_inputs": ["daily_active_people"],
        "reverse_dcf": {"required_revenue_growth": 0.068},
    }
    long_term_model = {
        "framework": {
            "key": "semiconductor_rf",
            "label": "RF semiconductor supplier",
            "primary_question": "Can RF content per device compound revenue?",
        },
        "missing_mandatory_drivers": [],
        "trace": {"market_as_of": "2026-12-01"},
        "driver_model": [
            {"key": "rf_content", "source_fact_ids": [1, 2]},
            {"key": "android_share", "source_fact_ids": [3]},
            {"key": "margin_defense", "source_fact_ids": [4, 5]},
            {"key": "diversification", "source_fact_ids": [6]},
        ],
    }
    hypothesis = (
        "A 114.17, Qorvo Inc cotiza con un margen de seguridad del -22% "
        "respecto al escenario base (80.83). Hipótesis: el precio descuenta "
        "más de lo que los fundamentales modelados soportan. El reverse DCF "
        "exige un crecimiento de ingresos del 6.8% anual."
    )
    news = [
        {
            "id": 1,
            "source_headline": "Skyworks vs Qualcomm: Why One Chip Maker Is Rewarding Shareholders While the Other Suspends Dividends",
            "date": "2026-10-06T00:00:00+00:00",
            "source": "Yahoo Finance",
            "date_source": "source",
            "url": "https://finance.yahoo.com/news/skyworks-vs-qualcomm-123456789.html",
        },
        {
            "id": 2,
            "source_headline": "Cramer Says $82 Semiconductor Stock Is A Buy After It Completes Merger With Rival",
            "date": "2026-10-06T00:00:00+00:00",
            "source": "Yahoo Finance",
            "date_source": "source",
            "url": "https://finance.yahoo.com/news/cramer-says-82-semiconductor-987654321.html",
        },
    ]
    metrics = {
        "revenue": ("USD", 3800000000),
        "free_cash_flow": ("USD", 450000000),
        "fcf_margin": ("ratio", 0.118),
        "revenue_growth": ("ratio", 0.032),
        "operating_cash_flow": ("USD", 700000000),
        "capital_expenditure": ("USD", 150000000),
        "net_debt": ("USD", 1900000000),
        "shares_diluted": ("count", 96000000),
        "cash_and_equivalents": ("USD", 1000000000),
        "total_debt": ("USD", 2900000000),
    }
    financial_facts = []
    fid = 0
    for year in range(2016, 2026):
        for metric, (unit, base) in metrics.items():
            fid += 1
            financial_facts.append(
                SimpleNamespace(
                    id=fid,
                    metric=metric,
                    unit=unit,
                    value=Decimal(str(base)) * Decimal(str(1 + (year - 2016) * 0.01)),
                    period=f"FY{year}",
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    is_reported=True,
                    source_type="SEC",
                    source_id=1000 + fid,
                )
            )
    filings = [
        {
            "title": f"Qorvo Inc 10-K Annual Report FY{year}",
            "url": f"https://www.sec.gov/Archives/edgar/data/1604778/0001604778{year}00001-index.htm",
        }
        for year in (2025, 2024, 2023)
    ]
    rag = [
        {
            "title": f"Qorvo earnings call transcript Q{q} FY2025",
            "url": f"https://www.fool.com/earnings/call-transcripts/2026/q{q}-qorvo-transcript/",
            "locator": f"documento #{3000 + q}",
        }
        for q in range(1, 6)
    ]
    ownership = [
        (
            "Insiders: ventas netas de 12.345 acciones en los últimos 90 días.",
            "Registro interno de ownership (sección de titularidad del memo).",
        ),
        (
            "Top institucional: Vanguard Group con 11,2 % de las acciones.",
            "Registro interno de ownership (sección de titularidad del memo).",
        ),
    ]
    return company, valuation, long_term_model, hypothesis, news, financial_facts, filings, rag, ownership


def _qrvo_call(context, provider):
    """Llama a la fase LLM con TODOS los inputs del pack medido (como el caller real)."""
    company, valuation, ltm, hypothesis, news, financial_facts, filings, rag, ownership = _qrvo_inputs()
    facts = svc.fact_pack(
        company,
        valuation,
        ltm,
        hypothesis,
        news,
        filing_items=filings,
        rag_context=rag,
        financial_facts=financial_facts,
        fact_locators={},
        ownership_facts=ownership,
    )
    result = svc.maybe_deep_narrative(
        context,
        company,
        valuation,
        ltm,
        hypothesis,
        news,
        provider=provider,
        filing_items=filings,
        rag_context=rag,
        financial_facts=financial_facts,
        ownership_facts=ownership,
    )
    return facts, result


class _Provider:
    """Proveedor falso determinista: respuesta fija, sin red ni cuota."""

    name = "opencode-go"

    def __init__(self, payload, *, error=None, raw_text=None):
        self.payload = payload
        self.error = error
        self.raw_text = raw_text
        self.calls = 0
        self.model_router = SimpleNamespace(resolve=lambda request: "deepseek-v4.1-flash")

    async def complete(self, request):
        self.calls += 1
        if self.error:
            raise self.error
        return SimpleNamespace(
            text=self.raw_text if self.raw_text is not None else json.dumps(self.payload, ensure_ascii=False),
            model="deepseek-v4.1-flash",
            provider="opencode-go",
            degraded=False,
            fallback_trail=(),
            usage=SimpleNamespace(input_tokens=9229, output_tokens=4000, total_tokens=13229),
        )


def _qrvo_pack_only():
    """El pack medido sin llamar a la fase LLM (para tests del validador)."""
    company, valuation, ltm, hypothesis, news, financial_facts, filings, rag, ownership = _qrvo_inputs()
    return svc.fact_pack(
        company,
        valuation,
        ltm,
        hypothesis,
        news,
        filing_items=filings,
        rag_context=rag,
        financial_facts=financial_facts,
        fact_locators={},
        ownership_facts=ownership,
    )


@pytest.fixture
def context(monkeypatch):
    monkeypatch.delenv("THESIS_DEEP_NARRATIVE_LLM_ENABLED", raising=False)

    class Budget:
        def can_spend(self, db, amount):
            return True

        def record(self, db, model, workflow, cost, tokens, *, commit):
            pass

        def estimate_cost_eur(self, model, input_tokens, output_tokens):
            return 0

    monkeypatch.setattr(svc, "BudgetController", Budget)
    return SimpleNamespace(flush=lambda: None)


def _qrvo_payload(facts, extra_clause=""):
    ids = [fact["id"] for fact in facts]
    hypothesis_id = next(f["id"] for f in facts if "Hipótesis de trabajo registrada" in f["texto"])
    news_id = next(f["id"] for f in facts if "Yahoo Finance publicó" in f["texto"])
    growth = percent_es(0.068)
    return {
        "secciones": [
            {
                "id": "que_sabemos",
                "titulo": "Lo que sabemos",
                "parrafos": [
                    "El escenario base del modelo interno es 80.83 por accion, con un rango que va del escenario "
                    "pesimista de 34.73 al optimista de 178.28 y un valor esperado de 88.83. Las cifras son "
                    "provisionales y no se comparan con un precio sin una unidad común verificable."
                    + extra_clause
                ],
                "fact_ids": ids[:7],
            },
            {
                "id": "como_se_construye",
                "titulo": "Como se construye la valoracion",
                "parrafos": [
                    f"Con los supuestos de este DCF inverso, el precio registrado exigiria un crecimiento de ingresos "
                    f"del {growth} anual; esa exigencia se interpreta dentro del marco RF semiconductor supplier, que "
                    "ordena los drivers de contenido de radiofrecuencia por dispositivo."
                ],
                "fact_ids": [ids[7], hypothesis_id],
            },
            {
                "id": "fuentes_y_anclaje",
                "titulo": "Fuentes y anclaje",
                "parrafos": [
                    "Las cifras de valoracion salen del motor interno de la seccion 13 del memo y el titular citado "
                    "lo publico Yahoo Finance el 6 de octubre de 2026; un titular acredita su publicacion, no que sea "
                    "cierto, y la disponibilidad de un filing no implica la verificacion de su contenido."
                ],
                "fact_ids": [ids[2], news_id],
            },
            {
                "id": "lo_que_no_sabemos",
                "titulo": "Lo que aun no sabemos",
                "parrafos": [
                    "Los inputs de valoracion ausentes (daily_active_people) se declaran tal cual, sin completarlos "
                    "con cifras inventadas, y ningun chunk de documento entra en la explicacion: solo su titulo y su "
                    "localizador verificable."
                ],
                "fact_ids": [ids[6]],
            },
        ]
    }


def test_llm_phase_pack_medido_qrvo_prosa_anclada_se_acepta(context):
    probe = _Provider({"secciones": []})
    facts, _ = _qrvo_call(context, probe)
    assert len(facts) >= 120  # pack amplio aun si la guardia de divisa retira hechos
    provider = _Provider(_qrvo_payload(facts))
    _, result = _qrvo_call(context, provider)
    assert result is not None
    assert result["model"] == "deepseek-v4.1-flash"
    assert result["provider"] == "opencode-go"
    titulos = [s["titulo"] for s in result["sections"]]
    assert titulos[-1] == "Salvedad"  # G: salvedad fija siempre al final
    assert any(
        "Fuentes citadas:" in parrafo for seccion in result["sections"] for parrafo in seccion["parrafos"]
    )


def test_llm_phase_pack_medido_qrvo_cifra_fuera_del_pack_se_rechaza(context):
    probe = _Provider({"secciones": []})
    facts, _ = _qrvo_call(context, probe)
    # Una sola cifra que no esta en el pack (43 %) invalida la narrativa entera.
    provider = _Provider(_qrvo_payload(facts, extra_clause=" El mercado descuenta un 43 % de caida."))
    _, result = _qrvo_call(context, provider)
    assert result is None  # fail-closed: la narrativa determinista queda intacta
    assert provider.calls == 2  # un reintento con nota y fuera; nunca se publica


def _valid_payload(facts):
    return _qrvo_payload(facts)


def _validate(payload, facts):
    return svc._validate_sections(payload, facts)[1]


def test_validador_longitud_total_fuera_de_rango_se_rechaza():
    facts = _qrvo_pack_only()
    payload = _valid_payload(facts)
    # Por debajo de 800 chars en total: recorta cada parrafo al minimo.
    for seccion in payload["secciones"]:
        seccion["parrafos"] = ["Sin datos suficientes para explicar mas."]
    assert _validate(payload, facts) == "longitud_total"
    # Por encima de 20000: parrafos largos sin cifras (nada que anclar).
    payload = _valid_payload(facts)
    for seccion in payload["secciones"]:
        seccion["parrafos"] = [("Explicacion extensa sin cifras adicionales. " * 44)[:1900]] * 6
    assert _validate(payload, facts) == "longitud_total"


def test_validador_exige_al_menos_tres_hechos_citados_distintos():
    facts = _qrvo_pack_only()
    payload = _valid_payload(facts)
    ids = [fact["id"] for fact in facts]
    for seccion in payload["secciones"]:
        seccion["fact_ids"] = ids[:2]  # solo 2 hechos distintos en total
        seccion["parrafos"] = ["La explicación mantiene las limitaciones del modelo interno y no supone datos que no estén publicados. " * 3]
    assert _validate(payload, facts) == "anclaje_insuficiente"


def test_validador_id_de_seccion_invalido_o_duplicado_se_rechaza():
    facts = _qrvo_pack_only()
    payload = _valid_payload(facts)
    payload["secciones"][1]["id"] = "seccion_inventada"
    assert _validate(payload, facts) == "seccion_invalida"
    payload = _valid_payload(facts)
    payload["secciones"][1]["id"] = "que_sabemos"  # duplicado
    assert _validate(payload, facts) == "seccion_invalida"


def test_validador_lenguaje_veredicto_se_rechaza():
    facts = _qrvo_pack_only()
    payload = _valid_payload(facts)
    payload["secciones"][0]["parrafos"][0] += " No es recomendacion de compra."
    assert _validate(payload, facts) == "lenguaje_veredicto"


def test_validador_url_en_parrafo_se_rechaza():
    facts = _qrvo_pack_only()
    payload = _valid_payload(facts)
    payload["secciones"][0]["parrafos"][0] += " Ver sec.gov para mas detalle."
    assert _validate(payload, facts) == "url_detectada"


def test_llm_phase_excepcion_del_proveedor_falla_cerrado(context):
    provider = _Provider(None, error=RuntimeError("429 quota agotada"))
    facts, result = _qrvo_call(context, provider)
    assert result is None  # el fallo del proveedor nunca degrada la tesis
    assert provider.calls == 1  # excepcion: ni reintento


def test_llm_phase_json_roto_falla_cerrado(context):
    provider = _Provider(None, raw_text="{esto no es json")
    facts, result = _qrvo_call(context, provider)
    assert result is None  # JSON invalido: un reintento y fuera
    assert provider.calls == 2
