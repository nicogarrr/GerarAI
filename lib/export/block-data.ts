/**
 * Bloque de datos exportable estilo ROIC: la misma tabla que se ve en
 * pantalla, lista para pegar en Sheets, descargar en CSV o copiar para un
 * LLM (Markdown/JSON) siempre con su fuente, fecha y ruta de API.
 * Funciones puras: el componente solo pone los botones y el portapapeles.
 */
import { t as defaultT } from '@/lib/i18n/t';
import type { TranslateFn } from '@/lib/i18n/translate';
import { toCsvTable } from '@/lib/export/download-csv';

export type BlockCell = string | number | null | undefined;

export type DataBlock = {
    /** Título del bloque («Valoración de ACME»). */
    title: string;
    headers: string[];
    rows: BlockCell[][];
    /** Procedencia legible («GerarAI · tesis publicada v3»). */
    source: string;
    /** Fecha de los datos (ISO) si se conoce. */
    asOf?: string | null;
    /** Ruta de la API pública que sirve este bloque (/api/v1/...). */
    apiPath?: string;
};

const FORMULA_PREFIX = /^[=+\-@|%]/;

function cellText(value: BlockCell): string {
    if (value === null || value === undefined) return '';
    return String(value);
}

/** Texto seguro para pegar en Sheets/Excel: nunca una fórmula viva. */
function sheetSafe(value: BlockCell): string {
    const text = cellText(value).replace(/[\t\r\n]+/g, ' ');
    return typeof value === 'string' && FORMULA_PREFIX.test(text.trimStart())
        ? `'${text}`
        : text;
}

/** TSV para pegar directamente en Google Sheets / Excel. */
export function blockToTsv(block: DataBlock): string {
    const lines = [block.headers, ...block.rows].map((row) =>
        row.map(sheetSafe).join('\t'),
    );
    return lines.join('\n');
}

/** CSV del bloque (con escape anti-fórmula de download-csv). */
export function blockToCsv(block: DataBlock): string {
    return toCsvTable(block.headers, block.rows);
}

function markdownCell(value: BlockCell): string {
    return cellText(value).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
}

/** Markdown para pegar en un LLM: tabla + fuente + fecha + API. */
export function blockToMarkdown(block: DataBlock, t: TranslateFn = defaultT): string {
    const head = `| ${block.headers.map(markdownCell).join(' | ')} |`;
    const sep = `| ${block.headers.map(() => '---').join(' | ')} |`;
    const body = block.rows.map(
        (row) => `| ${row.map(markdownCell).join(' | ')} |`,
    );
    const provenance = [t('researchShared.blockActions.source', { source: block.source })];
    if (block.asOf) provenance.push(t('researchShared.blockActions.asOf', { date: block.asOf }));
    const foot = [provenance.join(' · ')];
    if (block.apiPath) {
        foot.push(`API: GET https://gerarai.es${block.apiPath} (${t('researchShared.blockActions.apiKeyHint')})`);
    }
    return [`## ${block.title}`, '', head, sep, ...body, '', ...foot].join('\n');
}

/** JSON para un LLM o un script: filas como objetos con metadatos. */
export function blockToJson(block: DataBlock): string {
    return JSON.stringify(
        {
            title: block.title,
            source: block.source,
            as_of: block.asOf ?? null,
            api_path: block.apiPath ?? null,
            columns: block.headers,
            rows: block.rows.map((row) =>
                Object.fromEntries(
                    block.headers.map((header, i) => [header, row[i] ?? null]),
                ),
            ),
        },
        null,
        2,
    );
}

/** Snippet curl del bloque contra la API pública (clave por variable). */
export function blockCurlSnippet(block: DataBlock): string {
    const path = block.apiPath ?? '/api/v1/openapi.json';
    return `curl -H "Authorization: Bearer $GERARAI_API_KEY" "https://gerarai.es${path}"`;
}
