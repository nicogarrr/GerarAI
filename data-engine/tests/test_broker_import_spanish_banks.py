"""Importadores banca española: Indexa/Finizens, ING, Renta 4 Norma 43, Self Bank.

Fixtures SINTÉTICOS anonimizados construidos desde los formatos públicos
documentados en ``spanish_banks`` (ninguno es un extracto real): cuadran al
céntimo por construcción y prueban el listón — vista previa con
conciliación, excepciones visibles, ISIN no registrado que no tumba el
lote, atomicidad ante fallo a mitad y reimportación no-op. La acreditación
contra extracto real anonimizado por entidad sigue pendiente.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Position, Tenant, Transaction
from app.services.transaction_import_service import TransactionImportService


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    monkeypatch.setattr("app.core.cache._redis_client", lambda: None)


def _session():
    engine = create_engine(
        "sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(Tenant(external_id="t-es", name="t", metadata_={}))
        s.commit()
    s = factory()
    s.info["tenant_id"] = "t-es"
    return s


# Indexa: concepto en la 5ª columna y «Código ISIN» constan en guías
# públicas; el resto de cabeceras es la lectura tolerante por sinónimos.
INDEXA_CSV = (
    "Fecha;Fondo;Código ISIN;Participaciones;Concepto;Precio;Importe\n"
    "03/01/2025;Fondo Mundo Sintetico;IE00B4L5Y983;10,500000;SUSCRIPCIÓN;100,00;-1.050,00\n"
    "04/02/2025;Fondo Mundo Sintetico;IE00B4L5Y983;2,500000;REEMBOLSO;110,00;275,00\n"
    "05/03/2025;Fondo Bonos Sintetico;IE00BDBRDM35;4,000000;SUSCRIPCIÓN POR TRASPASO;50,00;-200,00\n"
    # Importe que no cuadra con participaciones x precio: no entra.
    "06/03/2025;Fondo Mundo Sintetico;IE00B4L5Y983;1,000000;SUSCRIPCIÓN;100,00;-500,00\n"
    # Tipo no soportado: aviso agrupado, no silencio.
    "07/03/2025;Fondo Mundo Sintetico;IE00B4L5Y983;0,000000;AJUSTE INTERNO;0,00;0,00\n"
).encode()


def test_indexa_preview_reconciles_positions_and_cash_to_the_cent():
    res = TransactionImportService().preview_import(INDEXA_CSV, "transacciones.csv")
    assert res.detected_columns == {"broker": "indexa_finizens_transacciones"}
    assert res.success and res.valid_rows_count == 3 and res.invalid_rows_count == 0
    rec = res.reconciliation
    assert rec is not None and rec.legs == 3 and rec.rows_without_leg == 2
    assert {(p.ticker, p.quantity_delta) for p in rec.positions} == {
        ("IE00B4L5Y983", 8.0), ("IE00BDBRDM35", 4.0),
    }
    # Caja de las patas: -1050 + 275 - 200, al céntimo contra los importes.
    assert [(c.currency, c.amount) for c in rec.cash] == [("EUR", -975.0)]
    messages = " | ".join(w.message for w in res.warnings)
    assert "no cuadra con participaciones x precio" in messages
    assert "AJUSTE INTERNO" in messages
    assert "coste fiscal de origen NO se traslada" in messages
    assert {i.notes for i in res.preview_items} == {"Indexa/Finizens"}


def test_indexa_commit_registers_unknown_isin_and_reimport_is_noop():
    svc = TransactionImportService()
    res = svc.preview_import(INDEXA_CSV, "transacciones.csv")
    s = _session()
    first = svc.commit_import(s, res.preview_items, source_filename="transacciones.csv")
    assert first["imported_count"] == 3 and first["duplicates_skipped"] == 0
    quantities = sorted(float(p.quantity) for p in s.scalars(select(Position)))
    assert quantities == [4.0, 8.0]
    second = svc.commit_import(s, res.preview_items, source_filename="transacciones.csv")
    assert second["imported_count"] == 0 and second["duplicates_skipped"] == 3
    assert s.scalar(select(func.count(Transaction.id))) == 3


def test_indexa_oversell_mid_batch_rolls_back_everything():
    svc = TransactionImportService()
    content = (
        "Fecha;Fondo;Código ISIN;Participaciones;Concepto;Precio;Importe\n"
        "03/01/2025;Fondo Sintetico;IE00B4L5Y983;5,000000;SUSCRIPCIÓN;100,00;-500,00\n"
        "04/01/2025;Fondo Sintetico;IE00B4L5Y983;9,000000;REEMBOLSO;100,00;900,00\n"
    ).encode()
    res = svc.preview_import(content, "transacciones.csv")
    s = _session()
    with pytest.raises(ValueError, match="sobreventa"):
        svc.commit_import(s, res.preview_items, source_filename="transacciones.csv")
    # Atomicidad: ni la primera pata queda guardada.
    assert s.scalar(select(func.count(Transaction.id))) == 0


# ING: filas previas de cuenta + tabla documentada; saldo descendente.
ING_CSV = (
    "Cuenta sintetica anonima;;;\n"
    "Titular sintetico;;;\n"
    "F. VALOR;CATEGORÍA;SUBCATEGORÍA;DESCRIPCIÓN;COMENTARIO;IMPORTE (€);SALDO (€)\n"
    "05/03/2025;Inversión;Dividendos;Dividendo sintetico;;25,50;1.275,50\n"
    "04/03/2025;Otros gastos;Transferencias;Transferencia emitida sintetica;;-100,00;1.250,00\n"
    "03/03/2025;Otros ingresos;Ingresos;Transferencia recibida sintetica;;350,00;1.350,00\n"
    "02/03/2025;Hogar;Recibos;Recibo sintetico;;-50,00;1.000,00\n"
).encode()


def _anchors(res):
    rec = res.reconciliation
    assert rec is not None and rec.cash_is_statement_balance is False
    return [(s.currency, s.amount, s.as_of, s.source) for s in rec.statement_cash]


def test_ing_cash_statement_balance_chain_reconciles_and_dividend_is_visible():
    res = TransactionImportService().preview_import(ING_CSV, "movimientos.csv")
    assert res.detected_columns == {"broker": "ing_movimientos"}
    assert res.success and res.valid_rows_count == 0 and res.total_rows == 4
    messages = [w.message for w in res.warnings]
    # Inicial 1050 + (25,50 -100 +350 -50) = 1275,50 al céntimo.
    assert any("cuadra al centimo" in m and "1.275,50" not in m and "1275.50" in m
               for m in messages)
    assert any("Dividendo sintetico" in m and "no trae ISIN" in m for m in messages)
    assert any("movimiento de efectivo" in m for m in messages)
    # Ancla de cuadre estructurada (la UI la pinta): saldo final del
    # extracto, fechado en el movimiento mas reciente, no la caja de patas.
    assert _anchors(res) == [("EUR", 1275.50, "2025-03-05", "ing_movimientos_saldo_final")]


def test_ing_broken_balance_chain_is_an_error_with_the_difference():
    broken = ING_CSV.replace(b"1.250,00", b"1.240,00")
    res = TransactionImportService().preview_import(broken, "movimientos.csv")
    assert not res.success
    assert any("cadena de saldos no cuadra" in e.message for e in res.errors)
    # La ruptura es visible Y el saldo declarado sigue como ancla.
    assert _anchors(res) == [("EUR", 1275.50, "2025-03-05", "ing_movimientos_saldo_final")]


def _n43_record(code: str, fields: dict[int, str]) -> str:
    chars = [" "] * 80
    chars[0:2] = list(code)
    for start, value in fields.items():  # start: posición 1-based
        chars[start - 1:start - 1 + len(value)] = list(value)
    return "".join(chars).rstrip()


def _norma43(final_balance_cents: int = 127550) -> bytes:
    lines = [
        # 11: entidad/oficina/cuenta sintéticas, saldo inicial acreedor 1050,00
        _n43_record("11", {3: "9999", 7: "0001", 11: "0000000001",
                           21: "250302", 27: "250305", 33: "2",
                           34: f"{105000:014d}", 48: "978", 51: "CLIENTE SINTETICO"}),
        _n43_record("22", {11: "250302", 17: "250302", 23: "03", 28: "1",
                           29: f"{5000:014d}"}),
        _n43_record("23", {3: "01", 5: "RECIBO SINTETICO"}),
        _n43_record("22", {11: "250303", 17: "250303", 23: "04", 28: "2",
                           29: f"{35000:014d}"}),
        _n43_record("23", {3: "01", 5: "TRANSFERENCIA RECIBIDA SINTETICA"}),
        _n43_record("22", {11: "250304", 17: "250304", 23: "04", 28: "1",
                           29: f"{10000:014d}"}),
        _n43_record("23", {3: "01", 5: "TRANSFERENCIA EMITIDA SINTETICA"}),
        _n43_record("22", {11: "250305", 17: "250305", 23: "11", 28: "2",
                           29: f"{2550:014d}"}),
        _n43_record("23", {3: "01", 5: "DIVIDENDO SINTETICO"}),
        # 33: 2 apuntes debe 150,00; 2 haber 375,50; saldo final acreedor
        _n43_record("33", {3: "9999", 7: "0001", 11: "0000000001",
                           21: "00002", 26: f"{15000:014d}",
                           40: "00002", 45: f"{37550:014d}",
                           59: "2", 60: f"{final_balance_cents:014d}", 74: "978"}),
        _n43_record("88", {3: "999999999999999999", 21: "0000000010"}),
    ]
    return ("\n".join(lines) + "\n").encode()


def test_renta4_norma43_reconciles_to_the_cent_and_dividend_is_visible():
    res = TransactionImportService().preview_import(_norma43(), "movimientos.txt")
    assert res.detected_columns == {"broker": "norma43_movimientos"}
    assert res.success and res.valid_rows_count == 0 and res.total_rows == 4
    messages = [w.message for w in res.warnings]
    assert any("cuadra al centimo" in m and "1275.50" in m for m in messages)
    assert any("DIVIDENDO SINTETICO" in m and "no trae ISIN" in m for m in messages)
    # Sin número de cuenta en los avisos.
    assert not any("0000000001" in m for m in messages)
    # Ancla por cuenta: saldo final del registro 33, fecha del ultimo
    # movimiento (el 33 no trae fecha).
    assert _anchors(res) == [("EUR", 1275.50, "2025-03-05", "norma43_saldo_final")]


def test_norma43_wrong_final_balance_is_an_error():
    res = TransactionImportService().preview_import(
        _norma43(final_balance_cents=127551), "movimientos.txt")
    assert not res.success
    assert any("no cuadra al centimo" in e.message and "diferencia -0.01" in e.message
               for e in res.errors)
    # El saldo declarado (erroneo) se expone como ancla junto al error.
    assert _anchors(res) == [("EUR", 1275.51, "2025-03-05", "norma43_saldo_final")]


def test_self_bank_tolerant_cash_headers_and_fund_headers():
    # Self Bank no publica formato máquina: lectura tolerante por cabeceras.
    cash = (
        "Fecha;Concepto;Importe;Saldo\n"
        "05/03/2025;Dividendo sintetico;25,50;1.275,50\n"
        "04/03/2025;Transferencia sintetica;-100,00;1.250,00\n"
        "03/03/2025;Ingreso sintetico;350,00;1.350,00\n"
    ).encode()
    res = TransactionImportService().preview_import(cash, "extracto.csv")
    assert res.detected_columns == {"broker": "banca_es_movimientos"}
    assert any("cuadra al centimo" in w.message for w in res.warnings)
    assert any("Dividendo sintetico" in w.message for w in res.warnings)
    assert _anchors(res) == [("EUR", 1275.50, "2025-03-05", "banca_es_movimientos_saldo_final")]

    funds = (
        "Fecha;Concepto;ISIN;Valor;Títulos;Precio;Importe;Divisa\n"
        "03/01/2025;Compra;ES0113900J37;Banco Sintetico;10;12,50;-125,00;EUR\n"
        "04/02/2025;Venta;ES0113900J37;Banco Sintetico;4;13,00;52,00;EUR\n"
    ).encode()
    res = TransactionImportService().preview_import(funds, "operaciones.csv")
    assert res.detected_columns == {"broker": "indexa_finizens_transacciones"}
    assert res.valid_rows_count == 2
    assert res.reconciliation is not None
    assert [(p.ticker, p.quantity_delta) for p in res.reconciliation.positions] == [
        ("ES0113900J37", 6.0)]
    assert [(c.currency, c.amount) for c in res.reconciliation.cash] == [("EUR", -73.0)]


def test_generic_and_existing_formats_are_not_stolen():
    generic = b"ticker,date,action,quantity,price,fees,currency\nAAA,2025-01-03,buy,10,100,1,EUR\n"
    res = TransactionImportService().preview_import(generic, "generico.csv")
    assert "broker" not in res.detected_columns
    assert res.valid_rows_count == 1
