"""XLSX / ZIP-CSV es-ES: cuadre al céntimo, anti-fórmula y límites.

Fixture sintética (sin datos reales): posición USD, efectivo EUR, deuda,
tesis y fiscalidad. Round-trip: se reabre el XLSX con openpyxl y el ZIP se
parsea de vuelta con ``;`` y decimal coma; ambos deben cuadrar con el payload.
"""

import csv
import io
import zipfile
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.services import spreadsheet_export as sx


def _payload() -> dict:
    return {
        "year": 2026,
        "exported_at": "2026-12-12",
        "base_currency": "EUR",
        "positions": [
            {
                "ticker": "=HYPERLINK(\"http://evil\")",
                "quantity": 10,
                "average_cost": 90.005,
                "market_price": 110,
                "market_value_native": 1100.004,
                "cost_basis_native": 900.05,
                "unrealized_pnl_native": 199.95,
                "market_value_base": 1000.005,
                "cost_basis_base": 818.18,
                "unrealized_pnl_base": 181.82,
                "currency": "USD",
                "base_currency": "EUR",
                "as_of": "2026-12-11",
            }
        ],
        "cash_balances": [
            {"currency": "EUR", "balance": 500, "balance_base": 500,
             "fx_rate": 1, "fx_rate_date": None, "source": "manual",
             "as_of": "2026-12-11"},
            {"currency": "USD", "balance": -100, "balance_base": -90.91,
             "fx_rate": 0.9091, "fx_rate_date": "2026-12-11",
             "source": "ibkr", "as_of": "2026-12-11"},
        ],
        "theses": [
            {"ticker": "ACME", "version": 3, "status": "published",
             "rating": "buy", "current_price": 110, "bear_value": 80,
             "base_value": 140, "bull_value": 190, "expected_value": 138.5,
             "scenario_probabilities": {"bear": 0.2, "base": 0.5, "bull": 0.3},
             "hypothesis": "+crecimiento", "invalidation_criteria": ["@margen < 10%"],
             "valuation_basis": {"per_share": True},
             "updated_at": "2026-12-01T10:00:00"}
        ],
        "transactions": [
            {"date": "2026-01-15", "ticker": "ACME", "action": "buy",
             "quantity": 10, "price": 90, "fees": 1, "currency": "USD",
             "external_id": "-123"}
        ],
        "plan_contributions": [
            {"date": "2026-01-01", "kind": "withdrawal", "amount": 300,
             "currency": "EUR", "note": "=SUM(A1:A2)"}
        ],
        "personal_finance_entries": [
            {"id": 1, "kind": "expense", "category": "Alquiler",
             "essential": True, "amount": 800, "currency": "EUR",
             "date": "2026-01-02", "note": ""}
        ],
        "journal_entries": [
            {"id": 1, "company_id": 7, "decision_date": "2026-01-15",
             "decision": "@comprar", "rationale": "  =tesis", "status": "open",
             "price": 90, "created_at": "2026-01-15T09:00:00"}
        ],
        "tax": {
            "summary": {
                "base_currency": "EUR",
                "total_dividends_base": 45.45,
                "total_withholding_base": 6.82,
                "total_realized_gain_base": 181.82,
                "total_blocked_loss_base": 0,
                "net_taxable_base": 227.27,
                "method": "FIFO",
                "fiscal_disclaimer": "Orientativo",
                "incomplete_fx": False,
            },
            "dividends": [
                {"ticker": "ACME", "currency": "USD", "dividends_native": 50,
                 "dividends_base": 45.45, "withholding_native": 7.5,
                 "withholding_base": 6.82}
            ],
            "realized": [
                {"ticker": "ACME", "currency": "USD", "proceeds_native": 1100,
                 "cost_native": 900, "gain_native": 200, "gain_base": 181.82,
                 "blocked_loss_base": 0, "sale_count": 1}
            ],
            "misc": [],
        },
    }


def _sheet_rows(ws):
    return [[cell.value for cell in row] for row in ws.iter_rows()]


