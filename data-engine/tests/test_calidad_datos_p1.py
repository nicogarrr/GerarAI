"""P1 calidad de datos: ISIN canonico, discrepancias, antiguedad, procedencia.

Contrato: un ISIN no canonico nunca se guarda como identidad; una
identidad conocida que otro proveedor contradice no se sobrescribe en
silencio (se reporta con la procedencia de ambos lados); un snapshot mas
antiguo no pisa uno mas nuevo; y la cobertura por antiguedad no marca
fresco un fetched_at futuro ni esconde la vejez tras "partial".
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, InstrumentReference
from app.services.instrument_reference import get_by_isin, normalize_row, upsert_rows
from app.services.isin import canonical_isin, is_valid_isin
from app.services.provenance import Coverage, coverage_for_age

AS_OF = date(2026, 12, 1)
SAN_ISIN = "ES0113900J37"
AAPL_ISIN = "US0378331005"
MSFT_ISIN = "US5949181045"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def _row(db, ticker):
    return db.scalar(
        select(InstrumentReference).where(
            InstrumentReference.ticker_normalized == ticker
        )
    )


# ---- ISIN canonico -------------------------------------------------------


@pytest.mark.parametrize("isin", [SAN_ISIN, AAPL_ISIN, MSFT_ISIN, "NL0011872650"])
def test_isin_canonico_valido(isin):
    assert is_valid_isin(isin)
    assert canonical_isin(isin) == isin
    # Solo presentacion: caja y espacios se normalizan, digitos no se tocan.
    assert canonical_isin(f" {isin.lower()} ") == isin


@pytest.mark.parametrize(
    "isin",
    [
        "US001",            # truncado: antes se guardaba como identidad
        "ES0113900J38",     # digito de control cambiado
        "US0000000001",     # checksum invalido (fixture FAKEOLD)
        "ABBBBBBBBBBB",     # 12 caracteres pero no es un ISIN
        "SAN.MC",
        "",
        None,
        123,
    ],
)
def test_isin_no_canonico_es_desconocido(isin):
    assert canonical_isin(isin) is None
    assert not is_valid_isin(isin)


def test_normalize_row_descarta_isin_invalido_pero_conserva_la_fila():
    row = normalize_row(
        {"symbol": "ACME", "name": "Acme", "isin": "US001"}, as_of=AS_OF
    )
    assert row is not None
    assert row["ticker_normalized"] == "ACME"
    assert row["isin"] is None
    ok = normalize_row(
        {"symbol": "SAN.MC", "isin": SAN_ISIN.lower()}, as_of=AS_OF
    )
    assert ok["isin"] == SAN_ISIN


def test_get_by_isin_solo_canonico(db):
    upsert_rows(
        db,
        [
            normalize_row({"symbol": "SAN.MC", "isin": SAN_ISIN}, as_of=AS_OF),
            normalize_row({"symbol": "SAN", "isin": SAN_ISIN}, as_of=AS_OF),
        ],
        commit=True,
    )
    assert {r.ticker_normalized for r in get_by_isin(db, SAN_ISIN.lower())} == {
        "SAN.MC",
        "SAN",
    }
    assert get_by_isin(db, "US001") == []
    assert get_by_isin(db, MSFT_ISIN) == []


# ---- Discrepancias entre proveedores -------------------------------------


def test_identidad_discrepante_no_sobrescribe_y_se_reporta(db):
    upsert_rows(
        db,
        [normalize_row(
            {"symbol": "ACME", "name": "Acme", "isin": AAPL_ISIN,
             "figi": "BBG000ACME01", "sector": "Tech"},
            as_of=AS_OF, source="financedatabase",
        )],
        commit=True,
    )
    result = upsert_rows(
        db,
        [normalize_row(
            {"symbol": "ACME", "name": "Acme Corp", "isin": MSFT_ISIN,
             "figi": "BBG000ACME01", "sector": "Software"},
            as_of=date(2026, 12, 10), source="otro_proveedor",
        )],
        commit=True,
    )
    row = _row(db, "ACME")
    # La identidad canonica guardada manda; lo demas si se actualiza.
    assert row.isin == AAPL_ISIN
    assert row.name == "Acme Corp" and row.sector == "Software"
    # La procedencia guardada sigue siendo la de la identidad canonica.
    assert row.source == "financedatabase" and row.as_of == AS_OF
    assert result["updated"] == 1
    assert result["discrepancies"] == [
        {
            "ticker": "ACME",
            "kind": "identidad_discrepante",
            "field": "isin",
            "existing": AAPL_ISIN,
            "incoming": MSFT_ISIN,
            "existing_source": "financedatabase",
            "incoming_source": "otro_proveedor",
            "existing_as_of": "2026-12-01",
            "incoming_as_of": "2026-12-10",
        }
    ]


def test_identidad_nueva_si_rellena_el_hueco(db):
    upsert_rows(
        db,
        [normalize_row({"symbol": "ACME", "name": "Acme"}, as_of=AS_OF)],
        commit=True,
    )
    result = upsert_rows(
        db,
        [normalize_row(
            {"symbol": "ACME", "isin": AAPL_ISIN},
            as_of=date(2026, 12, 10), source="openfigi",
        )],
        commit=True,
    )
    assert _row(db, "ACME").isin == AAPL_ISIN
    assert result["discrepancies"] == []


def test_isin_invalido_en_payload_directo_no_se_guarda(db):
    # Payload que salta normalize_row: la frontera de escritura tambien valida.
    result = upsert_rows(
        db,
        [{"ticker_normalized": "ACME", "isin": "US001", "name": "Acme",
          "as_of": AS_OF, "source": "fixture"}],
        commit=True,
    )
    assert _row(db, "ACME").isin is None
    assert [d["kind"] for d in result["discrepancies"]] == ["isin_no_canonico"]
    assert result["discrepancies"][0]["incoming"] == "US001"


# ---- Antiguedad ----------------------------------------------------------


def test_snapshot_antiguo_no_pisa_al_nuevo(db):
    upsert_rows(
        db,
        [normalize_row(
            {"symbol": "ACME", "name": "Acme Nueva", "sector": "Software"},
            as_of=date(2026, 12, 10), source="financedatabase",
        )],
        commit=True,
    )
    result = upsert_rows(
        db,
        [normalize_row(
            {"symbol": "ACME", "name": "Acme Vieja", "sector": "Tech"},
            as_of=AS_OF, source="financedatabase",
        )],
        commit=True,
    )
    row = _row(db, "ACME")
    assert row.name == "Acme Nueva" and row.sector == "Software"
    assert result["updated"] == 0 and result["skipped_stale"] == 1
    assert [d["kind"] for d in result["discrepancies"]] == ["snapshot_antiguo"]
    assert result["discrepancies"][0]["existing_as_of"] == "2026-12-10"
    assert result["discrepancies"][0]["incoming_as_of"] == "2026-12-01"


def test_coverage_antiguedad_honesta():
    now = datetime.now(UTC)
    # Naive (convencion BD) se lee como UTC, no revienta.
    assert coverage_for_age("yahoo_finance", now.replace(tzinfo=None)) == Coverage.OK
    # fetched_at futuro mas alla del skew: procedencia no fiable, no fresco.
    assert coverage_for_age("yahoo_finance", now + timedelta(hours=2)) == Coverage.STALE
    assert coverage_for_age("yahoo_finance", now + timedelta(minutes=2)) == Coverage.OK
    # Parcial y viejo: la antiguedad no se esconde tras "partial".
    assert (
        coverage_for_age("yahoo_finance", now - timedelta(hours=2), partial=True)
        == Coverage.STALE
    )
    assert coverage_for_age("yahoo_finance", now, partial=True) == Coverage.PARTIAL
    assert coverage_for_age("yahoo_finance", now, empty=True) == Coverage.UNAVAILABLE
