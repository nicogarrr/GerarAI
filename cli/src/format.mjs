/** Salida legible: tabla para listas de objetos, clave: valor para objetos,
 *  JSON con --json. Sin dependencias y sin colores (apto para pipes). */

const MAX_CELL = 48;

export function cellText(value) {
    if (value === null || value === undefined) return '—';
    if (typeof value === 'boolean') return value ? 'sí' : 'no';
    if (typeof value === 'number') {
        return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/\.?0+$/, '');
    }
    if (Array.isArray(value)) return value.length ? value.map(cellText).join(', ') : '—';
    if (typeof value === 'object') {
        const entries = Object.entries(value).slice(0, 3);
        return entries.length ? entries.map(([k, v]) => `${k}=${cellText(v)}`).join(' ') : '—';
    }
    const text = String(value).replace(/\s+/g, ' ').trim();
    return text.length > MAX_CELL ? `${text.slice(0, MAX_CELL - 1)}…` : text || '—';
}

/** Tabla de texto a partir de filas (objetos planos). Columnas: unión de
 *  claves en orden de aparición, o las pedidas en `columns`. */
export function renderTable(rows, columns = null) {
    const list = (Array.isArray(rows) ? rows : [rows]).filter((r) => r && typeof r === 'object');
    if (!list.length) return '(sin resultados)';
    const cols = columns ?? [...new Set(list.flatMap((row) => Object.keys(row)))];
    if (!cols.length) return '(sin resultados)';
    const body = list.map((row) => cols.map((col) => cellText(row[col])));
    const widths = cols.map((col, i) => Math.max(col.length, ...body.map((r) => r[i].length)));
    const line = (cells) => cells.map((c, i) => c.padEnd(widths[i])).join('  ').trimEnd();
    return [line(cols), line(widths.map((w) => '-'.repeat(w))), ...body.map(line)].join('\n');
}

/** Objeto como líneas «clave: valor» (anidados con sangría, un nivel). */
export function renderKeyValues(obj, indent = '') {
    if (obj === null || obj === undefined) return `${indent}(sin datos)`;
    if (typeof obj !== 'object') return `${indent}${cellText(obj)}`;
    if (Array.isArray(obj)) {
        if (!obj.length) return `${indent}(vacío)`;
        if (obj.every((item) => item && typeof item === 'object' && !Array.isArray(item))) {
            return renderTable(obj);
        }
        return obj.map((item) => `${indent}- ${cellText(item)}`).join('\n');
    }
    const lines = [];
    for (const [key, value] of Object.entries(obj)) {
        if (value && typeof value === 'object' && !Array.isArray(value)) {
            lines.push(`${indent}${key}:`);
            lines.push(renderKeyValues(value, `${indent}  `));
        } else if (Array.isArray(value) && value.some((v) => v && typeof v === 'object')) {
            lines.push(`${indent}${key}:`);
            lines.push(renderTable(value));
        } else {
            lines.push(`${indent}${key}: ${cellText(value)}`);
        }
    }
    return lines.length ? lines.join('\n') : `${indent}(sin datos)`;
}

/** Encuentra la primera lista de objetos dentro de una respuesta típica
 *  ({items:[...]}, {results:[...]}, {data:[...]} o la lista misma). */
export function findRows(data) {
    if (Array.isArray(data)) return data;
    if (data && typeof data === 'object') {
        for (const key of ['items', 'results', 'rows', 'data', 'companies', 'ranking', 'alerts', 'news']) {
            if (Array.isArray(data[key])) return data[key];
        }
    }
    return null;
}

/** Imprime datos según el modo: JSON exacto o vista legible. */
export function printData(data, { json = false, columns = null, out = console.log } = {}) {
    if (json) {
        out(JSON.stringify(data, null, 2));
        return;
    }
    const rows = findRows(data);
    if (rows) {
        out(rows.length ? renderTable(rows, columns) : '(sin resultados)');
        return;
    }
    out(renderKeyValues(data));
}
