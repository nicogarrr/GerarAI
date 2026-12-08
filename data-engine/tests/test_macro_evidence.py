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
        payload = asyncio.run(market_context.regime(db))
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
        payload = asyncio.run(market_context.regime(db))
    assert payload["macro_context"]["status"] == "unavailable"
    assert payload["macro_context"]["aviso"] == NO_DATA_NOTE_ES
