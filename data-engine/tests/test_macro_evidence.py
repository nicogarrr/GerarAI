"""Pack de evidencia macro: tesis y régimen lo leen; ningún número del modelo cambia."""

import asyncio

import pytest

from app.services import macro_evidence
from app.services.macro_evidence import (
    DISCLAIMER,
    NO_DATA_NOTE_ES,
    NO_LIVE_NOTE_ES,
    build_macro_evidence_pack,
    macro_context_block,
    macro_markdown,
)
from app.services.macro_source_registry import MacroSourceSpec

ECB = MacroSourceSpec(id="ecb", nombre="BCE", fetcher="fake:ecb", keywords=(r"bce",))
EUROSTAT = MacroSourceSpec(id="eurostat", nombre="Eurostat", fetcher="fake:euro", keywords=(r"euro",))

ECB_OK = {
    "status": "ok",
    "indicators": [
        {
            "id": "tipo_bce_mro",
            "nombre": "Tipo de las operaciones principales de financiación",
            "unidad": "%",
            "fuente": "BCE",
            "fuente_url": "https://data.ecb.europa.eu/data/datasets/FM",
            "valor": 2.15,
            "periodo": "2026-12-05",
            "estado": "ok",
            "aviso": None,
        }
    ],
}
EUROSTAT_PARTIAL = {
    "status": "partial",
    "indicators": [
        {
            "id": "paro_area_euro",
            "nombre": "Tasa de paro, área euro",
            "unidad": "% de la población activa",
            "fuente": "Eurostat",
            "fuente_url": "https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table",
            "valor": 6.4,
            "periodo": "2026-08",
            "periodo_texto": "agosto de 2026",
            "estado": "desfasado",
            "aviso": "Dato desfasado: el último periodo publicado es agosto de 2026.",
        }
    ],
}


@pytest.fixture
def fake_fetchers(monkeypatch):
    payloads = {"ecb": ECB_OK, "eurostat": EUROSTAT_PARTIAL}

    def resolve(spec):
        async def fetch():
            payload = payloads[spec.id]
            if isinstance(payload, Exception):
                raise payload
            return payload

        return fetch

    monkeypatch.setattr(macro_evidence, "resolve_fetcher", resolve)
    return payloads


def test_pack_aggregates_per_source_status(fake_fetchers):
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    assert pack["status"] == "partial"
    by_id = {block["source_id"]: block for block in pack["sources"]}
    assert by_id["ecb"]["status"] == "ok"
    assert by_id["eurostat"]["status"] == "partial"
    assert pack["disclaimer"] == DISCLAIMER


def test_pack_source_down_is_declared(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    by_id = {block["source_id"]: block for block in pack["sources"]}
    assert by_id["ecb"]["status"] == "unavailable"
    assert "no responde" in by_id["ecb"]["aviso"]
    assert pack["status"] == "partial"


def test_pack_all_down_is_unavailable(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    fake_fetchers["eurostat"] = RuntimeError("boom")
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    assert pack["status"] == "unavailable"


def test_pack_test_env_guard_declares_no_live(monkeypatch):
    from app.services import brain_live_tools

    monkeypatch.setattr(brain_live_tools, "_live_calls_allowed", lambda: False)
    pack = asyncio.run(build_macro_evidence_pack())
    assert pack["status"] == "unavailable"
    assert pack["aviso"] == NO_LIVE_NOTE_ES


def test_macro_context_block_shape_and_stale_warning(fake_fetchers):
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    block = macro_context_block(pack)
    assert block["status"] == "partial"
    assert block["disclaimer"] == DISCLAIMER
    assert "no es una entrada del modelo" in block["note"]
    by_id = {i["id"]: i for i in block["indicators"]}
    assert by_id["tipo_bce_mro"]["valor"] == 2.15
    assert by_id["tipo_bce_mro"]["fuente_url"].startswith("https://data.ecb.europa.eu/")
    assert by_id["paro_area_euro"]["periodo"] == "agosto de 2026"
    assert "Dato desfasado" in by_id["paro_area_euro"]["aviso"]


def test_macro_context_block_unavailable_declares_reason(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    fake_fetchers["eurostat"] = RuntimeError("boom")
    block = macro_context_block(asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT))))
    assert block["status"] == "unavailable"
    assert block["aviso"] == NO_DATA_NOTE_ES


def test_macro_markdown_cites_source_period_and_disclaimer(fake_fetchers):
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    markdown = macro_markdown(pack)
    assert markdown.startswith("## Contexto macro oficial")
    assert "2.15" in markdown and "2026-12-05" in markdown and "BCE" in markdown
    assert "6.4" in markdown and "agosto de 2026" in markdown and "Eurostat" in markdown
    assert "Dato desfasado" in markdown
    assert DISCLAIMER in markdown


