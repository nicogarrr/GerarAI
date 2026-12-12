"""Piezas comunes de los importadores de brokers."""

from __future__ import annotations

from collections import OrderedDict
from decimal import Decimal

from app.services.transaction_import_service import RowValidationError, _parse_decimal, detect_decimal_mark


class SkipLedger:
    """Filas omitidas agrupadas por motivo: un aviso por motivo con el recuento.

    Un extracto trae cientos de pagos con tarjeta o ingresos: un aviso por fila
    ahogaria los avisos que importan, pero cada fila omitida cuenta en alguno.
    """

    def __init__(self) -> None:
        self._groups: OrderedDict[tuple[str, str], list[int]] = OrderedDict()

    def add(self, field: str, reason: str, row_number: int) -> None:
        self._groups.setdefault((field, reason), []).append(row_number)

    def warnings(self) -> list[RowValidationError]:
        out: list[RowValidationError] = []
        for (field, reason), rows in self._groups.items():
            n = len(rows)
            suffix = "" if n == 1 else f" ({n} filas, la primera es la {rows[0]})"
            out.append(
                RowValidationError(row_number=rows[0], field=field, message=f"Omitida: {reason}{suffix}")
            )
        return out


def cell_getter(headers: list[str], row: list[str], index: dict[str, int]):
    def get(key: str) -> str:
        i = index.get(key, -1)
        return row[i].strip() if 0 <= i < len(row) else ""

    return get


def header_index(headers: list[str]) -> dict[str, int]:
    """Nombre de cabecera en minusculas -> posicion (gana la primera repetida)."""
    index: dict[str, int] = {}
    for i, h in enumerate(headers):
        index.setdefault(h.strip().lower(), i)
    return index


def file_decimal_mark(rows: list[list[str]], columns: list[int]) -> str | None:
    cells = [row[c] for row in rows for c in columns if 0 <= c < len(row)]
    return detect_decimal_mark(cells)


def number_or_none(raw: str, mark: str | None) -> Decimal | None:
    """Decimal de la celda; None si esta vacia o no es un numero."""
    if not raw or not raw.strip():
        return None
    return _parse_decimal(raw, mark)


def amount_matches(expected: Decimal, value: Decimal, fee: Decimal) -> bool:
    """``value`` cuadra con cantidad x precio, con la comision dentro, fuera o sin ella."""
    tolerance = Decimal("0.02") + expected * Decimal("0.005")
    return any(abs(value - (expected + delta)) <= tolerance for delta in (Decimal(0), fee, -fee))


def amount_mismatch(expected: Decimal, value: Decimal, fee: Decimal) -> Decimal:
    """Diferencia minima entre el importe del extracto y cantidad x precio.

    ``amount_matches`` tolera hasta 0,02 + 0,5 % (redondeos de precio neto,
    FX): dentro de esa tolerancia la diferencia no puede entrar en silencio,
    porque la caja importada difiere de la del extracto en esa cantidad.
    """
    return min(abs(value - (expected + delta)) for delta in (Decimal(0), fee, -fee))


def material_mismatch(expected: Decimal, diff: Decimal) -> bool:
    """Diferencia que merece aviso: mas de 1 unidad y mas del 0,1 %.

    Por debajo es el redondeo habitual del precio neto (MyInvestor redondea
    a ~0,1 EUR por fila: avisar de cada una ahogaria las excepciones reales).
    """
    return diff > max(Decimal("1.00"), expected * Decimal("0.001"))


def mismatch_warning(row_number: int, diff: Decimal, currency: str) -> RowValidationError:
    return RowValidationError(
        row_number=row_number,
        field="amount",
        message=(
            f"El importe del extracto difiere de cantidad x precio en {diff:.2f} "
            f"{currency}: se importa cantidad x precio y esa diferencia no entra en caja"
        ),
    )
