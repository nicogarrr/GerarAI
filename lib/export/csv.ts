/**
 * Escritor CSV puro (sin DOM, sin red) para exportaciones de tablas.
 *
 * - RFC 4180: campos con delimitador, comillas o salto de línea van entre
 *   comillas y las comillas se duplican; filas separadas por CRLF.
 * - Un dato ausente (null, undefined, NaN, ±Infinity) es una celda VACÍA:
 *   nunca 0 ni el texto «N/D» dentro de una columna numérica.
 * - Los números salen crudos (sin miles); `decimal` solo cambia el separador
 *   decimal (',' para Excel en español, que además espera ';' como delimitador).
 * - Anti inyección de fórmulas: un texto que empiece por = + - @, tab o CR lo
 *   interpretaría Excel/Sheets como fórmula; se antepone un apóstrofo.
 *   Los NÚMEROS no se tocan (un -1,5 es un dato, no una fórmula).
 */

export type CsvCell = string | number | null | undefined;

export type CsvOptions = {
    delimiter?: ',' | ';';
    decimal?: '.' | ',';
};

const FORMULA_START = /^[=+\-@\t\r]/;

function cellText(value: CsvCell, decimal: '.' | ','): string {
    if (value === null || value === undefined) return '';
    if (typeof value === 'number') {
        if (!Number.isFinite(value)) return '';
        const text = String(value);
        return decimal === ',' ? text.replace('.', ',') : text;
    }
    return FORMULA_START.test(value) ? `'${value}` : value;
}

function escapeField(text: string, delimiter: string): string {
    if (text.includes(delimiter) || /["\r\n]/.test(text)) {
        return `"${text.replace(/"/g, '""')}"`;
    }
    return text;
}

export function toCsv(headers: readonly string[], rows: readonly (readonly CsvCell[])[], options: CsvOptions = {}): string {
    const delimiter = options.delimiter ?? ',';
    const decimal = options.decimal ?? '.';
    const line = (cells: readonly CsvCell[]) =>
        cells.map((cell) => escapeField(cellText(cell, decimal), delimiter)).join(delimiter);
    return [line(headers), ...rows.map(line)].join('\r\n') + '\r\n';
}

/** BOM UTF-8: sin él Excel abre los acentos («Atención», «Ñ») como mojibake. */
export const CSV_BOM = '\ufeff';
