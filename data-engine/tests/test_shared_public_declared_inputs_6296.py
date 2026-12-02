"""#6296 (solo tests): shared_public_declared_inputs solo comparte guias extract/oficial y
estimaciones derive/derivado de OTRO tenant; cualquier otra combinacion queda fuera."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Document, Tenant
from app.models.declared_input_value import DeclaredInputValue
from app.models.entities import Base
from app.services.shared_public_fundamentals import shared_public_declared_inputs

DONOR, EMPTY, OTHER_DONOR = 1, 2, 3


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    for tenant_id in (DONOR, EMPTY, OTHER_DONOR):
        db.add(Tenant(id=tenant_id, external_id=f"t{tenant_id}", name=f"T{tenant_id}"))
    db.add(Company(
        id=1, ticker="SHR", name="Shr Inc", exchange="NASDAQ", currency="USD", sector="Tech",
        industry="Software", company_type="mature", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.add(Company(
        id=2, ticker="OTH", name="Oth Inc", exchange="NASDAQ", currency="USD", sector="Tech",
        industry="Software", company_type="mature", valuation_model="dcf",
        special_sources=[], special_risks=[], factor_tags=[],
    ))
    db.commit()
    yield db
    db.close()
    engine.dispose()


def _row(tenant_id, key, *, method, status, company_id=1, document_id=None, superseded=False):
    return DeclaredInputValue(
        tenant_id=tenant_id, company_id=company_id, input_key=key, segment_key="",
        base=Decimal("100"), unit="USD", status=status, method=method, as_of=date(2026, 3, 1),
        document_id=document_id, metadata_={},
        superseded_at=datetime(2026, 4, 1, tzinfo=UTC) if superseded else None,
    )


def _seed(db: Session, tenant_id: int, *rows: DeclaredInputValue) -> None:
    db.info["tenant_id"] = tenant_id
    db.add_all(rows)
    db.commit()


def _read(db: Session, prefix: str, *, as_tenant: int = EMPTY, **kwargs) -> list[str]:
    db.info["tenant_id"] = as_tenant
    return [r.input_key for r in shared_public_declared_inputs(db, 1, key_prefix=prefix, **kwargs)]


# ---------------------------------------------------------------- guidance


def test_guidance_extract_oficial_of_another_tenant_is_shared(world):
    _seed(world, DONOR, _row(DONOR, "guidance.revenue.fy26", method="extract", status="oficial"))
    assert _read(world, "guidance.") == ["guidance.revenue.fy26"]


@pytest.mark.parametrize(
    "method,status",
    [
        ("extract", "estimado"),
        ("extract", "derivado"),
        ("extract", "supuesto_por_defecto"),
        ("extract", "manual"),
        ("infer", "oficial"),
        ("derive", "oficial"),
        ("default", "oficial"),
        ("manual", "oficial"),
        ("derive", "derivado"),
    ],
)
def test_guidance_row_failing_method_or_status_is_never_shared(world, method, status):
    _seed(world, DONOR, _row(DONOR, "guidance.revenue.fy26", method=method, status=status))
    assert _read(world, "guidance.") == []


def test_guidance_filter_keeps_only_the_official_row_next_to_invalid_ones(world):
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.a", method="extract", status="oficial"),
        _row(DONOR, "guidance.b", method="extract", status="estimado"),
        _row(DONOR, "guidance.c", method="infer", status="oficial"),
        _row(DONOR, "guidance.d", method="manual", status="manual"),
    )
    assert _read(world, "guidance.") == ["guidance.a"]


# ---------------------------------------------------------------- estimates


def test_estimate_derive_derivado_of_another_tenant_is_shared(world):
    _seed(world, DONOR, _row(DONOR, "estimate.revenue.fy26", method="derive", status="derivado"))
    assert _read(world, "estimate.") == ["estimate.revenue.fy26"]


@pytest.mark.parametrize(
    "method,status",
    [
        ("derive", "estimado"),
        ("derive", "oficial"),
        ("derive", "supuesto_por_defecto"),
        ("derive", "manual"),
        ("extract", "derivado"),
        ("infer", "derivado"),
        ("default", "derivado"),
        ("manual", "derivado"),
        ("extract", "oficial"),
    ],
)
def test_estimate_row_failing_method_or_status_is_never_shared(world, method, status):
    _seed(world, DONOR, _row(DONOR, "estimate.revenue.fy26", method=method, status=status))
    assert _read(world, "estimate.") == []


def test_estimate_filter_keeps_only_the_derived_row_next_to_invalid_ones(world):
    _seed(
        world, DONOR,
        _row(DONOR, "estimate.a", method="derive", status="derivado"),
        _row(DONOR, "estimate.b", method="derive", status="estimado"),
        _row(DONOR, "estimate.c", method="extract", status="derivado"),
        _row(DONOR, "estimate.d", method="manual", status="manual"),
    )
    assert _read(world, "estimate.") == ["estimate.a"]


# ---------------------------------------------------------------- prefixes / scope


def test_each_prefix_only_returns_its_own_kind_even_with_valid_status_of_the_other(world):
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.a", method="extract", status="oficial"),
        _row(DONOR, "estimate.a", method="derive", status="derivado"),
        _row(DONOR, "guidance.x", method="derive", status="derivado"),
        _row(DONOR, "estimate.x", method="extract", status="oficial"),
    )
    assert _read(world, "guidance.") == ["guidance.a"]
    assert _read(world, "estimate.") == ["estimate.a"]


def test_unsupported_prefix_raises(world):
    world.info["tenant_id"] = EMPTY
    with pytest.raises(ValueError):
        shared_public_declared_inputs(world, 1, key_prefix="other.")


def test_without_active_tenant_nothing_is_shared(world):
    _seed(world, DONOR, _row(DONOR, "guidance.a", method="extract", status="oficial"))
    world.info.pop("tenant_id", None)
    assert shared_public_declared_inputs(world, 1, key_prefix="guidance.") == []


def test_the_tenant_never_reads_its_own_rows_as_shared_and_own_rows_block_sharing(world):
    _seed(world, DONOR, _row(DONOR, "guidance.a", method="extract", status="oficial"))
    assert _read(world, "guidance.", as_tenant=DONOR) == []  # el donante no se comparte a si mismo
    _seed(world, EMPTY, _row(EMPTY, "guidance.own", method="manual", status="manual"))
    assert _read(world, "guidance.") == []  # tiene filas propias del prefijo: manda lo propio


def test_own_rows_of_another_prefix_do_not_block_sharing(world):
    _seed(world, DONOR, _row(DONOR, "guidance.a", method="extract", status="oficial"))
    _seed(world, EMPTY, _row(EMPTY, "estimate.own", method="manual", status="manual"))
    assert _read(world, "guidance.") == ["guidance.a"]


def test_rows_of_another_company_are_not_shared(world):
    _seed(world, DONOR, _row(DONOR, "guidance.a", method="extract", status="oficial", company_id=2))
    assert _read(world, "guidance.") == []


def test_superseded_rows_only_with_current_only_false(world):
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.old", method="extract", status="oficial", superseded=True),
        _row(DONOR, "guidance.new", method="extract", status="oficial"),
    )
    assert _read(world, "guidance.") == ["guidance.new"]
    assert sorted(_read(world, "guidance.", current_only=False)) == ["guidance.new", "guidance.old"]


@pytest.mark.parametrize("source_type", ["manual_upload", "own_thesis", "manual", "personal_note", "USER"])
def test_rows_backed_by_a_private_document_are_not_shared(world, source_type):
    world.info["tenant_id"] = DONOR
    doc = Document(company_id=1, title="Privado", source_type=source_type)
    world.add(doc)
    world.commit()
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.priv", method="extract", status="oficial", document_id=doc.id),
        _row(DONOR, "estimate.priv", method="derive", status="derivado", document_id=doc.id),
    )
    assert _read(world, "guidance.") == []
    assert _read(world, "estimate.") == []


def test_rows_backed_by_a_tombstoned_or_public_document(world):
    world.info["tenant_id"] = DONOR
    public = Document(company_id=1, title="8-K", source_type="SEC")
    dead = Document(company_id=1, title="Borrado", source_type="SEC",
                    retention_tombstoned_at=datetime(2026, 4, 1, tzinfo=UTC))
    world.add_all([public, dead])
    world.commit()
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.pub", method="extract", status="oficial", document_id=public.id),
        _row(DONOR, "guidance.dead", method="extract", status="oficial", document_id=dead.id),
    )
    assert _read(world, "guidance.") == ["guidance.pub"]


def test_single_donor_is_chosen_never_a_mix(world):
    _seed(
        world, DONOR,
        _row(DONOR, "guidance.a", method="extract", status="oficial"),
    )
    _seed(
        world, OTHER_DONOR,
        _row(OTHER_DONOR, "guidance.b", method="extract", status="oficial"),
        _row(OTHER_DONOR, "guidance.c", method="extract", status="oficial"),
    )
    assert _read(world, "guidance.") == ["guidance.b", "guidance.c"]  # mas claves distintas gana
