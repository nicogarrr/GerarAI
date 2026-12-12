"""Importadores de extractos de brokers (autodeteccion por cabeceras).

Cada broker es un modulo con ``matches(headers)`` y ``parse(headers, rows)``;
``detect_broker_parser`` elige por las CABECERAS del fichero, nunca por su
nombre. El resultado es el mismo ``TransactionImportPreviewResponse`` del
importador generico, asi que el commit (dedupe por identidad economica,
auditoria, ledger) es el de siempre. Politica comun:

- Nunca se descarta una fila en silencio: lo que no es una operacion de
  cartera o no se puede importar con fiabilidad sale como AVISO (agrupado por
  tipo cuando son muchas, p. ej. pagos con tarjeta).
- Ningun dato se inventa: sin precio o importe en el extracto la fila no se
  importa, se avisa.
- El fichero crudo no se guarda: se parsea en memoria y los avisos no llevan
  IBAN ni contrapartes.
"""

from __future__ import annotations

from typing import Protocol

from app.services.transaction_import_service import TransactionImportPreviewResponse


class BrokerParser(Protocol):
    name: str

    def matches(self, headers: list[str]) -> bool: ...

    def parse(self, headers: list[str], rows: list[list[str]]) -> TransactionImportPreviewResponse: ...


def detect_broker_parser(headers: list[str]) -> BrokerParser | None:
    from app.services.broker_import import degiro, ibkr_activity, spanish_banks, trade_republic

    for parser in (
        trade_republic.PARSER,
        degiro.TRANSACTIONS_PARSER,
        degiro.ACCOUNT_PARSER,
        ibkr_activity.PARSER,
        spanish_banks.FUND_PARSER,
        spanish_banks.ING_PARSER,
        spanish_banks.CASH_PARSER,
    ):
        if parser.matches(headers):
            return parser
    return None


def preview_html_broker(file_bytes: bytes) -> TransactionImportPreviewResponse:
    """Exports de broker que son tablas HTML con extension .xls (MyInvestor/Inversis)."""
    from app.services.broker_import import myinvestor
    from app.services.broker_import.html_table import parse_html_rows

    rows = parse_html_rows(file_bytes)
    for parser in (myinvestor.FUNDS_PARSER, myinvestor.MOVEMENTS_PARSER):
        if parser.matches_table(rows):
            return parser.parse_table(rows)
    raise ValueError(
        "El archivo HTML no es un export de broker reconocido (se esperaba Operaciones o Movimientos de MyInvestor/Inversis)"
    )