def test_macro_markdown_unavailable_declares_it(fake_fetchers):
    fake_fetchers["ecb"] = RuntimeError("boom")
    fake_fetchers["eurostat"] = RuntimeError("boom")
    markdown = macro_markdown(asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT))))
    assert NO_DATA_NOTE_ES in markdown
    assert DISCLAIMER in markdown


def test_regime_route_attaches_macro_context_without_touching_snapshot(monkeypatch, fake_fetchers):
    # El snapshot persistido no cambia: el bloque se compone en la lectura.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes import market_context
    from app.models.entities import Base

    monkeypatch.setattr(
        market_context, "build_macro_evidence_pack", lambda: build_macro_evidence_pack((ECB, EUROSTAT))
    )
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        payload = market_context.regime(db)
    assert payload["status"] == "sin datos"  # sin snapshots persistidos, igual que antes
    macro = payload["macro_context"]
    assert macro["status"] == "partial"
    assert any(i["id"] == "tipo_bce_mro" for i in macro["indicators"])


def test_regime_route_macro_failure_is_declared_not_raised(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes import market_context
    from app.models.entities import Base

    async def boom():
        raise RuntimeError("todo caído")

    monkeypatch.setattr(market_context, "build_macro_evidence_pack", boom)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        payload = market_context.regime(db)
    assert payload["macro_context"]["status"] == "unavailable"
    assert payload["macro_context"]["aviso"] == NO_DATA_NOTE_ES


def test_indicator_line_estado_sin_datos_nunca_muestra_cifra():
    # Mutante: ensenar la cifra aunque el estado no la respalde. Un valor
    # presente con estado sin_datos/no_disponible NO se pinta: se declara.
    from app.services.macro_source_registry import indicator_line

    indicador = {
        "id": "x",
        "nombre": "Indicador X",
        "unidad": "%",
        "fuente": "Eurostat",
        "valor": 6.4,
        "periodo": "2026-08",
        "estado": "sin_datos",
        "aviso": "Sin lectura publicada para el periodo.",
    }
    line = indicator_line(indicador, english=False)
    assert "6.4" not in line
    assert "sin cifra" in line
    assert "Sin lectura publicada" in line

    desfasado = {**indicador, "estado": "desfasado", "aviso": "Dato desfasado."}
    line = indicator_line(desfasado, english=False)
    assert "6.4" in line
    assert "Dato desfasado." in line


def test_macro_context_block_preserva_estado_y_aviso_por_indicador(fake_fetchers):
    # Mutante: perder el estado de cada indicador en el bloque del régimen.
    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    block = macro_context_block(pack)
    por_id = {i["id"]: i for i in block["indicators"]}
    assert por_id["tipo_bce_mro"]["estado"] == "ok"
    assert por_id["paro_area_euro"]["estado"] == "desfasado"
    assert por_id["paro_area_euro"]["aviso"] == (
        "Dato desfasado: el último periodo publicado es agosto de 2026."
    )


def test_regime_route_no_altera_ni_un_valor_del_snapshot(monkeypatch, fake_fetchers):
    # Mutante: tocar el snapshot al componer la respuesta. Con un snapshot
    # persistido, la respuesta menos macro_context tiene que ser identica a
    # latest_snapshot a pelo, incluido el checksum.
    from datetime import UTC, date, datetime

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes import market_context
    from app.models.entities import Base
    from app.services.market_snapshot_service import build_snapshot, latest_snapshot

    monkeypatch.setattr(
        market_context, "build_macro_evidence_pack", lambda: build_macro_evidence_pack((ECB, EUROSTAT))
    )
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = 1
        build_snapshot(db, date(2026, 9, 25), datetime(2026, 9, 25, tzinfo=UTC))
        direct = latest_snapshot(db)
        payload = market_context.regime(db)
    assert "macro_context" in payload
    resto = {k: v for k, v in payload.items() if k != "macro_context"}
    assert resto == direct
    assert payload.get("checksum") == direct.get("checksum")


def test_negative_cache_evita_esperar_con_fuentes_caidas(monkeypatch):
    # Con todas las fuentes caídas, una segunda construcción del pack en vivo
    # se sirve de la caché negativa sin volver a llamar a las fuentes.
    from app.services import brain_live_tools

    calls = {"n": 0}

    async def failing():
        calls["n"] += 1
        raise RuntimeError("caída")

    monkeypatch.setattr(brain_live_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(macro_evidence, "resolve_fetcher", lambda spec: failing)
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)

    first = asyncio.run(build_macro_evidence_pack())
    assert first["status"] == "unavailable"
    assert calls["n"] == 2  # ECB + Eurostat, una vez cada una

    second = asyncio.run(build_macro_evidence_pack())
    assert second == first
    assert calls["n"] == 2  # caché negativa: no se reintenta dentro del TTL

    # Fetchers distintos (otro despliegue/dobles nuevos) no leen esa caché.
    async def failing2():
        calls["n"] += 1
        raise RuntimeError("caída")

    monkeypatch.setattr(macro_evidence, "resolve_fetcher", lambda spec: failing2)
    third = asyncio.run(build_macro_evidence_pack())
    assert third["status"] == "unavailable"
    assert calls["n"] == 4
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)