def test_xlsx_round_trip_cuadre_y_formulas():
    wb = load_workbook(io.BytesIO(sx.build_xlsx(_payload())))
    assert wb.sheetnames == ["Portada", "Cartera", "Tesis", "Fiscalidad",
                             "Operaciones", "Aportaciones",
                             "Finanzas personales", "Journal"]
    cartera = wb["Cartera"]
    rows = _sheet_rows(cartera)
    # Filas redondeadas HALF_UP al céntimo antes de sumar.
    assert rows[1][9] == 1000.01  # 1000.005 -> 1000.01
    assert rows[2][0] == "Efectivo" and rows[3][0] == "Deuda"
    total = rows[4]
    assert total[0] == "Total"
    assert total[9] == "=SUM(J2:J4)"  # fórmula sobre filas visibles
    expected = Decimal("1000.01") + Decimal("500") + Decimal("-90.91")
    assert sum(Decimal(str(r[9])) for r in rows[1:4]) == expected
    # Peso = valor base / total base, suma 100 %.
    assert sum(r[12] for r in rows[1:4]) == pytest.approx(1.0, abs=1e-5)
    assert cartera.freeze_panes == "A2"
    assert cartera.auto_filter.ref == "A1:O4"
    # Portada: procedencia y fecha.
    portada = {r[0]: r[1] for r in _sheet_rows(wb["Portada"]) if r[0]}
    assert portada["Fecha de exportación"] == "2026-12-12"
    assert "GerarAI" in portada["Procedencia"]
    # Aportaciones distingue retirada; finanzas personales viaja en su hoja.
    aportaciones = _sheet_rows(wb["Aportaciones"])
    assert aportaciones[1][1] == "Retirada"
    finanzas = _sheet_rows(wb["Finanzas personales"])
    assert finanzas[1][:5] == ["2026-01-02", "Gasto", "Alquiler", "Sí", 800]
    # Fiscalidad: totales con fórmula que igualan el resumen.
    fiscal = _sheet_rows(wb["Fiscalidad"])
    formulas = [c for row in fiscal for c in row
                if isinstance(c, str) and c.startswith("=SUM(")]
    assert len(formulas) == 4


def test_xlsx_formula_injection_neutralizada():
    wb = load_workbook(io.BytesIO(sx.build_xlsx(_payload())))
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    assert str(cell.value).startswith("=SUM("), cell.value
    cartera = _sheet_rows(wb["Cartera"])
    assert cartera[1][1].startswith("'=")
    tesis = _sheet_rows(wb["Tesis"])
    assert tesis[1][12].startswith("'+")
    assert tesis[1][13].startswith("'@")
    journal = _sheet_rows(wb["Journal"])
    assert journal[1][1].startswith("'@")
    assert journal[1][2].startswith("'  =")


def test_zip_csv_es_round_trip_mismo_cuadre():
    archive = zipfile.ZipFile(io.BytesIO(sx.build_csv_zip(_payload())))
    assert archive.namelist() == ["Portada.csv", "Cartera.csv", "Tesis.csv",
                                  "Fiscalidad.csv", "Operaciones.csv",
                                  "Aportaciones.csv", "Finanzas personales.csv",
                                  "Journal.csv"]
    raw = archive.read("Cartera.csv")
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM UTF-8
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""),
                           delimiter=";"))
    # Decimal coma, sin separador de miles: parseable de vuelta.
    assert rows[1][9] == "1000,01"
    values = [Decimal(r[9].replace(",", ".")) for r in rows[1:4]]
    assert Decimal(rows[4][9].replace(",", ".")) == sum(values)
    assert rows[1][1].startswith("'=")  # anti-fórmula también en CSV
    aportaciones = list(csv.reader(
        io.StringIO(archive.read("Aportaciones.csv").decode("utf-8-sig"),
                    newline=""), delimiter=";"))
    assert aportaciones[1][1] == "Retirada"
    assert aportaciones[1][4].startswith("'=")


def test_incompleto_es_nd_no_cifra_parcial():
    payload = _payload()
    payload["cash_balances"][1]["balance_base"] = None  # sin FX fresco
    wb = load_workbook(io.BytesIO(sx.build_xlsx(payload)))
    rows = _sheet_rows(wb["Cartera"])
    assert rows[3][9] is None  # N/D, nunca 0
    assert "N/D" in rows[3][14]
    assert rows[4][9] is None  # total N/D, no suma parcial
    assert all(r[12] is None for r in rows[1:4])  # peso N/D
    portada = [str(c) for row in _sheet_rows(wb["Portada"]) for c in row if c]
    assert any("incompleta" in text for text in portada)


def test_fiscal_no_disponible_se_declara():
    payload = _payload()
    payload["tax"] = {"status": "unavailable", "error": "RuntimeError: x"}
    wb = load_workbook(io.BytesIO(sx.build_xlsx(payload)))
    fiscal = [str(c) for row in _sheet_rows(wb["Fiscalidad"]) for c in row if c]
    assert any("No disponible" in text for text in fiscal)


def test_limite_filas_explicito_sin_truncar(monkeypatch):
    monkeypatch.setattr(sx, "MAX_TOTAL_ROWS", 3)
    with pytest.raises(sx.SpreadsheetTooLarge, match="límite"):
        sx.build_xlsx(_payload())


