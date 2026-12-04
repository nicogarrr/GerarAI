"""Inferencia cerebro: el LLM estima los inputs pendientes de la fórmula.

Botón «Inferencia cerebro» de DATOS PENDIENTES (Nico, 4-dic-2026). Reglas
cubiertas aquí: solo extractos ingeridos con URL https, estimaciones guardadas
como ``method='infer'``/``status='estimado'`` con su base, nada inventado sin
fuente, cuota diaria por tenant y precedencia del input manual del usuario.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.llm import LLMResponse, Message, Usage
from app.models import DeclaredInputValue, Tenant
from app.models.entities import BudgetUsage, Company, Document, DocumentChunk, FinancialFact
from app.services import declared_input_inference_service as svc
from app.services.declared_input_service import DeclaredInput, DeclaredInputService

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)
URL = "https://investors.example.com/press/2026-q3"
ARPU_CHUNK = "Monthly ARPU was $9.50 in the quarter; subscriber base kept growing."
CHURN_CHUNK = "Churn improved to 1.8% monthly as retention reached record highs."


def good(**over):
    base = {
        "estimaciones": [
            {
                "key": "monthly_arpu",
                "value": 9.5,
                "base": "Dado que el extracto src:1 indica un ARPU mensual de 9,50 USD, inferimos 9,5.",
                "source_ids": ["src:1"],
            },
            {"key": "churn", "value": None, "base": "", "source_ids": []},
        ]
    }
    base.update(over)
    return base


class Provider:
    name = "stub"

    def __init__(self, *outs):
        self.outs, self.calls, self.in_tx = list(outs), 0, []
        self.db = None

    async def complete(self, request):
        self.calls += 1
        if self.db is not None:
            self.in_tx.append(self.db.in_transaction())
        out = self.outs.pop(0)
        return LLMResponse(
            Message("assistant", out if isinstance(out, str) else json.dumps(out)),
            Usage(10, 10, 20), "m", "p",
        )


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=True) as s:
        s.add_all([Tenant(id=1, external_id="i-1"), Tenant(id=2, external_id="i-2")])
        s.commit()
        s.info["tenant_id"] = 1
        s.add(Company(
            id=1, ticker="SYNTH", name="Synthetic Networks", exchange="NASDAQ", currency="USD",
            sector="Telecom", industry="Telecom Services", company_type="operating",
            valuation_model="unassigned", special_sources=[], special_risks=[],
            factor_tags=["subscriber"],
        ))
        s.add(Document(id=1, company_id=1, title="Q3 press release", source_type="press",
                       published_at=NOW - timedelta(days=30), source_url=URL))
        s.add(Document(id=2, company_id=1, title="Sin URL", source_type="note", source_url=None))
        s.add(DocumentChunk(document_id=1, chunk_index=0, text=ARPU_CHUNK))
        s.add(DocumentChunk(document_id=2, chunk_index=0, text=ARPU_CHUNK))
        s.commit()
        yield s
    engine.dispose()


def run(db, provider, **kw):
    provider.db = db
    company = db.get(Company, 1)
    return asyncio.run(svc.infer_declared_inputs(db, company, provider=provider, now=NOW, **kw))


def _rows(db) -> list[DeclaredInputValue]:
    return list(db.scalars(select(DeclaredInputValue)).all())


def test_infiere_lo_tiene_base_y_lo_marca_estimado_con_fuente(db):
    out = run(db, Provider(good()))
    assert out["requires_regeneration"] is True
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]
    item = out["inferred"][0]
    assert item["value"] == 9.5 and item["unit"] == "usd/subscriber/month"
    assert item["status"] == "estimado" and item["method"] == "infer"
    assert item["source_urls"] == [URL]
    assert "dado" in item["base"].lower()
    # Lo que no tiene extractos queda pendiente (nunca inventado), y los KPIs
    # del marco que no son input de la fórmula se declaran no inferibles.
    reasons = {p["input_key"]: p["reason"] for p in out["pending"]}
    assert reasons["subscribers"] == "sin_fuentes"
    assert reasons["churn"] == "no_inferible" and reasons["retention"] == "no_inferible"
    row = db.scalar(select(DeclaredInputValue).where(DeclaredInputValue.input_key == "monthly_arpu"))
    assert row is not None and row.method == "infer" and row.status == "estimado"
    assert row.source_url == URL and row.document_id == 1
    assert row.metadata_["base_inferencia"] == item["base"]
    assert db.scalar(select(func.count(BudgetUsage.id)).where(BudgetUsage.workflow == svc.WORKFLOW)) == 1


def test_sin_extractos_no_llama_al_modelo_y_todo_queda_pendiente(db):
    db.query(DocumentChunk).delete()
    db.commit()
    p = Provider(good())
    out = run(db, p)
    assert p.calls == 0
    assert out["inferred"] == [] and out["requires_regeneration"] is False
    reasons = {p_["input_key"]: p_["reason"] for p_ in out["pending"]}
    assert reasons["monthly_arpu"] == "sin_fuentes"
    assert _rows(db) == []


def test_documento_sin_url_https_no_entra_como_fuente(db):
    db.query(Document).filter(Document.id == 1).delete()
    db.commit()
    out = run(db, Provider(good()))
    assert out["inferred"] == []
    assert db.scalar(select(func.count(DeclaredInputValue.id))) == 0


def test_url_escrita_por_el_modelo_en_la_base_se_rechaza(db):
    fake = "https://evil.example/x"
    out = run(db, Provider(good(estimaciones=[{
        "key": "monthly_arpu", "value": 9.5,
        "base": f"Dado el extracto src:1 inferimos 9,5. Fuente: {fake}",
        "source_ids": ["src:1"],
    }])))
    assert out["inferred"] == []
    assert {"input_key": "monthly_arpu", "reason": "base_con_url_no_entregada"} in out["pending"]
    assert _rows(db) == []


@pytest.mark.parametrize("over,reason", [
    ({"key": "monthly_arpu", "value": 9.5, "base": "Dado src:1 inferimos 9,5 USD.", "source_ids": []}, "fuente_no_recibida"),
    ({"key": "monthly_arpu", "value": 9.5, "base": "Dado src:2 inferimos 9,5 USD.", "source_ids": ["src:2"]}, "fuente_no_recibida"),
    ({"key": "monthly_arpu", "value": 9.5, "base": "corta", "source_ids": ["src:1"]}, "base_ausente"),
    ({"key": "monthly_arpu", "value": "NaN", "base": "Dado src:1 inferimos un valor.", "source_ids": ["src:1"]}, "valor_fuera_de_rango"),
    ({"key": "monthly_arpu", "value": 500.0, "base": "Dado src:1 inferimos 500 USD.", "source_ids": ["src:1"]}, "valor_fuera_de_rango"),
    ({"key": "monthly_arpu", "value": True, "base": "Dado src:1 inferimos true.", "source_ids": ["src:1"]}, "valor_invalido"),
    ({"key": "otra_clave", "value": 1.0, "base": "Dado src:1 inferimos 1.", "source_ids": ["src:1"]}, None),
])
def test_salidas_invalidas_no_se_guardan(db, over, reason):
    out = run(db, Provider(good(estimaciones=[over])))
    assert _rows(db) == []
    if reason is not None:
        assert {"input_key": "monthly_arpu", "reason": reason} in out["pending"]
    # Una clave ajena jamás se guarda ni se reporta como inferida.
    assert all(i["input_key"] != "otra_clave" for i in out["inferred"])


def test_value_null_es_pendiente_honesto_aunque_traiga_ids(db):
    out = run(db, Provider(good(estimaciones=[{
        "key": "monthly_arpu", "value": None, "base": "", "source_ids": ["src:1"],
    }])))
    assert out["inferred"] == []
    assert {"input_key": "monthly_arpu", "reason": "sin_base"} in out["pending"]
    assert _rows(db) == []


def test_input_cubierto_por_hecho_no_se_pide_al_modelo(db):
    db.add(FinancialFact(
        tenant_id=1, company_id=1, metric="monthly_arpu", value=Decimal("9.5"),
        unit="USD/subscriber/month", period="2025:FY", fiscal_year=2025,
        fiscal_quarter=None, source_type="SEC",
    ))
    db.commit()
    keys_pedidos = []

    class Spy(Provider):
        async def complete(self, request):
            keys_pedidos.extend(i["key"] for i in json.loads(request.messages[1].content)["inputs"])
            return await super().complete(request)

    run(db, Spy(good()))
    assert "monthly_arpu" not in keys_pedidos


def test_input_manual_del_usuario_no_se_desplaza(db):
    DeclaredInputService().upsert(
        db, company=db.get(Company, 1), tenant_id=1,
        item=DeclaredInput(
            input_key="monthly_arpu", base=Decimal("12"), unit="USD/subscriber/month",
            method="manual", source_url=URL,
        ),
    )
    db.commit()
    out = run(db, Provider(good()))
    # El hueco ya está cubierto por el manual: ni se pide al modelo ni se toca.
    assert out["inferred"] == []
    row = db.scalar(select(DeclaredInputValue).where(DeclaredInputValue.input_key == "monthly_arpu"))
    assert row.method == "manual" and float(row.base) == 12.0


def test_segunda_llamada_mismo_contenido_es_idempotente(db):
    out1 = run(db, Provider(good()))
    out2 = run(db, Provider(good()))
    assert out1["inferred"][0]["changed"] is True
    assert len(_rows(db)) == 1


def test_json_invalido_levanta_error(db):
    with pytest.raises(svc.DeclaredInferenceError, match="json_invalido"):
        run(db, Provider("no es json"))


def test_cuota_diaria_por_tenant(db):
    for _ in range(svc.DAILY_CALL_QUOTA):
        db.add(BudgetUsage(tenant_id=1, usage_date=date.today(), model="m", workflow=svc.WORKFLOW,
                           cost_eur=Decimal("0"), token_count=1))
    db.commit()
    p = Provider(good())
    with pytest.raises(svc.DeclaredInferenceQuotaExceeded):
        run(db, p)
    assert p.calls == 0
    # Otro tenant no la tiene agotada.
    db.info["tenant_id"] = 2
    db.add(Document(id=10, company_id=1, title="Q3 T2", source_type="press",
                    published_at=NOW, source_url="https://investors.example.com/t2"))
    db.add(DocumentChunk(document_id=10, chunk_index=0, text=ARPU_CHUNK))
    db.commit()
    out = run(db, Provider(good(estimaciones=[{
        "key": "monthly_arpu", "value": 9.5,
        "base": "Dado que el extracto src:10 indica un ARPU mensual de 9,50 USD, inferimos 9,5.",
        "source_ids": ["src:10"],
    }])))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]


def test_llm_deshabilitado(db):
    class Disabled:
        name = "disabled"

    with pytest.raises(svc.DeclaredInferenceError, match="llm_deshabilitado"):
        run(db, Disabled())


def test_sin_transaccion_durante_la_llamada_llm(db):
    p = Provider(good())
    run(db, p)
    assert p.in_tx and not any(p.in_tx)


def test_no_hay_huecos_no_llama_al_modelo(db):
    for metric, value, unit in (
        ("subscribers", "1000", "subscribers"),
        ("monthly_arpu", "9.5", "USD/subscriber/month"),
        ("churn", "0.02", "decimal"),
        ("retention", "0.98", "decimal"),
    ):
        db.add(FinancialFact(
            tenant_id=1, company_id=1, metric=metric, value=Decimal(value), unit=unit,
            period="2025:FY", fiscal_year=2025, fiscal_quarter=None, source_type="SEC",
        ))
    db.commit()
    p = Provider(good())
    out = run(db, p)
    assert p.calls == 0
    assert out == {"ticker": "SYNTH", "inferred": [], "pending": [], "requires_regeneration": False}


def test_espacio_space_network_unidades_canonicas(db):
    """El caso de la captura: ASTS (space_network) pide sus 8 inputs de fórmula."""
    db.add(Company(
        id=2, ticker="ASTS", name="AST", exchange="NASDAQ", currency="USD",
        company_type="pre_revenue", valuation_model="pre_revenue",
        special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.add(Document(id=20, company_id=2, title="10-K", source_type="sec",
                    published_at=NOW, source_url="https://www.sec.gov/Archives/edgar/data/1/10k.htm"))
    db.add(DocumentChunk(document_id=20, chunk_index=0,
                         text="The constellation will have 90 satellites with 10 Gbps capacity per satellite."))
    db.commit()
    asked = {}

    class Spy(Provider):
        async def complete(self, request):
            asked.update({i["key"]: i for i in json.loads(request.messages[1].content)["inputs"]})
            return await super().complete(request)

    company = db.get(Company, 2)
    out = asyncio.run(svc.infer_declared_inputs(db, company, provider=Spy(good()), now=NOW))
    # Solo satellites y capacity_per_satellite tienen extractos relevantes.
    assert set(asked) == {"satellites", "capacity_per_satellite"}
    assert asked["satellites"]["unidad"] == "satellites"
    assert asked["capacity_per_satellite"]["unidad"] == "gb/satellite/year"
    assert {p["input_key"] for p in out["pending"]} >= {"addressable_subscribers", "monthly_arpu"}


def test_unidades_canonicas():
    assert svc.canonical_unit_for("penetration", "USD") == "decimal"
    assert svc.canonical_unit_for("addressable_subscribers", "USD") == "subscribers"
    assert svc.canonical_unit_for("monthly_arpu", "EUR") == "eur/subscriber/month"
    assert svc.canonical_unit_for("price_per_gb", "USD") == "usd/gb"
    assert svc.canonical_unit_for("satellites", "USD") == "satellites"
    assert svc.canonical_unit_for("capacity_per_satellite", "USD") == "gb/satellite/year"
    # Moneda desconocida: no se codifica, el input queda pendiente.
    assert svc.canonical_unit_for("monthly_arpu", None) is None
    # Tasas anuales puras: sin unidad codificable honesta hoy.
    assert svc.canonical_unit_for("fee_rate", "USD") is None
    assert svc.canonical_unit_for("backlog_conversion", "USD") is None


# --- Cobertura de huecos marcada por la pasada de mutantes (mutmut, 4-dic-2026).


def test_unidad_no_codificable_queda_pendiente_sin_llamar_al_modelo(db):
    # space_defense tiene backlog_conversion (dimensión 1/año): no hay unidad
    # canónica honrada, así que ese input queda pendiente antes que falsearla.
    db.add(Company(
        id=7, ticker="RKLB", name="Rocket Lab", exchange="NASDAQ", currency="USD",
        sector="Industrials", industry="Aerospace", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.commit()
    p = Provider(good())
    out = asyncio.run(svc.infer_declared_inputs(db, db.get(Company, 7), provider=p, now=NOW))
    reasons = {x["input_key"]: x["reason"] for x in out["pending"]}
    assert reasons["backlog_conversion"] == "unidad_no_codificable"
    assert reasons["launches"] == "sin_fuentes"
    assert out["requires_regeneration"] is False and p.calls == 0


def test_peticion_llm_es_la_del_pipeline_con_esquema_y_etiquetas(db):
    captured = {}

    class Spy(Provider):
        async def complete(self, request):
            captured["req"] = request
            return await super().complete(request)

    run(db, Spy(good()))
    req = captured["req"]
    assert req.task == "main_financial_analysis"
    assert req.temperature == 0.1
    assert req.max_tokens == 2000
    assert req.response_format.type == "json_schema"
    assert req.response_format.name == "declared_input_inference"
    assert str(req.messages[0].role) in ("system", "MessageRole.SYSTEM")
    assert "Nunca inventes" in req.messages[0].content
    payload = json.loads(req.messages[1].content)
    assert payload["empresa"] == "SYNTH" and payload["moneda"] == "USD"
    spec = payload["inputs"][0]
    assert spec["key"] == "monthly_arpu" and spec["unidad"] == "usd/subscriber/month"
    assert spec["etiqueta"] and isinstance(spec["etiqueta"], str)
    assert list(spec["rango"]) == [0.0, 100.0]
    assert spec["extractos"][0]["url"] == URL
    assert spec["extractos"][0]["id"] == "src:1"
    assert spec["extractos"][0]["title"] == "Q3 press release"


def test_input_sin_respuesta_del_modelo_queda_pendiente(db):
    db.add(DocumentChunk(document_id=1, chunk_index=1,
                         text="Los suscriptores direccionables crecieron un 12% interanual."))
    db.commit()
    out = run(db, Provider(good()))
    reasons = {x["input_key"]: x["reason"] for x in out["pending"]}
    assert reasons["subscribers"] == "sin_respuesta_del_modelo"
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]


def test_estimaciones_duplicadas_se_guardan_una_sola_vez(db):
    dup = good()
    dup["estimaciones"].append(dict(dup["estimaciones"][0]))
    out = run(db, Provider(dup))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]
    assert len(_rows(db)) == 1


def test_presupuesto_agotado_antes_de_llamar(db, monkeypatch):
    monkeypatch.setattr(svc.BudgetController, "can_spend", lambda self, d, amount: False)
    p = Provider(good())
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, p)
    assert exc.value.reason == "presupuesto_agotado"
    assert p.calls == 0


def test_presupuesto_agotado_en_reintento_se_traduce(db, monkeypatch):
    from app.services.budget import BudgetExceededError

    async def boom(*args, **kwargs):
        raise BudgetExceededError("LLM budget exhausted")

    monkeypatch.setattr(svc, "complete_guarded", boom)
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, Provider(good()))
    assert exc.value.reason == "presupuesto_agotado"


def test_cuota_recontada_bajo_candado_tras_la_llamada(db):
    for _ in range(svc.DAILY_CALL_QUOTA - 1):
        db.add(BudgetUsage(tenant_id=1, usage_date=date.today(), model="m", workflow=svc.WORKFLOW,
                           cost_eur=Decimal("0"), token_count=1))
    db.commit()

    class Concurrent(Provider):
        async def complete(self, request):
            # Otra llamada del mismo tenant aterriza mientras el LLM responde.
            self.db.add(BudgetUsage(tenant_id=1, usage_date=date.today(), model="m",
                                    workflow=svc.WORKFLOW, cost_eur=Decimal("0"), token_count=1))
            return await super().complete(request)

    with pytest.raises(svc.DeclaredInferenceQuotaExceeded) as exc:
        run(db, Concurrent(good()))
    assert exc.value.limit == svc.DAILY_CALL_QUOTA
    assert str(svc.DAILY_CALL_QUOTA) in str(exc.value)
    assert _rows(db) == []  # rollback: no se guarda nada fuera de cuota


def test_candado_advisory_postgresql_y_fecha_as_of(db, monkeypatch):
    import hashlib
    import types

    real_execute = db.execute
    advisory_calls = []

    def spy(statement, params=None, *args, **kwargs):
        if "pg_advisory_xact_lock" in str(statement):
            advisory_calls.append(params)
            return None
        return real_execute(statement, params, *args, **kwargs)

    real_bind = db.get_bind()

    class _Bind:  # proxy hashable: solo cambia el nombre del dialecto
        @property
        def dialect(self):
            return types.SimpleNamespace(name="postgresql")

        def __getattr__(self, name):
            return getattr(real_bind, name)

    proxy = _Bind()
    monkeypatch.setattr(db, "execute", spy)
    monkeypatch.setattr(db, "get_bind", lambda *a, **k: proxy)
    out = run(db, Provider(good()))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]
    expected = int.from_bytes(
        hashlib.sha256(f"declared-infer-quota:1:{NOW.date()}".encode()).digest()[:8], "big"
    ) >> 1
    assert advisory_calls == [{"k": expected}]
    row = db.scalar(select(DeclaredInputValue).where(DeclaredInputValue.input_key == "monthly_arpu"))
    assert row.as_of == (NOW - timedelta(days=30)).date()


@pytest.mark.parametrize("value,reason", [(0, "valor_fuera_de_rango"), (100.0, None)])
def test_rango_piso_exclusivo_techo_inclusivo(db, value, reason):
    est = {
        "key": "monthly_arpu", "value": value,
        "base": "Dado que el extracto src:1 indica un ARPU mensual de referencia, inferimos el valor.",
        "source_ids": ["src:1"],
    }
    out = run(db, Provider(good(estimaciones=[est])))
    if reason is None:
        assert [i["value"] for i in out["inferred"]] == [100.0]
    else:
        assert out["inferred"] == []
        assert {p["input_key"]: p["reason"] for p in out["pending"]}["monthly_arpu"] == reason
    assert len(_rows(db)) == (1 if reason is None else 0)


# --- Segunda ronda de huecos mutmut (4-dic-2026): razones exactas, helpers
# puros y contrato de salida.


def test_resultado_incluye_ticker(db):
    out = run(db, Provider(good()))
    assert out["ticker"] == "SYNTH"


def test_json_invalido_reason_exacto(db):
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, Provider("esto no es json"))
    assert exc.value.reason == "json_invalido"
    with pytest.raises(svc.DeclaredInferenceError) as exc2:
        run(db, Provider(good(estimaciones={"no": "lista"})))
    assert exc2.value.reason == "json_invalido"


def test_utc_normaliza_naive_y_convierte_aware():
    from datetime import timezone

    naive = datetime(2026, 1, 2, 3, 4, 5)
    assert svc._utc(naive) == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    madrid = timezone(timedelta(hours=1))
    aware = datetime(2026, 1, 2, 3, 4, 5, tzinfo=madrid)
    assert svc._utc(aware) == datetime(2026, 1, 2, 2, 4, 5, tzinfo=UTC)


def test_calls_today_cuenta_solo_su_workflow_tenant_y_fecha(db):
    hoy = date.today()
    ayer = hoy - timedelta(days=1)
    for _ in range(2):
        db.add(BudgetUsage(tenant_id=1, usage_date=hoy, model="m", workflow=svc.WORKFLOW,
                           cost_eur=Decimal("0"), token_count=1))
    db.add(BudgetUsage(tenant_id=1, usage_date=hoy, model="m", workflow="otro",
                       cost_eur=Decimal("0"), token_count=1))
    db.add(BudgetUsage(tenant_id=1, usage_date=ayer, model="m", workflow=svc.WORKFLOW,
                       cost_eur=Decimal("0"), token_count=1))
    db.commit()
    assert svc._calls_today(db, 1) == 2
    # El filtro de tenant se valida al revés: otro tenant no ve estas filas.
    assert svc._calls_today(db, 2) == 0
    assert svc._calls_today(db, 99) == 0


def test_canonical_unit_por_combinacion_de_dimensiones(monkeypatch):
    import types

    casos = [
        ({"currency": 1}, "usd"),
        ({"currency": 1, "year": -1}, "usd/year"),
        ({"currency": 1, "entity": -1, "month": -1}, "usd/subscriber/month"),
        ({"currency": 1, "data": -1}, "usd/gb"),
        ({"currency": 1, "launch": -1}, "usd/launch"),
        ({"currency": 1, "unit": -1}, "usd/unit"),
        ({"entity": 1}, "subscribers"),
        ({"satellite": 1}, "satellites"),
        ({"launch": 1, "year": -1}, "launches/year"),
        ({"unit": 1, "year": -1}, "units/year"),
        ({"data": 1, "satellite": -1, "year": -1}, "gb/satellite/year"),
        ({"year": -1}, None),            # tasas anuales puras: sin unidad honrada
        ({"currency": 1, "month": -1}, None),  # combinación no contemplada
    ]
    for powers, esperado in casos:
        monkeypatch.setattr(svc, "_dimension_for",
                            lambda key, p=powers: types.SimpleNamespace(powers=p))
        assert svc.canonical_unit_for("cualquier_key", "USD") == esperado
        if "currency" in powers and esperado is not None:
            assert svc.canonical_unit_for("cualquier_key", "xxx") is None
            assert svc.canonical_unit_for("cualquier_key", None) is None


def test_load_sources_limita_docs_y_ordena_por_fecha(db):
    for i in range(10, 16):
        db.add(Document(id=i, company_id=1, title=f"pr {i}", source_type="press",
                        published_at=NOW - timedelta(days=i - 10),
                        source_url=f"https://investors.example.com/pr-{i}"))
        db.add(DocumentChunk(document_id=i, chunk_index=0,
                             text="ARPU mensual medio del trimestre en revisión."))
    db.commit()
    sources = svc.load_sources(db, 1, "monthly_arpu")
    assert len(sources) == svc.MAX_DOCS_PER_KEY
    fechas = [s["published_at"] for s in sources]
    assert fechas == sorted(fechas, reverse=True)
    assert all(s["url"].startswith("https://") for s in sources)
    assert all(s["excerpts"] for s in sources)


def test_carrera_manual_durante_la_llamada_reporta_ya_cubierto(db):
    class Racing(Provider):
        async def complete(self, request):
            # El usuario guarda su valor manual mientras el LLM infiere.
            DeclaredInputService().upsert(
                self.db, company=self.db.get(Company, 1), tenant_id=1,
                item=DeclaredInput(
                    input_key="monthly_arpu", base=Decimal("12"), unit="USD/subscriber/month",
                    method="manual", source_url=URL,
                ),
            )
            return await super().complete(request)

    out = run(db, Racing(good()))
    assert out["inferred"] == []
    assert {p["input_key"]: p["reason"] for p in out["pending"]}["monthly_arpu"] == "ya_cubierto"
    row = db.scalar(select(DeclaredInputValue).where(DeclaredInputValue.input_key == "monthly_arpu"))
    assert row.method == "manual" and float(row.base) == 12.0


def test_salida_rechazada_reintenta_una_vez_y_registra(db):
    # Primera respuesta en inglés: el guardián la rechaza por idioma y el
    # servicio reintenta una vez (pasando por el control de presupuesto).
    en_ingles = good(estimaciones=[{
        "key": "monthly_arpu", "value": 9.5,
        "base": "Given that excerpt src:1 states that monthly ARPU was 9.50 US dollars "
                "in the third quarter, we infer a monthly ARPU of 9.5 dollars for the model.",
        "source_ids": ["src:1"],
    }])
    p = Provider(json.dumps(en_ingles), good())
    out = run(db, p)
    assert p.calls == 2
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]


def test_regex_fallback_usa_los_tokens_de_la_clave():
    regex = svc._relevant_regex("user_data")
    assert regex.search("crecimiento de user data interanual")
    assert not regex.search("nada que ver con la clave")
    # Tokens de menos de 4 letras no entran; si no queda ninguno, la clave literal.
    corto = svc._relevant_regex("gdp_x")
    assert corto.search("gdp_x")
    assert not corto.search("gdp x")


# --- Cuarta ronda: razones exactas de los caminos de error y metadatos.


def test_razones_exactas_de_errores_de_ejecucion(db):
    # Sin tenant en el contexto: reason exacto tenant_requerido.
    db.info.pop("tenant_id", None)
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, Provider(good()))
    assert exc.value.reason == "tenant_requerido"
    # Tenant no positivo: mismo motivo (el <= 0 importa).
    db.info["tenant_id"] = 0
    with pytest.raises(svc.DeclaredInferenceError) as exc0:
        run(db, Provider(good()))
    assert exc0.value.reason == "tenant_requerido"
    db.info["tenant_id"] = 1


def test_empresa_sin_formula_reason_exacto(db, monkeypatch):
    import types

    monkeypatch.setattr(svc, "resolve_company_framework",
                        lambda company: types.SimpleNamespace(key="inexistente"))
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, Provider(good()))
    assert exc.value.reason == "sin_formula"


def test_llm_deshabilitado_reason_exacto(db):
    class Disabled:
        name = "disabled"

    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, Disabled())
    assert exc.value.reason == "llm_deshabilitado"


def test_metadatos_del_input_inferido_documentan_la_inferencia(db):
    run(db, Provider(good()))
    row = db.scalar(select(DeclaredInputValue).where(DeclaredInputValue.input_key == "monthly_arpu"))
    meta = row.metadata_
    assert meta["origen"] == "inferencia_cerebro"
    assert meta["urls"] == [URL]
    assert meta["excerpt_ids"] == ["src:1"]
    assert "dado" in meta["base_inferencia"].lower()


# --- Reservas del auditor (PR #6826): décima llamada de cuota y
# requires_regeneration sin inferidos.


def test_decima_llamada_del_dia_completa_con_exito(db):
    # 9 llamadas ya registradas: la 10ª (que agota la cuota) debe pasar. Con
    # `>=` en el recuento bajo candado esta llamada se rechazaría por error.
    for _ in range(svc.DAILY_CALL_QUOTA - 1):
        db.add(BudgetUsage(tenant_id=1, usage_date=date.today(), model="m", workflow=svc.WORKFLOW,
                           cost_eur=Decimal("0"), token_count=1))
    db.commit()
    out = run(db, Provider(good()))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]
    assert db.scalar(select(func.count(BudgetUsage.id)).where(BudgetUsage.workflow == svc.WORKFLOW)) == svc.DAILY_CALL_QUOTA


def test_requires_regeneration_false_cuando_nada_se_infiere(db):
    # El modelo responde pero no aporta nada válido: no hay nada que regenerar.
    out = run(db, Provider(good(estimaciones=[{"key": "churn", "value": None, "base": "", "source_ids": []}])))
    assert out["inferred"] == []
    assert out["requires_regeneration"] is False
    assert _rows(db) == []


# --- Quinta ronda: razones exactas de validación y guardas de reintento.


@pytest.mark.parametrize("item,reason,esperado", [
    # Item inválido sin clave: no se reporta ni rompe el lote.
    ("no-es-un-dict", None, ["monthly_arpu"]),
    ({"key": "clave_desconocida", "value": 1, "base": "Dado que el extracto lo indica claramente.", "source_ids": ["src:1"]}, None, ["monthly_arpu"]),
    # Primer item de una clave inválido: queda pendiente y NO tapa al duplicado
    # válido posterior (primera ocurrencia manda, es la política del servicio).
    ({"key": "monthly_arpu", "value": "abc", "base": "Dado que el extracto lo indica claramente.", "source_ids": ["src:1"]}, "valor_invalido", []),
])
def test_items_invalidos_reasons_y_lote_intacto(db, item, reason, esperado):
    valida = good()["estimaciones"][0]
    out = run(db, Provider(good(estimaciones=[item, valida])))
    assert [i["input_key"] for i in out["inferred"]] == esperado
    if reason is not None:
        assert {p["input_key"]: p["reason"] for p in out["pending"]}["monthly_arpu"] == reason


def test_base_de_exactamente_min_chars_es_valida(db):
    base20 = "Dado que src:1 lo da"  # exactamente MIN_BASE_CHARS caracteres
    assert len(base20) == 20
    est = {"key": "monthly_arpu", "value": 9.5, "base": base20, "source_ids": ["src:1"]}
    out = run(db, Provider(good(estimaciones=[est])))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]


def test_url_permitida_en_base_con_puntuacion_final_no_se_rechaza(db):
    est = {"key": "monthly_arpu", "value": 9.5,
           "base": f"Dado que el extracto indica el ARPU, ver {URL}.",
           "source_ids": ["src:1"]}
    out = run(db, Provider(good(estimaciones=[est])))
    assert [i["input_key"] for i in out["inferred"]] == ["monthly_arpu"]


def test_canonical_unit_sin_dimension_devuelve_count(monkeypatch):
    monkeypatch.setattr(svc, "_dimension_for", lambda key: None)
    assert svc.canonical_unit_for("clave_rara", "usd") == "count"


def test_reintento_sin_presupuesto_se_cancela(db, monkeypatch):
    llamadas = {"n": 0}

    def can_spend_twice(self, d, amount):
        llamadas["n"] += 1
        return llamadas["n"] == 1  # la primera pasa; antes del reintento, no

    monkeypatch.setattr(svc.BudgetController, "can_spend", can_spend_twice)
    en_ingles = good(estimaciones=[{
        "key": "monthly_arpu", "value": 9.5,
        "base": "Given that excerpt src:1 states that monthly ARPU was 9.50 US dollars "
                "in the third quarter, we infer a monthly ARPU of 9.5 dollars for the model.",
        "source_ids": ["src:1"],
    }])
    p = Provider(json.dumps(en_ingles), good())
    with pytest.raises(svc.DeclaredInferenceError) as exc:
        run(db, p)
    assert exc.value.reason == "presupuesto_agotado"
    assert p.calls == 1  # sin segundo intento: el reintento se cancela


def test_carrera_manual_solo_tapa_su_propio_input(db):
    db.add(DocumentChunk(document_id=1, chunk_index=1,
                         text="Los suscriptores direccionables crecieron un 12% interanual."))
    db.commit()

    class Racing(Provider):
        async def complete(self, request):
            DeclaredInputService().upsert(
                self.db, company=self.db.get(Company, 1), tenant_id=1,
                item=DeclaredInput(
                    input_key="monthly_arpu", base=Decimal("12"), unit="USD/subscriber/month",
                    method="manual", source_url=URL,
                ),
            )
            return await super().complete(request)

    ambas = good(estimaciones=[
        good()["estimaciones"][0],
        {"key": "subscribers", "value": 5000000,
         "base": "Dado que el extracto src:1 indica crecimiento de suscriptores, inferimos la base.",
         "source_ids": ["src:1"]},
    ])
    out = run(db, Racing(ambas))
    # monthly_arpu queda cubierto por el manual, pero subscribers SÍ se guarda.
    assert {p["input_key"]: p["reason"] for p in out["pending"]}["monthly_arpu"] == "ya_cubierto"
    assert [i["input_key"] for i in out["inferred"]] == ["subscribers"]
