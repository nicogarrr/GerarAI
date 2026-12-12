"""Importacion por captura con LLM BYOK contra los fixtures grabados del diseno.

Fixtures en tests/fixtures/capture/ (01 ejemplo anonimizado, 02-04 sinteticos,
05 ilegible, 06 no cuadra). Sin LLM real: proveedor falso con la extraccion
grabada. La imagen de ejemplo nunca entra en el repo.
"""
import asyncio
import io
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.llm.contracts import ImagePart, LLMRequest, Message, MessageRole
from app.models import CashBalance, Company, Position, Tenant, WatchItem
from app.services import portfolio_image_import as imports
from app.services import portfolio_image_vision as vision
from app.services.portfolio_image_import import (
    ConfirmedCashRow,
    ConfirmedImageRow,
    confirm_review,
    review_rows,
)
from app.services.portfolio_image_vision import (
    ScreenshotExtraction,
    VisionUnavailable,
    preview_screenshot,
    reconcile,
    sanitize_image,
    vision_capability,
)

FIXTURES = Path(__file__).parent / "fixtures" / "capture"


def load(name):
    return json.loads((FIXTURES / name).read_text())


ALL = sorted(p.name for p in FIXTURES.glob("*.json"))


@pytest.mark.parametrize("name", ALL)
def test_fixture_checks_match_expected(name):
    fixture = load(name)
    extraction = ScreenshotExtraction.model_validate(fixture["extraction"])
    result = reconcile(extraction)
    got = {c["id"]: c["verdict"] for c in result["checks"]}
    for expected in fixture["expected_checks"]:
        if expected["id"] in got:
            assert got[expected["id"]] == expected["verdict"], (
                name, expected["id"], got[expected["id"]]
            )
    assert result["decision"]["status"] == fixture["expected_decision"]["status"]


def test_ibkr_example_residual_leverage_and_abbreviated_cash():
    fixture = load("01-ibkr-ejemplo-anonimizado.json")
    result = reconcile(ScreenshotExtraction.model_validate(fixture["extraction"]))
    checks = {c["id"]: c for c in result["checks"]}
    assert checks["cash-total-vs-net"]["computed"]["residual"] == "-5.97"
    assert checks["leverage-declared"]["computed"]["gross_exposure_pct"] == "248.52"
    decision = result["decision"]
    assert decision["importable"]["cash_exact"] == [
        {"currency": "EUR", "amount": "700.85"}
    ]
    assert any("USD" in item["field"] for item in decision["not_importable"])
    assert {p["ticker"]: p["quantity"] for p in decision["importable"]["positions"]} == {
        "UBER": "15", "ASTS": "279",
    }


def test_no_cuadra_blocks_portfolio():
    fixture = load("06-no-cuadra-sintetico.json")
    result = reconcile(ScreenshotExtraction.model_validate(fixture["extraction"]))
    assert result["decision"]["status"] == "blocked"
    assert not result["decision"]["can_confirm_portfolio"]
    assert "qty-price-value" in result["decision"]["blocking_check_ids"]


def png_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class FakeProvider:
    name = "openai"
    model = "fake-vision"

    def __init__(self, payload):
        self.payload = payload
        self.request = None

    async def complete(self, request):
        from app.llm.contracts import LLMResponse, Usage

        self.request = request
        return LLMResponse(
            message=Message(MessageRole.ASSISTANT, json.dumps(self.payload)),
            usage=Usage(10, 10, 20), model=self.model, provider=self.name,
        )


def test_preview_byok_sanitized_no_cache_no_retention():
    fixture = load("01-ibkr-ejemplo-anonimizado.json")
    provider = FakeProvider(fixture["extraction"])
    result = asyncio.run(preview_screenshot(png_bytes(), provider=provider))
    assert result["mode"] == "vision_llm"
    assert result["image_retained"] is False
    assert result["decision"]["status"] == "ready_for_review"
    assert provider.request.cache is False
    assert provider.request.messages[0].images[0].media_type == "image/png"


def test_illegible_declared():
    fixture = load("05-ilegible-sintetico.json")
    provider = FakeProvider(fixture["extraction"])
    with pytest.raises(VisionUnavailable) as exc:
        asyncio.run(preview_screenshot(png_bytes(), provider=provider))
    assert exc.value.code == "unreadable"


def test_no_byok_key_degrades_to_ocr_never_platform(monkeypatch):
    monkeypatch.setattr("app.llm.tenant_config.current_tenant_llm_config", lambda: None)
    monkeypatch.setattr(
        vision, "extract_image",
        lambda data: {"rows": [{"identity": "ASTS", "quantity": "279"}]},
    )
    result = asyncio.run(preview_screenshot(png_bytes()))
    assert result["mode"] == "ocr_local"
    assert result["degraded_reason"] == "no_byok_key"


def test_vision_capability_unknown_not_guessed_from_name():
    assert vision_capability("openai", "gpt-4.1-mini") == "unknown"
    assert vision_capability("anthropic", "claude-haiku-5-5") == "unknown"


def test_exif_stripped_and_limits():
    image = Image.new("RGB", (200, 200), "white")
    exif = Image.Exif()
    exif[271] = "CamaraSecreta"
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    png, _ = sanitize_image(buffer.getvalue())
    with Image.open(io.BytesIO(png)) as cleaned:
        assert cleaned.format == "PNG"
        assert not dict(cleaned.getexif())
    with pytest.raises(ValueError, match="2 MB"):
        sanitize_image(b"x" * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="leer"):
        sanitize_image(b"not an image at all........")


