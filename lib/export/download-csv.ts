/**
 * CSV de exportacion sin backend: se construye con los datos ya cargados
 * (screener, backtest) y se descarga en el cliente.
 *
 * Vivo A12: en NINGUNA superficie habia Exportar/CSV/XLSX/API y el
 * screener obligaba a paginar 17 paginas de 25 filas para ver 425
 * resultados. El CSV exporta TODAS las filas coincidentes, no solo la
 * pagina visible.
 */

const FORMULA_PREFIX = /^[=+\-@|%＝＋－＠]/;

/**
 * Escape anti formula-injection (mismo criterio que el backend,
 * data-engine/app/core/csv_safe.py): una celda de texto que empieza por
 * = + - @ | % —también tras espacios o con tab/CR/LF delante— la ejecutan
 * Excel/Sheets como fórmula al abrir el CSV. Nombre/sector de empresa
 * vienen de proveedores. Los números (tipo number) pasan tal cual.
 */
function csvSafeText(text: string): string {
    return /^[\t\r\n]/.test(text) || FORMULA_PREFIX.test(text.trimStart())
        ? `'${text}`
        : text;
}

/** Una fila CSV con escape RFC 4180 (comillas dobles duplicadas). */
export function toCsvRow(values: Array<string | number | null | undefined>): string {
    return values
        .map((value) => {
            if (value === null || value === undefined) return '';
            const text = typeof value === 'string' ? csvSafeText(value) : String(value);
            return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
        })
        .join(',');
}

/** Tabla CSV completa: cabecera + filas, con salto CRLF. */
export function toCsvTable(
    headers: string[],
    rows: Array<Array<string | number | null | undefined>>,
): string {
    return [toCsvRow(headers), ...rows.map((row) => toCsvRow(row))].join('\r\n') + '\r\n';
}

/**
 * Descarga un CSV ya construido. El BOM UTF-8 es para que Excel en
 * espanol abra los acentos sin preguntar la codificacion.
 */
export function downloadCsv(csv: string, filename: string): void {
    const blob = new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename.endsWith('.csv') ? filename : `${filename}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
}
