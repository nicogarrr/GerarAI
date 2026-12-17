"""Consistencia canónica del valor justo entre screener, snapshot, forecast, share y PDF."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.portfolio import portfolio_forecast
from app.models.entities import (
    Base,
    Claim,
    ClaimEvidence,
    Company,
    FundamentalModelVersion,
    MarketPrice,
    Position,
    Tenant,
    ThesisSection,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
)
from app.services import fair_value_service as fvs
from app.services import thesis_share_service as share_service
from app.services.company_snapshot_service import CompanySnapshotService
from app.services.screener_context_metrics import context_observations
from app.services.thesis_pdf_service import export_thesis_pdf_for_ticker
from app.services.thesis_service import _last_official_close_date


@pytest.fixture()
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as setup:
        owner = Tenant(external_id="owner", name="Owner", status="active", metadata_={})
        other = Tenant(external_id="other", name="Other", status="active", metadata_={})
        setup.add_all([owner, other])
        setup.commit()
        owner_id, other_id = owner.id, other.id

    def open_session(tenant_id: int) -> Session:
        session = factory()
        session.info["tenant_id"] = tenant_id
        return session

    yield open_session, owner_id, other_id
    engine.dispose()


def _company(
    db: Session,
    ticker: str,
    *,
    currency: str = "USD",
    exchange: str = "NASDAQ",
) -> Company:
    company = Company(
        ticker=ticker,
        name=f"{ticker} Corp",
        exchange=exchange,
        currency=currency,
        sector="Technology",
        industry="Software",
        company_type="mature",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _publishable_model(
    db: Session,
    company: Company,
    *,
    version: int = 1,
    horizon_years: int = 7,
    probs: dict | None = None,
    input_fp: str | None = None,
) -> FundamentalModelVersion:
    model = FundamentalModelVersion(
        company_id=company.id,
        version=version,
        engine_version="e1",
        algorithm_version="a1",
        framework_key="dcf",
        horizon_years=horizon_years,
        status="ok",
        publishable=True,
        input_fingerprint=input_fp or f"fp-{company.ticker}-{version}",
        forecast_fingerprint=f"fc-{company.ticker}-{version}",
        market_snapshot_fingerprint=f"ms-{company.ticker}-{version}",
        valuation_snapshot_fingerprint=f"vs-{company.ticker}-{version}",
        scenario_probabilities=probs or {},
    )
    db.add(model)
    db.commit()
    return model


def test_screener_mos_uses_canonical_fair_value_shared_adr_and_gbp_parity(world):
    open_session, owner_id, other_id = world
    now = datetime.now(UTC)

    with open_session(owner_id) as db:
        aapl = _company(db, "AAPL", currency="USD")
        baba = _company(db, "BABA", currency="USD")
        cgeo = _company(db, "CGEO.L", currency="GBX", exchange="LSE")
        mismatch = _company(db, "MISM", currency="USD")

        _publishable_model(db, aapl)
        db.add(
            ThesisVersion(
                company_id=aapl.id,
                version=1,
                status="published",
                rating="buy",
                executive_summary="Tesis AAPL",
                thesis_markdown="# AAPL",
                expected_value=Decimal("200"),
                valuation_basis={"value_currency": "USD", "value_per_share_basis": "ordinary_share"},
                created_at=now,
                updated_at=now,
            )
        )
        # Motor antiguo con otro margen: la tesis publicada vigente manda en MoS.
        vm_aapl = ValuationModel(
            company_id=aapl.id,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
        )
        db.add(vm_aapl)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm_aapl.id,
                scenario="base",
                value_per_share=Decimal("120"),
                output_payload={
                    "expected_value": 120.0,
                    "margin_of_safety": 0.05,
                    "trace": {"margin_of_safety_convention": "discount_to_value_v1"},
                },
            )
        )

        # ADR: ordinaria 10, ADR 80 -> vs cierre 60 = (80 - 60) / 80 = 0.25
        vm_baba = ValuationModel(
            company_id=baba.id,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
        )
        db.add(vm_baba)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm_baba.id,
                scenario="base",
                value_per_share=Decimal("10"),
                output_payload={
                    "expected_value": 10.0,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share",
                    "adr_ratio": 8.0,
                    "listed_share_values": {"expected": 80.0, "base": 80.0},
                    "margin_of_safety": -5.0,
                    "trace": {"margin_of_safety_convention": "discount_to_value_v1"},
                },
            )
        )

        # Londres GBp: cierre 4000 GBp (= 40 GBP) vs valor justo 50 GBP -> MoS = 0.20
        vm_cgeo = ValuationModel(
            company_id=cgeo.id,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
        )
        db.add(vm_cgeo)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm_cgeo.id,
                scenario="base",
                value_per_share=Decimal("50"),
                output_payload={"expected_value": 50.0, "base_value": 50.0, "value_currency": "GBP", "value_per_share_basis": "ordinary_share"},
            )
        )

        # Mismatch divisa: compania USD con cierre EUR -> no calcula MoS
        vm_mism = ValuationModel(
            company_id=mismatch.id,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
        )
        db.add(vm_mism)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm_mism.id,
                scenario="base",
                value_per_share=Decimal("100"),
                output_payload={"expected_value": 100.0, "value_currency": "USD", "value_per_share_basis": "ordinary_share"},
            )
        )

        # Ultimo cierre oficial que la tesis (creada "now") pudo conocer: un cierre
        # posterior la desplazaria (inputs_nuevos). "Ayer" no vale: en domingo/lunes
        # es sabado/domingo, posterior al ultimo cierre (viernes), y la tesis perdia.
        close_day = _last_official_close_date(now)
        db.add_all(
            [
                MarketPrice(
                    company_id=aapl.id, date=close_day, close=Decimal("100"), quote_currency="USD", source="yfinance"
                ),
                MarketPrice(
                    company_id=baba.id, date=close_day, close=Decimal("60"), quote_currency="USD", source="yfinance"
                ),
                MarketPrice(
                    company_id=cgeo.id, date=close_day, close=Decimal("4000"), quote_currency="GBp", source="yfinance"
                ),
                MarketPrice(
                    company_id=mismatch.id, date=close_day, close=Decimal("80"), quote_currency="EUR", source="yfinance"
                ),
            ]
        )
        db.commit()

    # Non-owner tenant gets shared published thesis + shared final model MoS!
    with open_session(other_id) as db:
        obs = context_observations(db, {"margen_seguridad"})
        assert obs[aapl.id]["margen_seguridad"].value == pytest.approx(Decimal("0.5"))
        assert obs[baba.id]["margen_seguridad"].value == pytest.approx(Decimal("0.25"))
        assert obs[cgeo.id]["margen_seguridad"].value == pytest.approx(Decimal("0.2"))
        assert "margen_seguridad" not in obs.get(mismatch.id, {})


def test_company_snapshot_valuation_summary_aligns_with_fair_value_service(world):
    open_session, owner_id, other_id = world
    now = datetime.now(UTC)

    with open_session(owner_id) as db:
        # 1. Final-model-only (no thesis), with ADR listed_share_values
        adr = _company(db, "TSM", currency="USD")
        adr.factor_tags = ["adr:8"]  # ratio del fixture (ordinarias por ADR)
        vm = ValuationModel(
            company_id=adr.id,
            model_type="dcf",
            version=2,
            status="final",
            created_at=now,
            updated_at=now,
        )
        db.add(vm)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm.id,
                scenario="base",
                value_per_share=Decimal("20"),
                output_payload={
                    "current_price": 120.0,
                    "bear_value": 15.0,
                    "base_value": 20.0,
                    "bull_value": 25.0,
                    "expected_value": 20.0,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share",
                    "adr_ratio": 8.0,
                    "listed_share_values": {
                        "bear": 120.0,
                        "base": 160.0,
                        "bull": 200.0,
                        "expected": 160.0,
                    },
                    "margin_of_safety": 0.25,
                    "trace": {"margin_of_safety_convention": "discount_to_value_v1"},
                },
            )
        )

        # 2. Stale published thesis displaced by Final ValuationModel
        stale_co = _company(db, "STALE", currency="USD")
        old = now - timedelta(days=240)
        _publishable_model(db, stale_co)
        db.add(
            ThesisVersion(
                company_id=stale_co.id,
                version=1,
                status="published",
                rating="buy",
                executive_summary="Antigua",
                thesis_markdown="# Old",
                expected_value=Decimal("300"),
                base_value=Decimal("300"),
                created_at=old,
                updated_at=old,
            )
        )
        vm_stale = ValuationModel(
            company_id=stale_co.id,
            model_type="dcf",
            version=1,
            status="final",
            created_at=now,
            updated_at=now,
        )
        db.add(vm_stale)
        db.flush()
        db.add(
            ValuationOutput(
                valuation_model_id=vm_stale.id,
                scenario="base",
                value_per_share=Decimal("110"),
                output_payload={
                    "current_price": 88.0,
                    "expected_value": 110.0,
                    "value_currency": "USD", "value_per_share_basis": "ordinary_share",
                    "base_value": 110.0,
                    "margin_of_safety": 0.20,
                    "trace": {"margin_of_safety_convention": "discount_to_value_v1"},
                },
            )
        )
        db.commit()

    # Non-owner reads snapshots via single and batch -> parity with resolve_fair_values!
    with open_session(other_id) as db:
        service = CompanySnapshotService()
        fvs_map = fvs.resolve_fair_values(db, [adr, stale_co])
        batch = service.build_many(db, [adr, stale_co])
        for comp in (adr, stale_co):
            single = service.build(db, comp)
            assert single.model_dump(mode="json") == batch[comp.id].model_dump(mode="json")
            assert float(single.valuation_summary.expected_value) == pytest.approx(
                fvs_map[comp.id]["value"]
            )

        adr_snap = batch[adr.id]
        assert adr_snap.valuation_summary.status == "final"
        assert adr_snap.valuation_summary.expected_value == Decimal("160.0")
        assert adr_snap.valuation_summary.bear_value == Decimal("120.0")
        assert adr_snap.valuation_summary.bull_value == Decimal("200.0")
        assert adr_snap.valuation_summary.margin_of_safety == Decimal("0.25")
        assert adr_snap.valuation_summary.margin_of_safety_status == "verified"

        stale_snap = batch[stale_co.id]
        assert stale_snap.valuation_summary.expected_value == Decimal("110.0")
        assert stale_snap.valuation_summary.margin_of_safety == Decimal("0.20")


def test_portfolio_forecast_uses_shared_published_thesis_and_model_fallback(world):
    open_session, owner_id, other_id = world
    now = datetime.now(UTC)

    with open_session(owner_id) as db:
        meta = _company(db, "META", currency="USD")
        draft_co = _company(db, "DRF2", currency="USD")
        _publishable_model(
            db, meta, version=1, horizon_years=7, probs={"bear": 0.2, "base": 0.6, "bull": 0.2}, input_fp="meta-fp"
        )
        db.add(
            ThesisVersion(
                company_id=meta.id,
                version=1,
                status="published",
                rating="buy",
                executive_summary="Meta thesis",
                thesis_markdown="# META",
                bear_value=Decimal("400"),
                base_value=Decimal("600"),
                bull_value=Decimal("800"),
                expected_value=Decimal("600"),
                valuation_basis={
                    "value_per_share_basis": "ordinary_share",
                    "model_input_fingerprint": "meta-fp",
                },
                created_at=now,
                updated_at=now,
            )
        )
        # Draft-only thesis owned by tenant 1 must NOT be shared
        db.add(
            ThesisVersion(
                company_id=draft_co.id,
                version=1,
                status="draft",
                rating="buy",
                executive_summary="Draft",
                thesis_markdown="# Draft",
                bear_value=Decimal("100"),
                base_value=Decimal("200"),
                bull_value=Decimal("300"),
                valuation_basis={"value_per_share_basis": "ordinary_share"},
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

    with open_session(other_id) as db:
        db.add_all(
            [
                Position(
                    company_id=meta.id,
                    quantity=Decimal("10"),
                    average_cost=Decimal("300"),
                    market_price=Decimal("400"),
                    market_value=Decimal("4000"),
                    market_value_base=Decimal("4000"),
                    currency="USD",
                    base_currency="EUR",
                    source="ibkr_flex",
                    as_of=date(2026, 10, 9),
                ),
                Position(
                    company_id=draft_co.id,
                    quantity=Decimal("10"),
                    average_cost=Decimal("100"),
                    market_price=Decimal("100"),
                    market_value=Decimal("1000"),
                    market_value_base=Decimal("1000"),
                    currency="USD",
                    base_currency="EUR",
                    source="ibkr_flex",
                    as_of=date(2026, 10, 9),
                ),
            ]
        )
        db.commit()

        result = portfolio_forecast(db=db)
        covered = {p["ticker"]: p for p in result["positions"]}
        excluded = {e["ticker"]: e for e in result["excluded"]}
        assert "META" in covered
        assert covered["META"]["horizon_years"] == 7
        assert covered["META"]["cagr"]["base"] == pytest.approx((600.0 / 400.0) ** (1.0 / 7.0) - 1.0)
        assert excluded["DRF2"]["reason_code"] == "no_published_thesis"


def test_public_share_payload_applies_adr_listed_values(world):
    open_session, owner_id, _other_id = world

    with open_session(owner_id) as db:
        adr = _company(db, "BABA", currency="USD")
        _publishable_model(db, adr)
        thesis = ThesisVersion(
            company_id=adr.id,
            version=1,
            status="published",
            rating="buy",
            executive_summary="ADR BABA",
            thesis_markdown="# BABA",
            current_price=Decimal("80"),
            bear_value=Decimal("8"),
            base_value=Decimal("15"),
            bull_value=Decimal("20"),
            expected_value=Decimal("15"),
            margin_of_safety=Decimal("0.33"),
            valuation_basis={
                "adr_ratio": 8.0,
                "value_per_share_basis": "ordinary_share",
                "listed_share_values": {
                    "bear": 64.0,
                    "base": 120.0,
                    "bull": 160.0,
                    "expected": 120.0,
                },
            },
        )
        db.add(thesis)
        db.commit()
        token, _ = share_service.create_link(db, thesis)
        payload = share_service.public_payload(db, token)
        assert payload is not None
        assert payload["bear_value"] == 64.0
        assert payload["base_value"] == 120.0
        assert payload["bull_value"] == 160.0
        assert payload["expected_value"] == 120.0

        # ADR without listed_share_values never leaks ordinary-share numbers
        adr2 = _company(db, "ADRN", currency="USD")
        _publishable_model(db, adr2)
        thesis2 = ThesisVersion(
            company_id=adr2.id,
            version=1,
            status="published",
            rating="buy",
            executive_summary="ADR sin listed",
            thesis_markdown="# ADRN",
            expected_value=Decimal("15"),
            base_value=Decimal("15"),
            valuation_basis={"adr_ratio": 8.0, "value_per_share_basis": "ordinary_share"},
        )
        db.add(thesis2)
        db.commit()
        token2, _ = share_service.create_link(db, thesis2)
        payload2 = share_service.public_payload(db, token2)
        assert payload2 is not None
        assert payload2["expected_value"] is None
        assert payload2["base_value"] is None


def test_pdf_export_supports_shared_published_thesis_and_decision_summary(world):
    open_session, owner_id, other_id = world
    now = datetime.now(UTC)

    with open_session(owner_id) as db:
        nvda = _company(db, "NVDA", currency="USD")
        _publishable_model(db, nvda)
        thesis = ThesisVersion(
            company_id=nvda.id,
            version=2,
            status="published",
            rating="buy",
            executive_summary="Liderazgo en computación acelerada.",
            thesis_markdown="# NVDA",
            current_price=Decimal("100"),
            expected_value=Decimal("140"),
            margin_of_safety=Decimal("0.2857"),
            catalysts=[{"label": "Lanzamiento arquitectura Rubin"}],
            invalidation_criteria=["Margen bruto por debajo del 65 %"],
            valuation_basis={"margin_of_safety_convention": "discount_to_value_v1", "value_currency": "USD", "value_per_share_basis": "ordinary_share"},
            created_at=now,
            updated_at=now,
        )
        db.add(thesis)
        db.flush()
        db.add(
            ThesisSection(
                company_id=nvda.id,
                thesis_version_id=thesis.id,
                section_key="moat",
                order_index=1,
                title="1. Ventaja competitiva",
                body="Ecosistema CUDA y escala de centros de datos.",
            )
        )
        claim = Claim(
            company_id=nvda.id,
            thesis_version_id=thesis.id,
            statement="Ingresos de centros de datos crecieron en el ejercicio.",
            status="verified",
        )
        db.add(claim)
        db.flush()
        db.add(
            ClaimEvidence(
                claim_id=claim.id,
                source_url="https://www.sec.gov/nvda-10k",
                summary="10-K SEC",
                source_tier="primary",
            )
        )
        db.commit()

    with open_session(other_id) as db:
        pdf_bytes, filename = export_thesis_pdf_for_ticker(db, "NVDA")
        assert filename == "gerarai-tesis-NVDA-v2.pdf"
        assert pdf_bytes.startswith(b"%PDF-")
        reader = PdfReader(io.BytesIO(pdf_bytes))
        full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        assert "Resumen de decisión" in full_text
        assert "Valor justo canónico" in full_text
        assert "140" in full_text
        assert "Margen de seguridad" in full_text
        assert "Lanzamiento arquitectura Rubin" in full_text
        assert "Margen bruto por debajo del 65 %" in full_text
        assert "Ventaja competitiva" in full_text
        assert "FUENTES OFICIALES" in " ".join(full_text.split())


@pytest.mark.parametrize(
    "now,expected",
    [
        (datetime(2026, 12, 6, 5, 30, tzinfo=UTC), date(2026, 12, 4)),  # domingo -> viernes
        (datetime(2026, 12, 7, 5, 30, tzinfo=UTC), date(2026, 12, 4)),  # lunes antes de la sesion -> viernes
        (datetime(2026, 12, 8, 5, 30, tzinfo=UTC), date(2026, 12, 7)),  # martes antes de la sesion -> lunes
        (datetime(2026, 12, 8, 22, 0, tzinfo=UTC), date(2026, 12, 8)),  # martes tras el cierre -> martes
    ],
)
def test_ultimo_cierre_oficial_no_es_ayer_en_fin_de_semana(now, expected):
    """Raiz del nightly del 6-dic: «ayer» (sabado/domingo) iba por delante del ultimo cierre oficial."""
    anchor = _last_official_close_date(now)
    assert anchor == expected
    yesterday = now.date() - timedelta(days=1)
    assert (yesterday > anchor) is (now.weekday() in (6, 0))
