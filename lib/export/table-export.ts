/**
 * Exportación de tablas ya cargadas en el cliente a Excel (.xlsx real) y
 * PDF, sin dependencias nuevas: el XLSX es un ZIP «stored» con el XML
 * mínimo de una hoja y el PDF es texto Helvetica paginado. Los datos son
 * los mismos que pinta la pantalla (screener, cartera, ficha); aquí no se
 * pide nada al servidor ni se inventa ninguna cifra: un null queda vacío.
 */

export type ExportCell = string | number | null | undefined;
export type ExportRow = ExportCell[];

const FORMULA_PREFIX = /^[=+\-@|%＝＋－＠]/;

/** Mismo escape anti fórmula que el CSV (lib/export/download-csv.ts). */
function safeText(text: string): string {
    return /^[\t\r\n]/.test(text) || FORMULA_PREFIX.test(text.trimStart())
        ? `'${text}`
        : text;
}

function xmlEscape(text: string): string {
    return text
        .replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;')
        .replaceAll('"', '&quot;')
        // Caracteres de control que XML 1.0 no admite (salvo tab/LF/CR).
        .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/g, '');
}

function columnName(index: number): string {
    let name = '';
    let rest = index + 1;
    while (rest > 0) {
        const mod = (rest - 1) % 26;
        name = String.fromCharCode(65 + mod) + name;
        rest = Math.floor((rest - 1) / 26);
    }
    return name;
}

