"""Tests de los límites defensivos del endpoint sim-vs-real: validación
estricta de filas demo, topes de tamaño y rechazo de campos extra."""

import pytest
from pydantic import ValidationError

from app.api.routes.sim_vs_real import DemoRow, SimVsRealRequest
from app.services.sim_vs_real_service import MAX_ROWS_PER_LOAD


def _row(**kw):
    base = {"status": "filled", "symbol": "ASTS", "side": "buy", "openClose": "open"}
    base.update(kw)
    return base


def test_demo_row_campos_extra_inertes_por_diseno():
    # El wire real trae campos extra; un intento de ámbito ajeno también se
    # ignora: la fila solo puede alimentar la cohorte demo no verificada.
    row = DemoRow(**_row(name="AST", fee=0, createdAt=1, simulated=True, tenant_id=2, userId="x"))
    assert row.symbol == "ASTS"
    assert not hasattr(row, "tenant_id")


def test_demo_row_limites_de_tamano():
    with pytest.raises(ValidationError):
        DemoRow(**_row(symbol="A" * 21))
    with pytest.raises(ValidationError):
        DemoRow(**_row(clientOrderId="x" * 121))
    assert DemoRow(**_row(symbol="A" * 20)).symbol == "A" * 20


def test_request_tope_de_filas():
    with pytest.raises(ValidationError):
        SimVsRealRequest(demo_rows=[_row() for _ in range(MAX_ROWS_PER_LOAD + 1)])
    ok = SimVsRealRequest(demo_rows=[_row() for _ in range(3)])
    assert len(ok.demo_rows) == 3


def test_demo_row_no_finitos_y_wire_fechas():
    with pytest.raises(ValidationError):
        DemoRow(**_row(fillPrice=float("nan")))
    with pytest.raises(ValidationError):
        DemoRow(**_row(quantity=float("inf")))
    # Wire real: epoch ms en número y string ISO son formas aceptadas.
    assert DemoRow(**_row(executedAt=1769900000000)).executedAt == 1769900000000
    assert DemoRow(**_row(executedAt="2026-02-01T10:00:00+00:00")).executedAt.startswith("2026")


def test_endpoint_descarta_filas_malformadas_sin_tumbar_la_peticion():
    from datetime import date, datetime
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes.sim_vs_real import sim_vs_real
    from app.models.entities import Base, Company, Transaction

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.info["tenant_id"] = 1
    company = Company(
        ticker="ASTS", name="ASTS", exchange="X", sector="S", industry="I",
        company_type="operating", valuation_model="standard",
    )
    db.add(company)
    db.flush()
    db.add(Transaction(
        tenant_id=1, company_id=company.id, trade_date=date(2026, 2, 2),
        action="buy", quantity=Decimal("1"), price=Decimal("26"),
        currency="EUR", external_id="ibkr:1",
    ))
    db.flush()

    body = SimVsRealRequest(demo_rows=[
        _row(executedAt=int(datetime(2026, 2, 1, 10, 0).timestamp() * 1000),
             name="AST", fee=0, createdAt=1, simulated=True),  # wire real completo
        _row(fillPrice=float("nan")),          # no finito: descartada
        _row(kind="opcion"),                    # no comparable: descartada
        {"status": "filled"},                   # incompleta: descartada
    ])
    out = sim_vs_real(body, db)
    conteo = out["cohorte_demo_conteo"]
    assert conteo["recibidas"] == 4
    assert conteo["aceptadas"] == 1
    assert conteo["descartadas"] == 3
    assert "no verificada" in conteo["confianza"]
    # El par fechado funciona con el wire ms real.
    cohort = next(c for c in out["cohorts"] if c["cohort"] == "sim_demo_manual")
    assert cohort["paired_ops"] == 1
    assert cohort["pairs"][0]["days_delta"] == 1
    # Exclusiones contadas por motivo.
    motivos = out["exclusiones_por_motivo"]
    assert motivos.get("demo_no_accion") == 1
    assert motivos.get("demo_malformada") >= 1
    assert out["historia_acotada"]["limite_por_carga"] == MAX_ROWS_PER_LOAD
    # Salida JSON finita: nada de NaN/inf en métricas.
    import json
    json.dumps(out, allow_nan=False)
