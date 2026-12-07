"""scripts/blocked_theses_report.py: clasificación de blockers y última versión.

Se prueba con SQLite y dobles simples. El objetivo es que la causa y la acción
no se inventen: salen del `valuation_basis` o se declaran como desconocidas.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    # mutmut exige importar el script por su ruta de paquete (scripts.blocked_theses_report)
    sys.path.insert(0, str(ROOT))

from scripts import blocked_theses_report  # noqa: E402


@pytest.fixture
def script():
    return blocked_theses_report


@pytest.fixture
def explicit_scope_only():
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


@pytest.fixture
def world(script, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        setup.add(Tenant(id=2, external_id="t2", name="t2"))
        setup.add(Tenant(id=3, external_id="t3", name="t3"))
        companies = {}
        for ticker in ("BANK", "FCF", "AUDIT", "DONE", "CONS", "UNK"):
            company = Company(
                ticker=ticker,
                name=f"{ticker} Inc",
                exchange="NASDAQ",
                currency="USD",
                sector="T",
                industry="T",
                company_type="stock",
                valuation_model="dcf",
                special_sources=[],
                special_risks=[],
                factor_tags=[],
            )
            setup.add(company)
            setup.flush()
            companies[ticker] = company.id
        setup.commit()
        ids = dict(companies)
    yield script, engine, ids
    engine.dispose()


def _add(engine, ids, ticker, version, status, rating, basis, tenant_id=2):
    with Session(engine) as db:
        db.add(
            ThesisVersion(
                tenant_id=tenant_id,
                company_id=ids[ticker],
                version=version,
                status=status,
                rating=rating,
                thesis_markdown="# t",
                executive_summary="s",
                valuation_basis=basis,
            )
        )
        db.commit()


def test_classifies_bank_missing_input_and_uses_latest_version(world):
    script, engine, ids = world
    _add(
        engine,
        ids,
        "BANK",
        1,
        "draft",
        "blocked",
        {"valuation_status": "partial", "valuation_publishable": False},
    )
    _add(
        engine,
        ids,
        "BANK",
        2,
        "draft",
        "blocked",
        {
            "valuation_status": "insufficient_data",
            "valuation_publishable": False,
            "insufficient_signature": {
                "missing_inputs": ["tangible_book_value"],
                "reason": "bank needs tangible book",
            },
        },
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "BANK")
    assert item["version"] == 2
    assert "falta tangible_book_value" in item["causes"]
    assert any("derivar book/tangible book" in action for action in item["actions"])


def test_classifies_fcf_audit_consensus_and_unknown(world):
    script, engine, ids = world
    _add(
        engine,
        ids,
        "FCF",
        1,
        "insufficient_data",
        "insufficient_data",
        {"insufficient_signature": {"missing_inputs": ["normalized_fcf_or_fcf_margin"]}},
    )
    _add(engine, ids, "AUDIT", 1, "draft_failed_audit", "blocked", {})
    _add(engine, ids, "DONE", 1, "published", "attractive", {})
    _add(
        engine,
        ids,
        "CONS",
        1,
        "draft",
        "blocked",
        {"consensus_check": {"status": "revisar", "gap_pct": -0.436, "outside_target_range": True}},
    )
    _add(engine, ids, "UNK", 1, "draft", "neutral", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    by_ticker = {row["ticker"]: row for row in report["items"]}
    assert set(by_ticker) == {"FCF", "AUDIT", "CONS", "UNK"}
    assert any("normalized_fcf_or_fcf_margin" in cause for cause in by_ticker["FCF"]["causes"])
    assert any("auditoría" in cause for cause in by_ticker["AUDIT"]["causes"])
    assert any("consenso fuera de rango" in cause for cause in by_ticker["CONS"]["causes"])
    assert by_ticker["UNK"]["causes"] == ["sin valoración persistida (generación incompleta)"]
    assert report["total"] == 4
    assert report["by_status"]["draft"] == 2


def test_ticker_and_limit_filters(world):
    script, engine, ids = world
    for ticker in ("BANK", "FCF", "AUDIT"):
        _add(engine, ids, ticker, 1, "draft", "blocked", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2, tickers={"BANK", "FCF"})
        limited = script.build_report(db, tenant_id=2, limit=1)
    assert [row["ticker"] for row in report["items"]] == ["BANK", "FCF"]
    assert len(limited["items"]) == 1


def test_regenerated_and_published_company_is_not_reported_as_blocked(world):
    script, engine, ids = world
    _add(engine, ids, "BANK", 1, "draft", "blocked", {"valuation_status": "partial"})
    _add(engine, ids, "BANK", 2, "published", "attractive", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    assert [row["ticker"] for row in report["items"]] == []
    assert report["total"] == 0


def test_latest_version_wins_in_both_directions(world):
    script, engine, ids = world
    _add(engine, ids, "FCF", 1, "published", "attractive", {})
    _add(engine, ids, "FCF", 2, "draft", "blocked", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    assert [(row["ticker"], row["version"], row["status"]) for row in report["items"]] == [
        ("FCF", 2, "draft")
    ]


def test_status_filter_applies_after_picking_latest(world):
    script, engine, ids = world
    _add(engine, ids, "UNK", 1, "draft", "neutral", {})
    _add(engine, ids, "UNK", 2, "insufficient_data", "insufficient_data", {})
    with Session(engine) as db:
        only_draft = script.build_report(db, tenant_id=2, statuses=("draft",))
        only_insufficient = script.build_report(db, tenant_id=2, statuses=("insufficient_data",))
    assert only_draft["items"] == []
    assert [row["version"] for row in only_insufficient["items"]] == [2]


def test_other_tenant_versions_never_leak_into_report(world):
    script, engine, ids = world
    _add(engine, ids, "BANK", 1, "draft", "blocked", {}, tenant_id=2)
    # El tenant 3 tiene una v2 publicada de la misma empresa: no debe tapar la v1 del tenant 2.
    _add(engine, ids, "BANK", 2, "published", "attractive", {}, tenant_id=3)
    _add(engine, ids, "FCF", 5, "draft", "blocked", {}, tenant_id=3)
    with Session(engine) as db:
        report2 = script.build_report(db, tenant_id=2)
        report3 = script.build_report(db, tenant_id=3)
    assert [(row["ticker"], row["version"]) for row in report2["items"]] == [("BANK", 1)]
    assert [(row["ticker"], row["version"]) for row in report3["items"]] == [("FCF", 5)]


def _drivers_basis(blocking, block_publication=False, reason=None):
    return {
        "valuation_status": "partial",
        "valuation_publishable": False,
        "value_drivers": {
            "publishable": True,
            "block_publication": block_publication,
            "reason": reason,
            "blocking": blocking,
        },
    }


def test_missing_inputs_conserva_los_valores_exactos(script):
    """str(item) -> str(None) no puede pasar: la lista conserva cada nombre."""
    basis = {"insufficient_signature": {"missing_inputs": ["shares_diluted", "net_debt", "  "]}}
    assert script._missing_inputs(basis) == ["shares_diluted", "net_debt"]


def test_drivers_advisory_fallback_nombre_item_plano_y_dedup(script):
    """Sin driver_key cae al name; un item no dict usa su texto; sin duplicados."""
    drivers = {
        "block_publication": False,
        "blocking": [
            {"name": "Sin flujo de caja"},
            "driver-plano",
            {"driver_key": "repetido"},
            {"driver_key": "repetido"},
        ],
    }
    assert script._drivers_advisory({"value_drivers": drivers}) == [
        "Sin flujo de caja",
        "driver-plano",
        "repetido",
    ]


def test_action_for_prefijos_y_texto_exacto(script):
    assert (
        script._action_for("fx_rate:EURUSD")
        == "ingerir el tipo de cambio del par (llega con la ingesta FX/ECB)"
    )
    assert (
        script._action_for("segment_energy_operating_metric")
        == "ingerir la métrica operativa del segmento con fuente"
    )
    assert (
        script._action_for("segment_energy_valuation_multiple")
        == "aportar el múltiplo de valoración del segmento con fuente"
    )
    assert script._action_for("segment_energy_pe_ratio") is None
    assert script._action_for("otro_operating_metric") is None
    assert script._action_for("clave_sin_mapear") is None


def test_action_for_bordes_de_prefijo_exactos(script):
    """Mutantes de A2: 'fx_rate' sin dos puntos, '_operating_metric' recortado
    a 'metric' y startswith('segment_') eliminado en la rama de multiplo."""
    assert script._action_for("fx_rate") is None
    assert script._action_for("fx_rateEURUSD") is None
    assert script._action_for("segment_energy_metric") is None
    assert script._action_for("otro_valuation_multiple") is None


def test_drivers_advisory_incluye_blocker_sin_duplicar(script):
    basis = {
        "value_drivers": {
            "blocking": [{"driver_key": "margen"}],
            "blocker": "Impulsores materiales sin tratar",
        }
    }
    assert script._drivers_advisory(basis) == ["margen", "Impulsores materiales sin tratar"]
    basis_dup = {"value_drivers": {"blocking": [{"driver_key": "margen"}], "blocker": "margen"}}
    assert script._drivers_advisory(basis_dup) == ["margen"]


def test_driver_blocks_son_dicts_y_advisory_nunca_causa(world):
    """value_drivers.blocking lleva DICTS DriverBlock {driver_key, name, status,
    why}: str(dict) daba la causa basura «falta {'driver_key': ...}». El gate de
    drivers es advisory (thesis_service persiste block_publication=False): no son
    causa de bloqueo ni missing_input; se reportan aparte, por driver_key."""
    script, engine, ids = world
    _add(
        engine,
        ids,
        "BANK",
        1,
        "draft",
        "blocked",
        _drivers_basis(
            [
                {
                    "driver_key": "tangible_book_value",
                    "name": "Valor contable tangible",
                    "status": "untreated",
                    "why": "sin tratamiento en la corrida",
                }
            ]
        ),
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "BANK")
    assert not any(cause.startswith("falta {") for cause in item["causes"])
    assert item["missing_inputs"] == []
    assert item["drivers_advisory"] == ["tangible_book_value"]


def test_block_publication_true_tampoco_es_causa(world):
    """La causa «drivers: ...» era codigo muerto (block_publication se fuerza a
    False al persistir). Aunque llegara True, los drivers no bloquean: advisory."""
    script, engine, ids = world
    _add(
        engine,
        ids,
        "BANK",
        1,
        "draft",
        "blocked",
        _drivers_basis(
            [{"driver_key": "roe", "name": "ROE", "status": "untreated", "why": "x"}],
            block_publication=True,
            reason="impulsor material sin tratar",
        ),
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "BANK")
    assert not any(cause.startswith("drivers:") for cause in item["causes"])
    assert item["drivers_advisory"] == ["roe"]


def test_vocabulario_actual_de_motores_tiene_accion_mapeada(script):
    """Los nombres que emiten los motores HOY (medidos en prod 7-dic-2026) deben
    tener accion recomendada: compuestos de sector_specific/ddm_fcfe, la familia
    FCF, SOTP, commodity y los pares fx_rate:*."""
    from types import SimpleNamespace

    for missing in (
        "positive_cap_rate_and_shares",
        "cost_of_equity_above_book_value_growth",
        "valid_shares_and_cost_of_equity_spread",
        "cost_of_equity_source",
        "non_negative_fcf_margin",
        "positive_midcycle_fcf_margin",
        "free_cash_flow_or_fcf_margin",
        "net_operating_income",
        "holding_company_discount",
        "cash_cost_per_unit",
        "commodity_earnings_multiple",
        "effective_tax_rate",
        "production_volume_or_sales_volume",
        "realized_or_spot_commodity_price",
        "single_reporting_currency",
        "fx_rate:JPY/EUR",
        "segment_vehiculos_operating_metric",
        "segment_vehiculos_valuation_multiple",
    ):
        thesis = SimpleNamespace(
            valuation_basis={
                "valuation_status": "insufficient_data",
                "insufficient_signature": {"missing_inputs": [missing]},
            },
            status="insufficient_data",
            rating="insufficient_data",
        )
        details = script.classify(thesis)
        assert details["actions"], f"{missing} sin accion recomendada"


def test_quema_de_caja_es_veredicto_propio_no_hueco_de_datos(world):
    """Una tesis quema_de_caja entra en el informe (no esta publicada) pero se
    clasifica como veredicto del motor con dato reportado: NUNCA como "falta
    non_negative_fcf_margin" ni "valoracion no publicable", y sin accion de
    datos (regenerar a ciegas no cambia un FCF reportado)."""
    script, engine, ids = world
    _add(
        engine,
        ids,
        "DONE",
        1,
        "quema_de_caja",
        "avoid",
        {
            "valuation_status": "quema_de_caja",
            "valuation_publishable": False,
            "insufficient_signature": {"missing_inputs": ["non_negative_fcf_margin"]},
        },
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "DONE")
    assert item["status"] == "quema_de_caja"
    assert item["causes"] == ["quema de caja: veredicto del motor con FCF reportado negativo"]
    assert not any(cause.startswith("falta ") for cause in item["causes"])
    assert not any("no publicable" in cause for cause in item["causes"])
    assert item["actions"] == [
        "sin acción de datos: veredicto con FCF reportado; solo cambia con facts nuevos"
    ]
    assert report["by_status"]["quema_de_caja"] == 1


def test_quema_de_caja_en_basis_de_un_draft_tambien_es_veredicto(world):
    """El veredicto puede vivir solo en valuation_basis (versiones anteriores
    al estado propio): un draft cuya valoracion es quema_de_caja se clasifica
    igual, no como generacion incompleta."""
    script, engine, ids = world
    _add(
        engine,
        ids,
        "DONE",
        1,
        "draft",
        "avoid",
        {"valuation_status": "quema_de_caja", "valuation_publishable": False},
    )
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    item = next(row for row in report["items"] if row["ticker"] == "DONE")
    assert item["causes"] == ["quema de caja: veredicto del motor con FCF reportado negativo"]
    assert "sin valoración persistida (generación incompleta)" not in item["causes"]


def test_quema_de_caja_entra_en_los_estados_por_defecto(world):
    """BLOCKED_STATUSES incluye quema_de_caja: una tesis con veredicto no
    publicada no desaparece del informe por silencio."""
    script, engine, ids = world
    assert "quema_de_caja" in script.BLOCKED_STATUSES
    _add(engine, ids, "DONE", 1, "quema_de_caja", "avoid", {"valuation_status": "quema_de_caja"})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    assert [row["ticker"] for row in report["items"]] == ["DONE"]


def test_quema_de_caja_solo_status_sin_basis(world):
    """Veredicto por status puro: sin valuation_basis (None y {}) la tesis
    quema_de_caja se clasifica como veredicto propio igualmente; no cae en
    «sin valoracion persistida» ni en causas de hueco."""
    script, engine, ids = world
    _add(engine, ids, "DONE", 1, "quema_de_caja", "avoid", None)
    _add(engine, ids, "UNK", 1, "quema_de_caja", "avoid", {})
    with Session(engine) as db:
        report = script.build_report(db, tenant_id=2)
    for ticker in ("DONE", "UNK"):
        item = next(row for row in report["items"] if row["ticker"] == ticker)
        assert item["causes"] == ["quema de caja: veredicto del motor con FCF reportado negativo"], ticker
        assert item["actions"] == [
            "sin acción de datos: veredicto con FCF reportado; solo cambia con facts nuevos"
        ], ticker
