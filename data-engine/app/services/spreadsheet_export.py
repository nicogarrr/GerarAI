"""Exportación a hoja de cálculo (XLSX y ZIP de CSV es-ES) del payload anual.

Puro: recibe el payload ya construido por ``app.api.routes.export`` (misma
definición que la app, sin recalcular posiciones ni fiscalidad) ampliado con
``cash_balances`` y ``theses`` y produce el libro o el ZIP. Reglas de
veracidad compartidas con el resto de la exportación:

- ``None`` es «sin dato»: celda vacía y nota N/D, nunca 0.
- Importes redondeados al céntimo (HALF_UP) antes de sumar; los totales de
  hoja son fórmulas ``SUM`` sobre las filas visibles ya redondeadas.
- Si falta algún importe en divisa base, peso y total se declaran
  incompletos (N/D) en vez de publicar una cifra parcial con pinta de exacta.
- Texto con escape anti formula-injection (``csv_safe_cell``) también en
  XLSX: una celda que empieza por ``= + - @`` no debe ejecutarse al abrir.
- Límites honestos: más de ``MAX_TOTAL_ROWS`` filas o un fichero mayor de
  ``MAX_EXPORT_BYTES`` es un error explícito, nunca una exportación truncada.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.csv_safe import csv_safe_cell

MAX_TOTAL_ROWS = 100_000
MAX_EXPORT_BYTES = 25 * 1024 * 1024

_CENT = Decimal("0.01")
_MONEY_FMT = "#.##0,00"
_PCT_FMT = "0,00%"
_QTY_FMT = "#.##0,000000"


class SpreadsheetTooLarge(ValueError):
    """La exportación supera el límite declarado; no se trunca en silencio."""


@dataclass(frozen=True)
class Formula:
    """Fórmula XLSX con su valor ya calculado para el CSV equivalente."""

    expr: str
    value: float | None


Cell = str | int | float | None | Formula


@dataclass
class Sheet:
    name: str
    rows: list[list[Cell]] = field(default_factory=list)
    header_rows: set[int] = field(default_factory=set)  # índices 0-based
    money_cols: set[int] = field(default_factory=set)
    pct_cols: set[int] = field(default_factory=set)
    qty_cols: set[int] = field(default_factory=set)
    widths: list[int] = field(default_factory=list)
    freeze: str | None = None
    filter_ref: str | None = None


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return result if result.is_finite() else None


def _money(value: Any) -> float | None:
    dec = _dec(value)
    if dec is None:
        return None
    return float(dec.quantize(_CENT, rounding=ROUND_HALF_UP))


def _num(value: Any, places: str = "0.000001") -> float | None:
    dec = _dec(value)
    if dec is None:
        return None
    return float(dec.quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    else:
        text = str(value)
    # Mismo escape que el CSV: en XLSX openpyxl convertiría «=...» en fórmula.
    return str(csv_safe_cell(text))


def _join_notes(notes: list[str]) -> str | None:
    return _text("; ".join(notes)) if notes else None


def _rows(payload: dict, key: str) -> list[dict]:
    value = payload.get(key)
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _check_row_limit(payload: dict) -> None:
    tax = payload.get("tax") if isinstance(payload.get("tax"), dict) else {}
    total = sum(
        len(_rows(payload, key))
        for key in ("transactions", "positions", "cash_balances", "theses",
                    "plan_contributions", "journal_entries",
                    "personal_finance_entries")
    ) + len(_rows(tax, "dividends")) + len(_rows(tax, "realized"))
    if total > MAX_TOTAL_ROWS:
        raise SpreadsheetTooLarge(
            f"Exportación demasiado grande: {total} filas supera el límite "
            f"de {MAX_TOTAL_ROWS} filas. Reduce el año o contacta con soporte; "
            "no se ha generado ningún fichero parcial."
        )


def _cartera_sheet(payload: dict, warnings: list[str]) -> Sheet:
    base = str(payload.get("base_currency") or "EUR")
    sheet = Sheet(
        name="Cartera",
        widths=[12, 16, 10, 14, 14, 14, 16, 16, 16, 16, 16, 16, 10, 12, 42],
        freeze="A2",
        money_cols={4, 5, 6, 7, 8, 9, 10, 11},
        pct_cols={12},
        qty_cols={3},
    )
    sheet.rows.append([
        "Tipo", "Ticker", "Divisa", "Cantidad", "Coste medio", "Precio",
        "Valor nativo", "Coste nativo", "G/P nativo",
        f"Valor base ({base})", f"Coste base ({base})", f"G/P base ({base})",
        "Peso", "Fecha", "Notas",
    ])
    sheet.header_rows.add(0)

    entries: list[list[Cell]] = []
    for row in _rows(payload, "positions"):
        notes: list[str] = []
        if row.get("valuation_hold_reason"):
            notes.append(f"Valoración en suspenso: {row['valuation_hold_reason']} (precio/valor N/D)")
        if row.get("quote_missing"):
            notes.append("Sin cotización real: G/P N/D")
        if row.get("cost_review_status"):
            notes.append(f"Coste en revisión: {row['cost_review_status']}")
        if _money(row.get("market_value_base")) is None:
            notes.append("Valor en divisa base N/D")
        entries.append([
            "Posición", _text(row.get("ticker")), _text(row.get("currency")),
            _num(row.get("quantity")), _money(row.get("average_cost")),
            _money(row.get("market_price")), _money(row.get("market_value_native")),
            _money(row.get("cost_basis_native")), _money(row.get("unrealized_pnl_native")),
            _money(row.get("market_value_base")), _money(row.get("cost_basis_base")),
            _money(row.get("unrealized_pnl_base")), None,
            _text(row.get("as_of")), _join_notes(notes),
        ])
    for row in _rows(payload, "cash_balances"):
        balance = _money(row.get("balance"))
        balance_base = _money(row.get("balance_base"))
        is_debt = balance is not None and balance < 0
        notes = []
        if row.get("source"):
            notes.append(f"Fuente: {row['source']}")
        if balance_base is None:
            notes.append("Sin tipo de cambio fresco: importe en divisa base N/D")
        elif row.get("fx_rate_date"):
            notes.append(f"Tipo FX de {row['fx_rate_date']}")
        entries.append([
            "Deuda" if is_debt else "Efectivo",
            _text(f"{'Deuda' if is_debt else 'Efectivo'} {row.get('currency') or ''}".strip()),
            _text(row.get("currency")), None, None, None,
            balance, balance, 0.0 if balance is not None else None,
            balance_base, balance_base, 0.0 if balance_base is not None else None,
            None, _text(row.get("as_of")), _join_notes(notes),
        ])

    values_base = [entry[9] for entry in entries]
    complete = bool(entries) and all(isinstance(v, float) for v in values_base)
    total_base = sum(v for v in values_base if isinstance(v, float)) if complete else None
    if entries and not complete:
        warnings.append(
            "Cartera incompleta: falta el valor en divisa base de alguna fila; "
            "peso y total se declaran N/D en vez de publicar una cifra parcial."
        )
    if total_base is not None and total_base > 0:
        for entry in entries:
            value = entry[9]
            entry[12] = round(value / total_base, 6) if isinstance(value, float) else None
    elif entries:
        warnings.append("Peso N/D: el total de cartera no es positivo o no está completo.")

    sheet.rows.extend(entries)
    if entries:
        first, last = 2, 1 + len(entries)  # filas Excel (cabecera = 1)
        total_row: list[Cell] = ["Total", None, base, None, None, None,
                                 None, None, None, None, None, None, None, None, None]
        for col in (9, 10, 11):  # valor/coste/G-P en base
            column_values = [entry[col] for entry in entries]
            if all(isinstance(v, float) for v in column_values):
                letter = get_column_letter(col + 1)
                total_row[col] = Formula(
                    f"=SUM({letter}{first}:{letter}{last})",
                    round(sum(v for v in column_values if isinstance(v, float)), 2),
                )
        if total_row[9] is None:
            total_row[14] = "Total N/D: cartera incompleta en divisa base"
        sheet.rows.append(total_row)
        sheet.filter_ref = f"A1:O{last}"
    return sheet


def _tesis_sheet(payload: dict) -> Sheet:
    sheet = Sheet(
        name="Tesis",
        widths=[14, 10, 12, 12, 14, 14, 14, 14, 14, 11, 11, 11, 46, 46, 30, 20],
        freeze="A2",
        money_cols={4, 5, 6, 7, 8},
        pct_cols={9, 10, 11},
    )
    sheet.rows.append([
        "Ticker", "Versión", "Estado", "Rating", "Precio actual", "Bear",
        "Base", "Bull", "Esperado", "Prob. bear", "Prob. base", "Prob. bull",
        "Hipótesis", "Invalidación", "Base de valoración", "Actualizada",
    ])
    sheet.header_rows.add(0)
    for row in _rows(payload, "theses"):
        probs = row.get("scenario_probabilities")
        probs = probs if isinstance(probs, dict) else {}
        invalidation = row.get("invalidation_criteria")
        if isinstance(invalidation, list):
            invalidation_text = "; ".join(str(item) for item in invalidation) or None
        else:
            invalidation_text = invalidation
        sheet.rows.append([
            _text(row.get("ticker")), _num(row.get("version"), "1"),
            _text(row.get("status")), _text(row.get("rating")),
            _money(row.get("current_price")), _money(row.get("bear_value")),
            _money(row.get("base_value")), _money(row.get("bull_value")),
            _money(row.get("expected_value")),
            _num(probs.get("bear")), _num(probs.get("base")), _num(probs.get("bull")),
            _text(row.get("hypothesis")), _text(invalidation_text),
            _text(row.get("valuation_basis")), _text(row.get("updated_at")),
        ])
    if len(sheet.rows) > 1:
        sheet.filter_ref = f"A1:P{len(sheet.rows)}"
    return sheet


def fiscal_export_currency(summary: dict) -> str:
    """Divisa de los importes fiscales, que no es la base de la cartera."""
    currency = summary.get("base_currency")
    return currency.strip() if isinstance(currency, str) and currency.strip() else "N/D"


def _fiscal_sheet(payload: dict, warnings: list[str]) -> Sheet:
    tax: dict[str, Any] = payload["tax"] if isinstance(payload.get("tax"), dict) else {}
    summary: dict[str, Any] = tax["summary"] if isinstance(tax.get("summary"), dict) else {}
    base = fiscal_export_currency(summary)
    sheet = Sheet(
        name="Fiscalidad",
        widths=[16, 10, 18, 18, 18, 18, 18, 18, 18, 18, 10, 42],
        money_cols={2, 3, 4, 5, 6, 7, 8, 9},
    )
    sheet.rows.append([f"Fiscalidad {payload.get('year')}", f"Divisa base: {base}"])
    sheet.header_rows.add(0)
    if tax.get("status") == "unavailable" or tax.get("error"):
        warnings.append(f"Bloque fiscal no disponible: {tax.get('error') or 'sin detalle'}")
        sheet.rows.append(["Estado", _text(f"No disponible: {tax.get('error') or 'sin detalle'}")])
        return sheet
    for label, key in (
        ("Dividendos (base)", "total_dividends_base"),
        ("Retenciones (base)", "total_withholding_base"),
        ("Plusvalía realizada (base)", "total_realized_gain_base"),
        ("Pérdida bloqueada (base)", "total_blocked_loss_base"),
        ("Base imponible neta (base)", "net_taxable_base"),
    ):
        value = _money(summary.get(key))
        sheet.rows.append([label, value if value is not None else "N/D"])
        sheet.money_cols.add(1)
    if summary.get("method"):
        sheet.rows.append(["Método", _text(summary["method"])])
    if summary.get("fiscal_disclaimer"):
        sheet.rows.append(["Aviso", _text(summary["fiscal_disclaimer"])])
    if summary.get("incomplete_fx"):
        warnings.append("Fiscalidad incompleta: faltan tipos de cambio (totales N/D).")

    def block(title: str, headers: list[str], rows: list[list[Cell]],
              total_cols: dict[int, str]) -> None:
        sheet.rows.append([])
        sheet.rows.append([title])
        sheet.header_rows.add(len(sheet.rows) - 1)
        sheet.rows.append(list(headers))
        sheet.header_rows.add(len(sheet.rows) - 1)
        first = len(sheet.rows) + 1  # fila Excel de la primera fila de datos
        sheet.rows.extend(rows)
        last = len(sheet.rows)
        total_row: list[Cell] = ["Total"]
        total_row.extend([None] * (len(headers) - 1))
        notes: list[str] = []
        for col, summary_key in total_cols.items():
            values = [row[col] for row in rows]
            summary_value = _money(summary.get(summary_key))
            rows_sum = (
                round(sum(v for v in values if isinstance(v, float)), 2)
                if rows and all(isinstance(v, float) for v in values) else None
            )
            if rows_sum is not None and summary_value is not None and rows_sum == summary_value:
                letter = get_column_letter(col + 1)
                total_row[col] = Formula(f"=SUM({letter}{first}:{letter}{last})", rows_sum)
            else:
                notes.append(
                    f"{headers[col]} N/D: la suma de filas no cuadra con el "
                    "resumen fiscal o está incompleta"
                )
        if notes:
            total_row[-1] = _join_notes(notes)
            warnings.append(f"Fiscalidad: {'; '.join(notes)}.")
        sheet.rows.append(total_row)

    dividend_rows: list[list[Cell]] = []
    for row in _rows(tax, "dividends"):
        notes = []
        if row.get("missing_fx"):
            notes.append("Sin tipo de cambio: importes en base N/D")
        if row.get("ambiguous_cash"):
            notes.append("Efectivo ambiguo sin resolver")
        if row.get("unattributed"):
            notes.append("Sin atribuir a empresa")
        dividend_rows.append([
            _text(row.get("ticker")), _text(row.get("currency")),
            _money(row.get("dividends_native")), _money(row.get("dividends_base")),
            _money(row.get("withholding_native")), _money(row.get("withholding_base")),
            None, None, None, None, None, _join_notes(notes),
        ])
    block(
        "Dividendos y retenciones por ticker",
        ["Ticker", "Divisa", "Dividendos nativo", f"Dividendos base ({base})",
         "Retenciones nativo", f"Retenciones base ({base})", "", "", "", "", "", "Notas"],
        dividend_rows,
        {3: "total_dividends_base", 5: "total_withholding_base"},
    )

    realized_rows: list[list[Cell]] = []
    for row in _rows(tax, "realized"):
        notes = []
        if row.get("over_sell"):
            notes.append("Sobreventa: coste/resultado N/D")
        if row.get("cost_unknown"):
            notes.append("Coste desconocido: resultado N/D")
        if row.get("missing_fx"):
            notes.append("Sin tipo de cambio: importes en base N/D")
        window_open = row.get("wash_sale_window_open")
        if row.get("wash_sale_pending_classification") or not isinstance(window_open, bool):
            notes.append("Ventana de recompra: N/D")
        elif window_open:
            notes.append({
                "es-irpf-2m": "Ventana regla dos meses abierta",
                "es-irpf-1y": "Ventana regla un año abierta",
            }.get(row.get("wash_sale_rule"), "Ventana de recompra abierta; plazo: N/D"))
        realized_rows.append([
            _text(row.get("ticker")), _text(row.get("currency")),
            None, None, None, None,
            _money(row.get("proceeds_native")), _money(row.get("cost_native")),
            _money(row.get("gain_native")), _money(row.get("gain_base")),
            _money(row.get("blocked_loss_base")), _join_notes(notes),
        ])
    block(
        "Plusvalías realizadas por ticker",
        ["Ticker", "Divisa", "", "", "", "", "Transmisión nativo", "Coste nativo",
         "Plusvalía nativo", f"Plusvalía base ({base})",
         f"Pérdida bloqueada base ({base})", "Notas"],
        realized_rows,
        {9: "total_realized_gain_base", 10: "total_blocked_loss_base"},
    )
    return sheet


def _simple_sheet(name: str, headers: list[str], rows: list[list[Cell]],
                  widths: list[int], money_cols: set[int] | None = None,
                  qty_cols: set[int] | None = None) -> Sheet:
    sheet = Sheet(name=name, widths=widths, freeze="A2",
                  money_cols=money_cols or set(), qty_cols=qty_cols or set())
    sheet.rows.append(list(headers))
    sheet.header_rows.add(0)
    sheet.rows.extend(rows)
    if rows:
        sheet.filter_ref = f"A1:{get_column_letter(len(headers))}{len(sheet.rows)}"
    return sheet


def build_sheets(payload: dict) -> list[Sheet]:
    """Hojas compartidas por XLSX y ZIP-CSV: mismo contenido, mismo cuadre."""
    _check_row_limit(payload)
    warnings: list[str] = []
    cartera = _cartera_sheet(payload, warnings)
    fiscal = _fiscal_sheet(payload, warnings)

    portada = Sheet(name="Portada", widths=[28, 110])
    portada.rows.append(["Exportación GerarAI", None])
    portada.header_rows.add(0)
    counts = {
        "Posiciones": len(_rows(payload, "positions")),
        "Saldos de efectivo/deuda": len(_rows(payload, "cash_balances")),
        "Tesis (última versión por empresa)": len(_rows(payload, "theses")),
        "Operaciones del año": len(_rows(payload, "transactions")),
        "Aportaciones del año": len(_rows(payload, "plan_contributions")),
        "Finanzas personales del año": len(_rows(payload, "personal_finance_entries")),
        "Entradas de journal del año": len(_rows(payload, "journal_entries")),
    }
    portada.rows.extend([
        ["Fecha de exportación", _text(payload.get("exported_at"))],
        ["Año", _num(payload.get("year"), "1")],
        ["Divisa base", _text(payload.get("base_currency") or "EUR")],
        ["Procedencia", "GerarAI: mismas definiciones que la app (posiciones, "
         "efectivo/deuda, tesis y fiscalidad sin recalcular). Investigación, "
         "no asesoramiento financiero ni fiscal."],
        ["Definiciones", "N/D = sin dato (celda vacía), nunca 0. Importes "
         "redondeados al céntimo (HALF_UP) antes de sumar; los totales son "
         "la suma de las filas visibles. Peso = valor base / total base."],
        ["Límite", f"Máximo {MAX_TOTAL_ROWS} filas y {MAX_EXPORT_BYTES // (1024 * 1024)} MB; "
         "si se supera, la exportación falla con error explícito, sin truncar."],
    ])
    portada.rows.extend([[label, count] for label, count in counts.items()])
    if warnings:
        portada.rows.append(["Avisos de incompletitud", None])
        portada.header_rows.add(len(portada.rows) - 1)
        portada.rows.extend([["Aviso", _text(warning)] for warning in warnings])
    else:
        portada.rows.append(["Avisos de incompletitud", "Ninguno: la cartera cuadra en divisa base."])

    operaciones = _simple_sheet(
        "Operaciones",
        ["Fecha", "Ticker", "Acción", "Cantidad", "Precio", "Comisiones",
         "Divisa", "ID externo"],
        [[_text(r.get("date")), _text(r.get("ticker")), _text(r.get("action")),
          _num(r.get("quantity")), _money(r.get("price")), _money(r.get("fees")),
          _text(r.get("currency")), _text(r.get("external_id"))]
         for r in _rows(payload, "transactions")],
        [12, 16, 16, 14, 14, 14, 10, 30], money_cols={4, 5}, qty_cols={3},
    )
    aportaciones = _simple_sheet(
        "Aportaciones",
        ["Fecha", "Tipo", "Importe", "Divisa", "Nota"],
        [[_text(r.get("date")),
          _text("Retirada" if r.get("kind") == "withdrawal" else "Aportación"),
          _money(r.get("amount")), _text(r.get("currency")),
          _text(r.get("note"))] for r in _rows(payload, "plan_contributions")],
        [12, 14, 16, 10, 60], money_cols={2},
    )
    finanzas = _simple_sheet(
        "Finanzas personales",
        ["Fecha", "Tipo", "Categoría", "Esencial", "Importe", "Divisa", "Nota"],
        [[_text(r.get("date")),
          _text("Ingreso" if r.get("kind") == "income" else "Gasto"),
          _text(r.get("category")),
          _text("Sí" if r.get("essential") else "No"),
          _money(r.get("amount")), _text(r.get("currency")),
          _text(r.get("note"))]
         for r in _rows(payload, "personal_finance_entries")],
        [12, 12, 24, 10, 16, 10, 60], money_cols={4},
    )
    journal = _simple_sheet(
        "Journal",
        ["Fecha decisión", "Decisión", "Justificación", "Estado", "Precio",
         "Empresa ID", "ID", "Creado"],
        [[_text(r.get("decision_date")), _text(r.get("decision")),
          _text(r.get("rationale")), _text(r.get("status")), _money(r.get("price")),
          _num(r.get("company_id"), "1"), _num(r.get("id"), "1"),
          _text(r.get("created_at"))] for r in _rows(payload, "journal_entries")],
        [14, 40, 60, 14, 14, 12, 10, 22], money_cols={4},
    )
    return [portada, cartera, _tesis_sheet(payload), fiscal,
            operaciones, aportaciones, finanzas, journal]


def _check_size(content: bytes) -> bytes:
    if len(content) > MAX_EXPORT_BYTES:
        raise SpreadsheetTooLarge(
            f"Exportación demasiado grande: supera el límite de "
            f"{MAX_EXPORT_BYTES // (1024 * 1024)} MB; no se ha generado "
            "ningún fichero parcial."
        )
    return content


def build_xlsx(payload: dict) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="D9EAD3")
    for sheet in build_sheets(payload):
        ws = workbook.create_sheet(sheet.name)
        for row_idx, row in enumerate(sheet.rows):
            for col_idx, cell in enumerate(row):
                if cell is None:
                    continue
                value: Any = cell.expr if isinstance(cell, Formula) else cell
                written = ws.cell(row=row_idx + 1, column=col_idx + 1, value=value)
                if row_idx in sheet.header_rows:
                    written.font = header_font
                    written.fill = header_fill
                elif col_idx in sheet.money_cols and isinstance(cell, (int, float, Formula)):
                    written.number_format = _MONEY_FMT
                elif col_idx in sheet.pct_cols and isinstance(cell, (int, float)):
                    written.number_format = _PCT_FMT
                elif col_idx in sheet.qty_cols and isinstance(cell, (int, float)):
                    written.number_format = _QTY_FMT
        for col_idx, width in enumerate(sheet.widths):
            ws.column_dimensions[get_column_letter(col_idx + 1)].width = width
        if sheet.freeze:
            ws.freeze_panes = sheet.freeze
        if sheet.filter_ref:
            ws.auto_filter.ref = sheet.filter_ref
    workbook.properties.creator = "GerarAI"
    workbook.properties.title = f"Exportación GerarAI {payload.get('year')}"
    output = io.BytesIO()
    workbook.save(output)
    return _check_size(output.getvalue())


def _csv_value(cell: Cell, *, money: bool, pct: bool) -> str:
    if isinstance(cell, Formula):
        cell = cell.value
    if cell is None:
        return ""
    if isinstance(cell, (int, float)):
        if pct:
            return f"{cell * 100:.4f}".replace(".", ",") + "%"
        text = f"{cell:.2f}" if money else f"{cell:.6f}".rstrip("0").rstrip(".")
        return text.replace(".", ",")
    return str(csv_safe_cell(str(cell)))


def build_csv_zip(payload: dict) -> bytes:
    """Las mismas hojas como CSV es-ES (; y decimal coma, BOM UTF-8)."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for sheet in build_sheets(payload):
            buffer = io.StringIO(newline="")
            writer = csv.writer(buffer, delimiter=";")
            for row in sheet.rows:
                writer.writerow([
                    _csv_value(cell, money=col in sheet.money_cols,
                               pct=col in sheet.pct_cols)
                    for col, cell in enumerate(row)
                ])
            archive.writestr(
                f"{sheet.name}.csv",
                buffer.getvalue().encode("utf-8-sig"),
            )
    return _check_size(output.getvalue())