function sheetXml(headers: string[], rows: ExportRow[]): string {
    const all: ExportRow[] = [headers, ...rows];
    const body = all
        .map((row, r) => {
            const cells = row
                .map((value, c) => {
                    if (value === null || value === undefined || value === '') return '';
                    const ref = `${columnName(c)}${r + 1}`;
                    if (typeof value === 'number') {
                        return Number.isFinite(value) ? `<c r="${ref}"><v>${value}</v></c>` : '';
                    }
                    return `<c r="${ref}" t="inlineStr"><is><t xml:space="preserve">${xmlEscape(safeText(value))}</t></is></c>`;
                })
                .join('');
            return `<row r="${r + 1}">${cells}</row>`;
        })
        .join('');
    return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>${body}</sheetData></worksheet>`;
}

const CRC_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
        let c = n;
        for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
        table[n] = c >>> 0;
    }
    return table;
})();

function crc32(bytes: Uint8Array): number {
    let crc = 0xffffffff;
    for (const byte of bytes) crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
}

/** ZIP sin compresión (método stored): suficiente para una hoja pequeña. */
function zipStored(files: Array<{ name: string; data: Uint8Array }>): Uint8Array {
    const encoder = new TextEncoder();
    const chunks: Uint8Array[] = [];
    const central: Uint8Array[] = [];
    let offset = 0;
    for (const file of files) {
        const name = encoder.encode(file.name);
        const crc = crc32(file.data);
        const local = new DataView(new ArrayBuffer(30));
        local.setUint32(0, 0x04034b50, true);
        local.setUint16(4, 20, true);
        local.setUint16(6, 0x0800, true); // nombres en UTF-8
        local.setUint32(14, crc, true);
        local.setUint32(18, file.data.length, true);
        local.setUint32(22, file.data.length, true);
        local.setUint16(26, name.length, true);
        chunks.push(new Uint8Array(local.buffer), name, file.data);

        const dir = new DataView(new ArrayBuffer(46));
        dir.setUint32(0, 0x02014b50, true);
        dir.setUint16(4, 20, true);
        dir.setUint16(6, 20, true);
        dir.setUint16(8, 0x0800, true);
        dir.setUint32(16, crc, true);
        dir.setUint32(20, file.data.length, true);
        dir.setUint32(24, file.data.length, true);
        dir.setUint16(28, name.length, true);
        dir.setUint32(42, offset, true);
        central.push(new Uint8Array(dir.buffer), name);
        offset += 30 + name.length + file.data.length;
    }
    const centralSize = central.reduce((sum, chunk) => sum + chunk.length, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true);
    end.setUint16(8, files.length, true);
    end.setUint16(10, files.length, true);
    end.setUint32(12, centralSize, true);
    end.setUint32(16, offset, true);
    const all = [...chunks, ...central, new Uint8Array(end.buffer)];
    const out = new Uint8Array(all.reduce((sum, chunk) => sum + chunk.length, 0));
    let at = 0;
    for (const chunk of all) {
        out.set(chunk, at);
        at += chunk.length;
    }
    return out;
}

/** Libro .xlsx de una hoja con cabecera + filas (números como números). */
export function buildXlsx(headers: string[], rows: ExportRow[]): Uint8Array {
    const encoder = new TextEncoder();
    const files = [
        {
            name: '[Content_Types].xml',
            data: encoder.encode(
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                + '<Default Extension="xml" ContentType="application/xml"/>'
                + '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                + '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                + '</Types>',
            ),
        },
        {
            name: '_rels/.rels',
            data: encoder.encode(
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                + '</Relationships>',
            ),
        },
        {
            name: 'xl/workbook.xml',
            data: encoder.encode(
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                + 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                + '<sheets><sheet name="Datos" sheetId="1" r:id="rId1"/></sheets></workbook>',
            ),
        },
        {
            name: 'xl/_rels/workbook.xml.rels',
            data: encoder.encode(
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                + '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                + '</Relationships>',
            ),
        },
        { name: 'xl/worksheets/sheet1.xml', data: encoder.encode(sheetXml(headers, rows)) },
    ];
    return zipStored(files);
}

/** WinAnsi aproximado para Helvetica: acentos y €; el resto, «?». */
const WINANSI: Record<string, number> = {
    '€': 0x80, '–': 0x96, '—': 0x97, '‘': 0x91, '’': 0x92, '“': 0x93, '”': 0x94, '…': 0x85, '·': 0xb7,
};

function pdfText(text: string): string {
    let out = '';
    for (const char of text.replace(/[\r\n\t]+/g, ' ')) {
        const code = char.codePointAt(0) ?? 0x3f;
        if (char === '\\' || char === '(' || char === ')') out += `\\${char}`;
        else if (code >= 0x20 && code <= 0x7e) out += char;
        else if (code >= 0xa0 && code <= 0xff) out += `\\${code.toString(8).padStart(3, '0')}`;
        else if (WINANSI[char] !== undefined) out += `\\${WINANSI[char].toString(8).padStart(3, '0')}`;
        else out += '?';
    }
    return out;
}

function cellText(value: ExportCell): string {
    if (value === null || value === undefined) return '';
    return typeof value === 'number' ? (Number.isFinite(value) ? String(value) : '') : value;
}

/**
 * PDF de tabla en texto: título, cabecera y filas separadas por « | »,
 * paginado. Es la salida imprimible de la misma tabla del CSV/Excel;
 * el informe maquetado de cartera/tesis sigue siendo el de siempre.
 */
export function buildTablePdf(title: string, headers: string[], rows: ExportRow[]): Uint8Array {
    const lines = [
        title,
        headers.join(' | '),
        ...rows.map((row) => row.map(cellText).join(' | ')),
    ];
    const perPage = 45;
    const pages: string[][] = [];
    for (let i = 0; i < lines.length; i += perPage) pages.push(lines.slice(i, i + perPage));
    if (pages.length === 0) pages.push([title]);

    const objects: string[] = [];
    const pageIds = pages.map((_, i) => 4 + i * 2);
    objects[1] = '<< /Type /Catalog /Pages 2 0 R >>';
    objects[2] = `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(' ')}] /Count ${pages.length} >>`;
    objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>';
    pages.forEach((pageLines, i) => {
        const contentId = 5 + i * 2;
        objects[pageIds[i]] =
            `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] `
            + `/Resources << /Font << /F1 3 0 R >> >> /Contents ${contentId} 0 R >>`;
        const stream = pageLines
            .map((line, j) => {
                const size = j === 0 && i === 0 ? 14 : 9;
                const y = 555 - j * 12;
                return `BT /F1 ${size} Tf 36 ${y} Td (${pdfText(line.slice(0, 220))}) Tj ET`;
            })
            .join('\n');
        objects[contentId] = `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`;
    });

    let pdf = '%PDF-1.4\n';
    const offsets: number[] = [];
    for (let id = 1; id < objects.length; id += 1) {
        offsets[id] = pdf.length;
        pdf += `${id} 0 obj\n${objects[id]}\nendobj\n`;
    }
    const xrefAt = pdf.length;
    pdf += `xref\n0 ${objects.length}\n0000000000 65535 f \n`;
    for (let id = 1; id < objects.length; id += 1) {
        pdf += `${String(offsets[id]).padStart(10, '0')} 00000 n \n`;
    }
    pdf += `trailer\n<< /Size ${objects.length} /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF\n`;
    // Todo el contenido es ASCII tras pdfText (octales), así que basta latin1.
    const bytes = new Uint8Array(pdf.length);
    for (let i = 0; i < pdf.length; i += 1) bytes[i] = pdf.charCodeAt(i) & 0xff;
    return bytes;
}

/** Descarga bytes ya construidos (xlsx/pdf) con el nombre dado. */
export function downloadBytes(bytes: Uint8Array, filename: string, type: string): void {
    const blob = new Blob([bytes.buffer as ArrayBuffer], { type });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
}