def test_negative_cache_no_guarda_pack_sano(monkeypatch):
    from app.services import brain_live_tools

    calls = {"n": 0}

    async def ok_ecb():
        calls["n"] += 1
        return ECB_OK

    async def ok_euro():
        return EUROSTAT_PARTIAL

    fetchers = {"ecb": ok_ecb, "eurostat": ok_euro}
    monkeypatch.setattr(brain_live_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(macro_evidence, "resolve_fetcher", lambda spec: fetchers[spec.id])
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)

    pack = asyncio.run(build_macro_evidence_pack())
    assert pack["status"] == "partial"
    assert macro_evidence._negative_cache is None
    again = asyncio.run(build_macro_evidence_pack())
    assert again["status"] == "partial"
    assert calls["n"] == 2  # sin caché en packs sanos: cada lectura refresca


def test_macro_section_markdown_safe_nunca_propaga(monkeypatch):
    async def boom():
        raise RuntimeError("pack roto")

    monkeypatch.setattr(macro_evidence, "build_macro_evidence_pack", boom)
    seccion = macro_evidence.macro_section_markdown_safe()
    assert "## Contexto macro oficial" in seccion
    assert NO_DATA_NOTE_ES in seccion


def test_macro_section_markdown_safe_compone_con_pack(monkeypatch):
    async def fake_pack():
        return {
            "status": "ok",
            "sources": [
                {"source_id": "ecb", "fuente": "BCE", "status": "ok", "indicators": ECB_OK["indicators"]}
            ],
            "disclaimer": DISCLAIMER,
        }

    monkeypatch.setattr(macro_evidence, "build_macro_evidence_pack", fake_pack)
    seccion = macro_evidence.macro_section_markdown_safe()
    assert "## Contexto macro oficial" in seccion
    assert "2.15" in seccion
    assert "BCE" in seccion


def _thesis_service_con_dobles(monkeypatch):
    from types import SimpleNamespace

    from app.services import thesis_service as module
    from app.services.red_team_service import RedTeamService
    from app.services.thesis_evidence_service import ThesisEvidenceService
    from app.services.thesis_graph_service import ThesisGraphService

    service = module.ThesisService()
    monkeypatch.setattr(ThesisEvidenceService, "collect_stored", lambda *a: {})
    monkeypatch.setattr(module, "_prepare_thesis_experts", lambda *a, **k: None)
    monkeypatch.setattr(module.LongTermModelService, "build", lambda *a, **k: {})
    monkeypatch.setattr(
        service.valuation_service,
        "value_company",
        lambda *a: {
            "status": "ok",
            "publishable": False,
            "current_price": 80,
            "base_value": 100,
            "expected_value": 110,
            "margin_of_safety": 0.2,
            "trace": {},
        },
    )
    monkeypatch.setattr(service.valuation_service, "persist_output", lambda *a, **k: None)
    monkeypatch.setattr(
        module.FinancialSnapshotBuilder,
        "build",
        lambda *a: SimpleNamespace(facts={}, excluded_present=[]),
    )
    audit = SimpleNamespace(
        passed=True,
        source_coverage_score=100,
        unsupported_claims=[],
        weak_claims=[],
        data_conflicts=[],
        required_fixes=[],
        as_dict=lambda: {},
    )
    monkeypatch.setattr(service.auditor, "audit", lambda **k: audit)
    monkeypatch.setattr(service, "_build_claims", lambda *a: [])
    salvedad = "\n\n" + module.SALVEDAD_MEMO_ES + "\n"
    monkeypatch.setattr(service, "_render_markdown", lambda *a, **k: "# Fixture" + salvedad)
    monkeypatch.setattr(module, "retrieve_thesis_context", lambda *a: [])
    monkeypatch.setattr(module, "maybe_deep_narrative", lambda *a, **k: None)
    monkeypatch.setattr(ThesisGraphService, "build", lambda *a, **k: None)
    monkeypatch.setattr(RedTeamService, "run", lambda *a, **k: None)
    return service


def _company(db, ticker="POOL"):
    from app.models.entities import Company

    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        sector="Industrials",
        industry="Distribution",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _thesis_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    return session


