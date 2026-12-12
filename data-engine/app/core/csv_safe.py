"""Escape anti formula-injection para celdas CSV exportadas.

Una celda de texto que empieza por ``= + - @ | %`` (también tras espacios,
con caracteres de control o con operadores full-width) la ejecutan
Excel/Sheets como fórmula al abrir el fichero: nombre de empresa o sector
venidos de un proveedor no deben poder hacerlo. Prefijo ``'`` (convención
Excel/Sheets), texto preservado tras el escape. Los valores no-texto
(números) pasan tal cual.
"""

_DANGEROUS = frozenset({"=", "+", "-", "@", "|", "%", "＝", "＋", "－", "＠"})


def csv_safe_cell(value: object) -> object:
    if not isinstance(value, str):
        return value
    if value[:1] in {"\t", "\r", "\n"} or value.lstrip()[:1] in _DANGEROUS:
        return "'" + value
    return value
