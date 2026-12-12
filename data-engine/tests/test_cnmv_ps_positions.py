"""Lector CNMV PS-ES: la ingesta diaria por fin tiene consumidor (tras flag)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Schedule13DGFiling, Tenant
from app.services.cnmv_ps_positions import cnmv_ps_positions
from app.services.ticker_ownership_signals import ownership_fact_lines, ownership_signals


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        tenant = Tenant(external_id="ps-test", name="PS test")
        session.add(tenant)
        session.flush()
        session.info["tenant_id"] = tenant.id
        yield session
    engine.dispose()


def _row(db, *, form="PS-ES", holder="Fondo Ejemplo", pct=6.25, date="2026-12-01",
         accession="cnmvps-1", ticker="SAN"):
    db.add(Schedule13DGFiling(
        accession_number=accession, form=form, issuer_cik="A39000013",
        issuer_ticker=ticker, issuer_name="Banco Ejemplo", holder_name=holder,
        aggregate_shares=None, percent_of_class=pct, filing_date=date,
        holders=[{"holder_name": holder, "pct_direct": pct, "pct_indirect": 0.0,
                  "pct_instruments": 0.0, "pct_total": pct}],
        source_url="https://www.cnmv.es/ejemplo", parser_version="test",
    ))
    db.commit()


def test_flag_apagado_declara_disabled(db, monkeypatch):
    monkeypatch.delenv("CNMV_PS_SURFACE_ENABLED", raising=False)
    _row(db)
    assert cnmv_ps_positions(db, "SAN")["status"] == "disabled"
    # Y la superficie de tesis no cambia: sin clave cnmv_ps.
    assert "cnmv_ps" not in ownership_signals(db, "SAN")


def test_flag_encendido_ultima_por_titular_sin_mezclar_13d(db, monkeypatch):
    monkeypatch.setenv("CNMV_PS_SURFACE_ENABLED", "true")
    _row(db, pct=4.0, date="2026-11-01", accession="cnmvps-old")
    _row(db, pct=6.25, date="2026-12-01", accession="cnmvps-new")
    _row(db, form="SC 13D", holder="Fondo US", pct=7.0, accession="sec-1")
    out = cnmv_ps_positions(db, "SAN")
    assert out["status"] == "ok"
    assert [h["holder_name"] for h in out["holders"]] == ["Fondo Ejemplo"]
    holder = out["holders"][0]
    assert holder["pct_total"] == 6.25
    assert holder["shares"] is None  # N/D, nunca derivado del %
    assert holder["thresholds_crossed"] == [3.0, 5.0]
    lines = ownership_fact_lines(ownership_signals(db, "SAN"))
    assert any("CNMV" in source for _text, source in lines)


def test_sin_filas_es_sin_datos_no_cero(db, monkeypatch):
    monkeypatch.setenv("CNMV_PS_SURFACE_ENABLED", "true")
    out = cnmv_ps_positions(db, "ITX")
    assert out["status"] == "sin_datos"
    assert out["holders"] == []
