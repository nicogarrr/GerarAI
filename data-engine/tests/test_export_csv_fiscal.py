"""El CSV plano de /export no omite la fiscalidad en silencio.

JSON/XLSX/ZIP llevan el bloque tax; el CSV de 8 columnas lo perdía entero
y la UI ofrecía los formatos como equivalentes (cableado total, equipo 4).
"""

import asyncio
import csv
import io

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.export import export_year
from app.core.database import Base
from app.models import Portfolio, TaxReport


def _rows(db):
    async def collect(response):
        return b"".join(
            [c if isinstance(c, bytes) else c.encode() async for c in response.body_iterator]
        )

    text = asyncio.run(collect(export_year(2026, format="csv", db=db))).decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))


def test_csv_lleva_resumen_dividendos_y_realizadas():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(TaxReport(
            fiscal_year=2026,
            summary={"total_dividends_base": 100.0, "net_taxable_base": None,
                     "method": "FIFO"},
            dividends=[{"ticker": "SAN", "currency": "EUR",
                        "dividends_base": 100.0, "withholding_base": 19.0,
                        "dividends_native": 100.0, "withholding_native": 19.0}],
            realized=[{"ticker": "ITX", "currency": "EUR", "gain_base": 50.0,
                       "blocked_loss_base": None, "proceeds_native": 500.0,
                       "cost_native": 450.0}],
            misc={},
        ))
        db.commit()
        rows = _rows(db)
    assert all(len(r) == 8 for r in rows)
    summary = {r[3]: r[4] for r in rows if r[0] == "tax_summary"}
    assert summary["total_dividends_base"] == "100.0"
    assert summary["net_taxable_base"] == "N/D"  # nunca 0 inventado
    assert summary["method"] == "FIFO"
    dividend = [r for r in rows if r[0] == "tax_dividend"]
    assert dividend and dividend[0][2] == "SAN" and dividend[0][3] == "100.0"
    realized = [r for r in rows if r[0] == "tax_realized"]
    assert realized and realized[0][2] == "ITX" and realized[0][4] == "N/D"


def test_csv_sin_informe_declara_estado_no_silencio(monkeypatch):
    # Sin TaxReport guardado, compute_report puede fallar: el CSV debe
    # llevar la fila tax_status unavailable, no omitir el bloque.
    from app.services import tax_report_service

    def boom(self, db, year):
        raise RuntimeError("sin datos")

    monkeypatch.setattr(tax_report_service.TaxReportService, "compute_report", boom)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        rows = _rows(db)
    status = [r for r in rows if r[0] == "tax_status"]
    assert status and status[0][3] == "unavailable"


def test_csv_divisa_fiscal_no_hereda_base_de_cartera():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Portfolio(name="Prueba", base_currency="USD", is_default=True))
        # El informe anterior no declara divisa en su JSON, pero sí en la columna.
        db.add(TaxReport(fiscal_year=2026, base_currency="EUR", summary={
            "total_dividends_base": 120.0, "total_withholding_base": 0.0,
            "net_taxable_base": None,
        }, dividends=[{"ticker": "FIX", "currency": "USD", "dividends_base": 120.0,
                       "dividends_native": 130.0}], realized=[], misc=[]))
        db.commit()
        rows = _rows(db)
    summary = {r[3]: r for r in rows if r[0] == "tax_summary"}
    assert summary["base_currency"][4] == "EUR"
    assert summary["total_dividends_base"][4:6] == ["120.0", "EUR"]
    assert summary["total_withholding_base"][4:6] == ["0.0", "EUR"]
    assert summary["net_taxable_base"][4:6] == ["N/D", "EUR"]
    assert next(r for r in rows if r[0] == "tax_dividend")[5:7] == ["USD", "130.0"]
    assert all(len(r) == 8 for r in rows)