def test_adapter_payloads_carry_image():
    from app.llm.adapters import AnthropicMessagesProvider, OpenAICompatibleProvider

    request = LLMRequest(messages=[Message(
        MessageRole.USER, "extrae", images=[ImagePart("image/png", "QUJD")]
    )])
    openai = OpenAICompatibleProvider(
        api_key="k", base_url="https://api.openai.com/v1",
        default_model="m", provider_name="openai",
    )
    content = openai._build_payload(request, "m")["messages"][0]["content"]
    assert content[1]["image_url"]["url"] == "data:image/png;base64,QUJD"
    anthropic = AnthropicMessagesProvider(
        api_key="k", base_url="https://api.anthropic.com/v1",
        default_model="m", provider_name="anthropic",
    )
    blocks = anthropic._build_payload(request, "m")["messages"][0]["content"]
    assert blocks[0]["type"] == "image"
    assert blocks[0]["source"] == {
        "type": "base64", "media_type": "image/png", "data": "QUJD",
    }


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Tenant(id=1, external_id="a", name="A"))
        for ticker, name in [("ASTS", "AST SpaceMobile"), ("UBER", "Uber Technologies")]:
            session.add(Company(
                ticker=ticker, name=name, currency="USD", exchange="NASDAQ",
                sector="Tech", industry="X", company_type="standard",
                valuation_model="standard_dcf",
            ))
        session.commit()
        session.info["tenant_id"] = 1
        yield session


@pytest.fixture()
def quotes(db, monkeypatch):
    from app.services.extended_quote_service import ExtendedQuote

    now = int(datetime.now(UTC).timestamp())
    data = {
        "ASTS": ExtendedQuote(ticker="ASTS", status="available", price=20,
                              currency="USD", timestamp=now, fetched_at=now),
        "UBER": ExtendedQuote(ticker="UBER", status="available", price=63.86,
                              currency="USD", timestamp=now, fetched_at=now),
    }
    monkeypatch.setattr(imports.extended_quote_service, "get",
                        AsyncMock(side_effect=lambda ticker: data[ticker]))
    return data


def ibkr_rows_cash():
    rows = [
        ConfirmedImageRow(ticker="ASTS", quantity="279", currency="USD",
                          confirmed=True, destination="both"),
        ConfirmedImageRow(ticker="UBER", quantity="15", currency="USD",
                          confirmed=True, destination="portfolio"),
    ]
    cash = [ConfirmedCashRow(currency="EUR", amount="700.85", confirmed=True)]
    return rows, cash


def test_commit_atomic_idempotent_source_and_no_fiscal_cost(db, quotes):
    fixture = load("01-ibkr-ejemplo-anonimizado.json")
    rows, cash = ibkr_rows_cash()
    review = asyncio.run(review_rows(
        db, "a" * 64, rows, cash=cash, captured_date="2026-12-12",
        broker_id="interactive_brokers", extraction=fixture["extraction"],
        provenance_detail={"via": "llm_byok", "provider": "openai"},
    ))
    assert review["can_confirm"] and review["snapshot_fingerprint"]
    result = confirm_review(db, review["review_id"], True)
    assert result == {"status": "imported", "positions_imported": 2,
                      "watchlist_added": 1, "cash_imported": 1}
    positions = {p.company.ticker: p for p in db.scalars(select(Position))}
    for position in positions.values():
        assert position.source == "screenshot_confirmed"
        assert position.cost_basis_native is None
        assert position.average_cost == Decimal("0")
        assert str(position.statement_as_of) == "2026-12-12"
    balances = {c.currency: (c.balance, c.source) for c in db.scalars(select(CashBalance))}
    assert balances == {"EUR": (Decimal("700.85"), "screenshot_confirmed")}
    assert db.scalar(select(func.count()).select_from(WatchItem)) == 1
    # Misma foto (otro image_hash por recorte): huella identica = no-op.
    again = asyncio.run(review_rows(
        db, "b" * 64, rows, cash=cash, captured_date="2026-12-12",
        broker_id="interactive_brokers", extraction=fixture["extraction"],
    ))
    assert again["already_imported"]
    assert db.scalar(select(func.count()).select_from(Position)) == 2
    assert db.scalar(select(func.count()).select_from(CashBalance)) == 1


def test_abbreviated_cash_and_blocking_checks_rejected(db, quotes):
    rows, _ = ibkr_rows_cash()
    abbreviated = [ConfirmedCashRow(currency="USD", amount="-5300",
                                    confirmed=True, exact=False)]
    with pytest.raises(ValueError, match="abreviado"):
        asyncio.run(review_rows(db, "a" * 64, rows, cash=abbreviated,
                                captured_date="2026-12-12"))
    blocked = load("06-no-cuadra-sintetico.json")
    with pytest.raises(ValueError, match="no cuadra"):
        asyncio.run(review_rows(db, "a" * 64, rows, captured_date="2026-12-12",
                                extraction=blocked["extraction"]))
    # Seguimiento sin cantidades de cartera: el bloqueo no aplica.
    watch_rows = [r.model_copy(update={"destination": "watchlist"}) for r in rows]
    review = asyncio.run(review_rows(db, "c" * 64, watch_rows,
                                     extraction=blocked["extraction"]))
    assert confirm_review(db, review["review_id"], True)["watchlist_added"] == 2
    assert db.scalar(select(func.count()).select_from(Position)) == 0