def test_thesis_memo_lleva_seccion_macro_oficial(monkeypatch):
    # Mutante: quitar la sección del memo en thesis_service.
    async def fake_pack():
        return {
            "status": "ok",
            "sources": [
                {"source_id": "ecb", "fuente": "BCE", "status": "ok", "indicators": ECB_OK["indicators"]}
            ],
            "disclaimer": DISCLAIMER,
        }

    monkeypatch.setattr(macro_evidence, "build_macro_evidence_pack", fake_pack)
    service = _thesis_service_con_dobles(monkeypatch)
    with _thesis_db() as db:
        _company(db)
        version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
        memo = version.thesis_markdown
    assert "## Contexto macro oficial" in memo
    assert "2.15" in memo
    assert "BCE" in memo
    assert "No es asesoramiento financiero" in memo


def test_thesis_memo_macro_roto_se_declara_y_no_rompe_la_tesis(monkeypatch):
    # Mutante: propagar la excepción del pack (rompería la generación).
    async def boom():
        raise RuntimeError("fuentes caídas")

    monkeypatch.setattr(macro_evidence, "build_macro_evidence_pack", boom)
    service = _thesis_service_con_dobles(monkeypatch)
    with _thesis_db() as db:
        _company(db)
        version = service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
        memo = version.thesis_markdown
    assert "## Contexto macro oficial" in memo
    assert NO_DATA_NOTE_ES in memo


def test_negative_cache_caduca_con_el_ttl(monkeypatch):
    # Mata el mutante TTL eterno: pasado el minuto, la caché negativa muere
    # y las fuentes se vuelven a consultar.
    from app.services import brain_live_tools

    calls = {"n": 0}
    now = [1000.0]

    async def failing():
        calls["n"] += 1
        raise RuntimeError("caída")

    monkeypatch.setattr(brain_live_tools, "_live_calls_allowed", lambda: True)
    monkeypatch.setattr(macro_evidence, "resolve_fetcher", lambda spec: failing)
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)
    monkeypatch.setattr(macro_evidence.time, "monotonic", lambda: now[0])

    first = asyncio.run(build_macro_evidence_pack())
    assert first["status"] == "unavailable"
    assert calls["n"] == 2
    # Dentro del TTL: se sirve la caché.
    now[0] = 1000.0 + 59.0
    assert asyncio.run(build_macro_evidence_pack()) == first
    assert calls["n"] == 2
    # Pasado el TTL: se reintenta contra las fuentes.
    now[0] = 1000.0 + 61.0
    assert asyncio.run(build_macro_evidence_pack())["status"] == "unavailable"
    assert calls["n"] == 4
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)


def test_fuentes_inyectadas_jamas_se_cachean(monkeypatch):
    # La caché negativa es solo del camino en vivo: con fuentes inyectadas
    # (tests, y cualquier llamada explícita) no se escribe ni se lee.
    calls = {"n": 0}

    async def failing():
        calls["n"] += 1
        raise RuntimeError("caída")

    monkeypatch.setattr(macro_evidence, "resolve_fetcher", lambda spec: failing)
    monkeypatch.setattr(macro_evidence, "_negative_cache", None)

    pack = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    assert pack["status"] == "unavailable"
    assert macro_evidence._negative_cache is None
    pack2 = asyncio.run(build_macro_evidence_pack((ECB, EUROSTAT)))
    assert pack2["status"] == "unavailable"
    assert calls["n"] == 4  # cada llamada consulta: nunca cache de inyectadas


def test_default_pack_uses_only_evidence_scope_not_the_whole_cerebro_catalog(monkeypatch):
    # La tesis/régimen solo consulta BCE y Eurostat. H.4.1 puede ampliar el
    # catálogo del Cerebro sin entrar en el pack de evidencia.
    from app.services.macro_source_registry import EVIDENCE_SOURCES, MACRO_SOURCES

    allowed = ["ecb", "eurostat"]
    fed = next(spec for spec in MACRO_SOURCES if spec.id == "fed_h41")
    assert fed.ambitos == ("cerebro",)
    assert [spec.id for spec in EVIDENCE_SOURCES] == allowed
    resolved: list[str] = []
    fetched: set[str] = set()

    def resolve(spec):
        resolved.append(spec.id)

        async def fetch():
            fetched.add(spec.id)
            return {"status": "ok", "indicators": []}

        return fetch

    from app.services import brain_live_tools

    monkeypatch.setattr(macro_evidence, "resolve_fetcher", resolve)
    monkeypatch.setattr(brain_live_tools, "_live_calls_allowed", lambda: True)
    pack = asyncio.run(build_macro_evidence_pack())
    assert resolved == allowed
    assert fetched == set(allowed)
    assert [block["source_id"] for block in pack["sources"]] == allowed