def test_endpoint_xlsx_zip_y_limite_visible(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    from app.api.routes import export as route
    from app.core.database import Base, get_db

    monkeypatch.setattr(route.PortfolioFXService, "portfolio", lambda *a: None)
    monkeypatch.setattr(route.TaxReportService, "compute_report",
                        lambda *a: _payload()["tax"])
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(route.router, prefix="/api/export")

    def isolated_db():
        with Session(engine) as db:
            db.info["tenant_id"] = 1
            yield db

    app.dependency_overrides[get_db] = isolated_db
    client = TestClient(app)
    xlsx = client.get("/api/export/2026?format=xlsx")
    assert xlsx.status_code == 200
    assert "spreadsheetml" in xlsx.headers["content-type"]
    assert load_workbook(io.BytesIO(xlsx.content)).sheetnames[0] == "Portada"
    zipped = client.get("/api/export/2026?format=zip")
    assert zipped.status_code == 200
    assert "Cartera.csv" in zipfile.ZipFile(io.BytesIO(zipped.content)).namelist()
    assert client.get("/api/export/2026?format=exe").status_code == 422
    # Oversize: error visible 413 con el límite, sin fichero parcial.
    monkeypatch.setattr(sx, "MAX_TOTAL_ROWS", 0)
    too_big = client.get("/api/export/2026?format=xlsx")
    assert too_big.status_code == 413
    assert "límite" in too_big.json()["detail"]
    engine.dispose()


def test_payload_corrupto_no_revienta():
    payload = _payload()
    payload["positions"] = [{"ticker": "X", "market_value_base": "no-numero"}]
    payload["tax"] = "basura"
    wb = load_workbook(io.BytesIO(sx.build_xlsx(payload)))
    rows = _sheet_rows(wb["Cartera"])
    assert rows[1][9] is None


@pytest.mark.parametrize("format", ["xlsx", "zip"])
@pytest.mark.parametrize("fiscal_currency, expected_currency", [("EUR", "EUR"), (None, "N/D")])
def test_divisa_fiscal_y_ventana_explicitas_en_fichero(format, fiscal_currency, expected_currency):
    payload = _payload()
    payload["base_currency"] = "USD"
    payload["tax"]["summary"].update(base_currency=fiscal_currency, net_taxable_base=None)
    payload["tax"]["realized"] = [
        {"ticker": "ONE", "wash_sale_rule": "es-irpf-1y", "wash_sale_window_open": True},
        {"ticker": "TWO", "wash_sale_rule": "es-irpf-2m", "wash_sale_window_open": True},
        {"ticker": "OLD", "wash_sale_window_open": True},
        {"ticker": "PENDING", "wash_sale_rule": "es-irpf-2m", "wash_sale_window_open": True,
         "wash_sale_pending_classification": True},
        {"ticker": "ABSENT"},
        {"ticker": "CLOSED", "wash_sale_rule": "es-irpf-2m", "wash_sale_window_open": False},
    ]
    if format == "xlsx":
        book = load_workbook(io.BytesIO(sx.build_xlsx(payload)))
        cover, rows = _sheet_rows(book["Portada"]), _sheet_rows(book["Fiscalidad"])
        zero = 0
    else:
        with zipfile.ZipFile(io.BytesIO(sx.build_csv_zip(payload))) as archive:
            cover, rows = [list(csv.reader(io.StringIO(archive.read(name).decode("utf-8-sig")), delimiter=";"))
                           for name in ("Portada.csv", "Fiscalidad.csv")]
        zero = "0,00"
    assert next(r for r in cover if r and r[0] == "Divisa base")[1] == "USD"
    assert rows[0][1] == f"Divisa base: {expected_currency}"
    assert next(r for r in rows if r and "Dividendos nativo" in r)[3] == f"Dividendos base ({expected_currency})"
    assert next(r for r in rows if r and r[0] == "Base imponible neta (base)")[1] == "N/D"
    assert next(r for r in rows if r and r[0] == "Pérdida bloqueada (base)")[1] == zero
    notes = {r[0]: r[11] for r in rows if len(r) >= 12 and r[0] in
             {"ONE", "TWO", "OLD", "PENDING", "ABSENT", "CLOSED"}}
    assert notes["ONE"] == "Ventana regla un año abierta"
    assert notes["TWO"] == "Ventana regla dos meses abierta"
    assert notes["OLD"] == "Ventana de recompra abierta; plazo: N/D"
    assert notes["PENDING"] == notes["ABSENT"] == "Ventana de recompra: N/D"
    assert notes["CLOSED"] in (None, "")
