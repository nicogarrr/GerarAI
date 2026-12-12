import { readFileSync } from 'node:fs';
import path from 'node:path';

import PDFDocument from 'pdfkit';

/**
 * PDF de lectura de la tesis a partir del memo Markdown canonico del backend
 * (misma fuente que la descarga .md: nada se inventa en el render).
 * Tipografia de marca (Instrument Serif, OFL) para titulos y Helvetica para
 * el cuerpo. Sin proveedores externos: pdfkit corre en el route handler.
 *
 * Con `cover`/`toc` (ruta de tesis) el documento es un informe completo:
 * portada con KPIs y grafico de escenarios desde los metadatos estructurados
 * que el backend incrusta en el memo (comentario `gerarai-pdf`), indice con
 * numeros de pagina reales (dos pasadas de maquetacion), marcadores PDF,
 * cabecera corriente y enlaces clicables. Sin esas opciones (informe de
 * cartera) se conserva el flujo directo de siempre, con las mismas tablas
 * profesionales y enlaces.
 */

const FONT_DIR = path.join(process.cwd(), 'app', 'fonts');
const DISPLAY = readFileSync(path.join(FONT_DIR, 'InstrumentSerif-Regular.ttf'));
const DISPLAY_ITALIC = readFileSync(path.join(FONT_DIR, 'InstrumentSerif-Italic.ttf'));

const INK = '#111827';
const MUTED = '#6b7280';
const ACCENT = '#0f766e';
const ACCENT_DARK = '#115e59';
const RULE = '#d1d5db';
const ZEBRA = '#f3f4f6';
const WARN_BG = '#fffbeb';
const WARN_INK = '#92400e';
const BEAR = '#b91c1c';
const BULL = '#15803d';

/**
 * Sin ligaduras OpenType en la tipografía de marca: la ligadura «fi» se
 * incrustaba como un único glifo y al copiar texto del PDF varios visores
 * lo soltaban («financiero» -> «fnanciero» en el pie). Helvetica (base 14)
 * no liga, así que solo se desactiva en los textos con Display.
 */
const SIN_LIGADURAS = {
  // pdfkit/fontkit acepta en runtime el objeto {etiqueta: boolean}; el tipado
  // publicado solo declara la forma array y no exporta su tipo, de ahí el cast.
  features: { liga: false } as unknown as never[],
} as const;

/** Espacio mínimo (pt) que debe quedar bajo un título «##» para que no se quede huérfano. */
export const HEADING_MIN_ROOM = 90;

/** ¿Hay que saltar de página antes de pintar un título «##» con el cursor en `y`? */
export function headingNeedsNewPage(y: number, pageHeight: number, bottomMargin: number): boolean {
  return y > pageHeight - bottomMargin - HEADING_MIN_ROOM;
}

export type MemoPdfOptions = {
  /** Idioma del pie de página. Por defecto castellano (las tesis no cambian). */
  locale?: 'es' | 'en';
  /** Portada profesional (KPIs + escenarios) antes del cuerpo. */
  cover?: boolean;
  /** Índice con páginas reales tras la portada (si hay secciones suficientes). */
  toc?: boolean;
};

export const FOOTER_TEXT = {
  es: 'GerarAI — documento informativo, no es asesoramiento financiero',
  en: 'GerarAI — informational document, not financial advice',
} as const;

/** Metadatos que el backend incrusta en el memo para la portada del PDF. */
export type ThesisPdfMetadata = {
  ticker: string;
  name: string;
  currency: string | null;
  version: number;
  status: string;
  rating: string | null;
  draft: boolean;
  generated_at: string | null;
  updated_at: string | null;
  price: number | null;
  price_as_of: string | null;
  bear: number | null;
  base: number | null;
  bull: number | null;
  expected: number | null;
  margin_of_safety: number | null;
  probabilities: { bear: number | null; base: number | null; bull: number | null };
  scores: {
    data_confidence: number;
    source_coverage: number;
    red_team: number;
    valuation_risk: number;
  };
  fingerprint: string | null;
};

const METADATA_RE = /^<!-- gerarai-pdf:(.*) -->$/m;

/** Extrae (y retira del cuerpo) los metadatos de portada del memo. */
export function extractPdfMetadata(markdown: string): {
  metadata: ThesisPdfMetadata | null;
  markdown: string;
} {
  const match = markdown.match(METADATA_RE);
  if (!match) return { metadata: null, markdown };
  const clean = markdown.replace(match[0], '').replace(/\n{3,}/g, '\n\n');
  try {
    return { metadata: JSON.parse(match[1]) as ThesisPdfMetadata, markdown: clean };
  } catch {
    return { metadata: null, markdown: clean };
  }
}

type InlineToken = { text: string; bold?: boolean; italic?: boolean; url?: string };

/** Inline minimo del memo: **negrita**, _cursiva_, [texto](url), `codigo`. */
function parseInline(input: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  const pattern = /(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\)|(?<![\p{L}\p{N}_])_[^_\n]+_(?![\p{L}\p{N}_])|`[^`]+`)/gu;
  let last = 0;
  for (const match of input.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > last) tokens.push({ text: input.slice(last, index) });
    const raw = match[0];
    if (raw.startsWith('**')) {
      tokens.push({ text: raw.slice(2, -2), bold: true });
    } else if (raw.startsWith('[')) {
      const label = raw.slice(1, raw.indexOf(']'));
      const url = raw.slice(raw.indexOf('](') + 2, -1);
      tokens.push({ text: label, url });
    } else if (raw.startsWith('`')) {
      tokens.push({ text: raw.slice(1, -1) });
    } else {
      tokens.push({ text: raw.slice(1, -1), italic: true });
    }
    last = index + raw.length;
  }
  if (last < input.length) tokens.push({ text: input.slice(last) });
  return tokens;
}

/** Texto plano de una celda: sin marcas Markdown; devuelve tambien el enlace si lo hay. */
function plainCell(cell: string): { text: string; url?: string } {
  const tokens = parseInline(cell);
  return {
    text: tokens.map((t) => t.text).join(''),
    url: tokens.find((t) => t.url)?.url,
  };
}

function writeInline(
  doc: PDFKit.PDFDocument,
  tokens: InlineToken[],
  size: number,
  color: string,
  opts: { x?: number; width?: number } = {},
) {
  tokens.forEach((token, index) => {
    const last = index === tokens.length - 1;
    doc
      .font(token.bold ? 'Helvetica-Bold' : token.italic ? 'Helvetica-Oblique' : 'Helvetica')
      .fontSize(size)
      .fillColor(token.url ? ACCENT_DARK : token.italic ? MUTED : color);
    const options: PDFKit.Mixins.TextOptions = {
      continued: !last,
      lineGap: 3,
      ...(token.url ? { link: token.url, underline: true } : { underline: false }),
      ...(opts.width ? { width: opts.width } : {}),
    };
    if (index === 0 && opts.x !== undefined) {
      doc.text(token.text, opts.x, doc.y, options);
    } else {
      doc.text(token.text, options);
    }
  });
  if (tokens.length === 0) doc.moveDown(0.35);
}

const NUMERIC_CELL = /^[+-]?[\d.,\s]+(%|pp|€|\$|EUR|USD|GBP|x)?$/i;

function tableRow(
  doc: PDFKit.PDFDocument,
  cells: string[],
  widths: number[],
  x: number,
  header: boolean,
  zebra: boolean,
) {
  const plain = cells.map(plainCell);
  doc.font(header ? 'Helvetica-Bold' : 'Helvetica').fontSize(9.5);
  const rowHeight =
    Math.max(...plain.map((cell, i) => doc.heightOfString(cell.text, { width: widths[i] - 12 }))) + 8;
  const y = doc.y;
  if (header) {
    doc.rect(x, y - 2, widths.reduce((a, b) => a + b, 0), rowHeight).fill(ACCENT);
  } else if (zebra) {
    doc.rect(x, y - 2, widths.reduce((a, b) => a + b, 0), rowHeight).fill(ZEBRA);
  }
  let cx = x;
  plain.forEach((cell, i) => {
    const numeric = !header && NUMERIC_CELL.test(cell.text.trim());
    doc
      .font(header ? 'Helvetica-Bold' : 'Helvetica')
      .fontSize(9.5)
      .fillColor(header ? '#ffffff' : cell.url ? ACCENT_DARK : INK)
      .text(cell.text, cx + 6, y + 2, {
        width: widths[i] - 12,
        align: numeric ? 'right' : 'left',
        ...(cell.url ? { link: cell.url, underline: true } : {}),
      });
    cx += widths[i];
  });
  doc.y = y + rowHeight;
  doc.x = x;
  // Linea fina bajo cada fila: la tabla se lee como tabla, no como columnas sueltas.
  doc
    .moveTo(x, doc.y - 2)
    .lineTo(x + widths.reduce((a, b) => a + b, 0), doc.y - 2)
    .lineWidth(0.4)
    .strokeColor(RULE)
    .stroke();
}

/** Anchos por contenido: cada columna recibe como mínimo lo que ocupa su
 *  palabra más larga (nunca parte «derivado»), el resto se reparte según el
 *  largo del texto. El texto no se recorta. */
function columnWidths(rows: string[][], total: number): number[] {
  const count = rows[0]?.length ?? 1;
  const cols = Array.from({ length: count }, (_, c) => rows.map((r) => plainCell(r[c] ?? '').text));
  const minW = cols.map((cells) => {
    const longest = Math.max(
      4,
      ...cells.flatMap((cell) => cell.split(/\s+/).map((word) => word.length)),
    );
    return Math.min(longest * 5.6 + 16, total * 0.34);
  });
  const weight = cols.map((cells) => Math.min(60, Math.max(6, ...cells.map((cell) => cell.length))));
  const free = Math.max(0, total - minW.reduce((a, b) => a + b, 0));
  const wSum = weight.reduce((a, b) => a + b, 0);
  const widths = minW.map((m, i) => m + (weight[i] / wSum) * free);
  const sum = widths.reduce((a, b) => a + b, 0);
  return widths.map((w) => (w / sum) * total);
}

type Heading = { title: string; level: 2 | 3; page: number };

type RenderResult = { buffer: Buffer; headings: Heading[]; pages: number };

const fmtMoney = (value: number | null, currency: string | null, locale: 'es' | 'en') =>
  value === null
    ? locale === 'en' ? 'pending' : 'pendiente'
    : new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
        style: currency ? 'currency' : 'decimal',
        currency: currency ?? undefined,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(value);

const fmtPct = (value: number | null, locale: 'es' | 'en', digits = 1) =>
  value === null
    ? locale === 'en' ? 'pending' : 'pendiente'
    : new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
        style: 'percent',
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }).format(value);

const fmtDate = (iso: string | null, locale: 'es' | 'en') => {
  if (!iso) return null;
  const date = new Date(iso.length <= 10 ? `${iso}T12:00:00Z` : iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale === 'en' ? 'en-US' : 'es-ES', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'Europe/Madrid',
  }).format(date);
};

/** Portada: marca, empresa, veredicto, KPIs, escenarios y aviso legal. */
function renderCover(
  doc: PDFKit.PDFDocument,
  title: string,
  meta: ThesisPdfMetadata | null,
  locale: 'es' | 'en',
) {
  const left = doc.page.margins.left;
  const width = doc.page.width - left - doc.page.margins.right;
  const en = locale === 'en';
  doc.y = 72;
  doc.font('Helvetica-Bold').fontSize(11).fillColor(ACCENT).text('GERARAI', left, doc.y, {
    characterSpacing: 3,
  });
  doc.moveDown(0.4);
  doc
    .font('Helvetica')
    .fontSize(10)
    .fillColor(MUTED)
    .text(en ? 'Investment thesis memo' : 'Memo de tesis de inversión', left, doc.y);
  doc.moveDown(1.6);
  if (meta) {
    doc.font('Display').fontSize(34).fillColor(INK).text(meta.ticker, left, doc.y, {
      lineGap: 2,
      ...SIN_LIGADURAS,
    });
    doc.moveDown(0.15);
    doc.font('Display').fontSize(19).fillColor(MUTED).text(meta.name, left, doc.y, {
      lineGap: 2,
      ...SIN_LIGADURAS,
    });
  } else {
    doc.font('Display').fontSize(28).fillColor(INK).text(title, left, doc.y, {
      lineGap: 3,
      ...SIN_LIGADURAS,
    });
  }
  doc.moveDown(0.5);
  doc.moveTo(left, doc.y).lineTo(left + width, doc.y).lineWidth(1.4).strokeColor(ACCENT).stroke();
  doc.moveDown(0.9);

  if (meta) {
    const chips = [
      meta.draft ? (en ? 'Draft' : 'Borrador') : meta.rating,
      meta.status,
      `${en ? 'Version' : 'Versión'} ${meta.version}`,
      fmtDate(meta.generated_at, locale),
    ].filter(Boolean) as string[];
    let cx = left;
    const cy = doc.y;
    doc.font('Helvetica-Bold').fontSize(9.5);
    for (const chip of chips) {
      const w = doc.widthOfString(chip) + 18;
      if (cx + w > left + width) break;
      doc.roundedRect(cx, cy, w, 20, 10).fill(ZEBRA);
      doc.fillColor(ACCENT_DARK).text(chip, cx, cy + 5.5, { width: w, align: 'center' });
      cx += w + 8;
    }
    doc.y = cy + 34;

    if (!meta.draft) {
      // KPIs: precio del modelo, valor esperado y margen, con su fecha.
      const priceDate = fmtDate(meta.price_as_of, locale);
      const kpis: Array<[string, string, string]> = [
        [
          en ? 'Model price' : 'Precio del modelo',
          fmtMoney(meta.price, meta.currency, locale),
          priceDate ? `${en ? 'as of' : 'al'} ${priceDate}` : en ? 'date not stored' : 'fecha no persistida',
        ],
        [
          en ? 'Expected value' : 'Valor esperado',
          fmtMoney(meta.expected, meta.currency, locale),
          en ? 'probability-weighted' : 'ponderado por probabilidad',
        ],
        [
          en ? 'Margin of safety' : 'Margen de seguridad',
          fmtPct(meta.margin_of_safety, locale),
          '(V − P) / V',
        ],
      ];
      const cardW = (width - 16) / 3;
      const cardY = doc.y;
      kpis.forEach(([label, value, note], i) => {
        const x = left + i * (cardW + 8);
        doc.roundedRect(x, cardY, cardW, 64, 6).fill(ZEBRA);
        doc.font('Helvetica-Bold').fontSize(8).fillColor(MUTED)
          .text(label.toUpperCase(), x + 10, cardY + 9, { width: cardW - 20 });
        doc.font('Display').fontSize(17).fillColor(INK)
          .text(value, x + 10, cardY + 22, { width: cardW - 20, ...SIN_LIGADURAS });
        doc.font('Helvetica').fontSize(8).fillColor(MUTED)
          .text(note, x + 10, cardY + 46, { width: cardW - 20 });
      });
      doc.y = cardY + 82;

      // Grafico de escenarios: barras bear/base/bull y marca del precio.
      const scenarios: Array<[string, number | null, number | null, string]> = [
        [en ? 'Bear' : 'Bajista', meta.bear, meta.probabilities.bear, BEAR],
        ['Base', meta.base, meta.probabilities.base, ACCENT],
        [en ? 'Bull' : 'Alcista', meta.bull, meta.probabilities.bull, BULL],
      ];
      const values = scenarios.map((s) => s[1]).filter((v): v is number => v !== null);
      if (values.length > 0) {
        doc.font('Helvetica-Bold').fontSize(10).fillColor(INK)
          .text(en ? 'Scenarios' : 'Escenarios', left, doc.y);
        doc.moveDown(0.35);
        const labelW = 86;
        const barX = left + labelW;
        const barW = width - labelW - 92;
        const max = Math.max(...values, meta.price ?? 0) * 1.05;
        for (const [label, value, prob, color] of scenarios) {
          const y = doc.y;
          doc.font('Helvetica').fontSize(9.5).fillColor(INK).text(label, left, y + 1, {
            width: labelW - 6,
          });
          if (value !== null && max > 0) {
            doc.roundedRect(barX, y, Math.max(3, (value / max) * barW), 13, 3).fill(color);
          }
          doc.font('Helvetica').fontSize(9.5).fillColor(MUTED).text(
            `${fmtMoney(value, meta.currency, locale)}${prob !== null ? ` · ${fmtPct(prob, locale, 0)}` : ''}`,
            barX + barW + 8,
            y + 1,
            { width: 84 },
          );
          doc.y = y + 21;
        }
        if (meta.price !== null && max > 0) {
          const px = barX + (meta.price / max) * barW;
          const top = doc.y - 21 * scenarios.length;
          doc.moveTo(px, top - 4).lineTo(px, doc.y - 6).lineWidth(1.2).strokeColor(INK).stroke();
          doc.font('Helvetica-Bold').fontSize(8).fillColor(INK).text(
            `${en ? 'price' : 'precio'} ${fmtMoney(meta.price, meta.currency, locale)}`,
            Math.min(px + 4, left + width - 110),
            doc.y - 4,
          );
          doc.moveDown(0.9);
        }
      }

      // Puntuaciones de calidad de la evidencia.
      const scores: Array<[string, number]> = [
        [en ? 'Data confidence' : 'Confianza de datos', meta.scores.data_confidence],
        [en ? 'Source coverage' : 'Cobertura de fuentes', meta.scores.source_coverage],
        ['Red team', meta.scores.red_team],
        [en ? 'Valuation risk' : 'Riesgo de valoración', meta.scores.valuation_risk],
      ];
      doc.moveDown(0.4);
      doc.font('Helvetica-Bold').fontSize(10).fillColor(INK)
        .text(en ? 'Evidence quality' : 'Calidad de la evidencia', left, doc.y);
      doc.moveDown(0.35);
      const half = (width - 16) / 2;
      const scoresY = doc.y;
      scores.forEach(([label, score], i) => {
        const x = left + (i % 2) * (half + 16);
        const y = scoresY + Math.floor(i / 2) * 26;
        doc.font('Helvetica').fontSize(8.5).fillColor(MUTED).text(label, x, y, { width: half - 44 });
        doc.font('Helvetica-Bold').fontSize(8.5).fillColor(INK)
          .text(`${score}/100`, x + half - 40, y, { width: 40, align: 'right' });
        doc.roundedRect(x, y + 12, half, 5, 2).fill(RULE);
        doc.roundedRect(x, y + 12, (Math.max(0, Math.min(100, score)) / 100) * half, 5, 2)
          .fill(ACCENT);
      });
      doc.y = scoresY + 56;
    }
  }

  // Aviso legal visible en portada, no escondido en el pie.
  const boxY = Math.max(doc.y + 18, doc.page.height - 190);
  doc.roundedRect(left, boxY, width, 74, 6).fill(WARN_BG);
  doc.font('Helvetica-Bold').fontSize(9.5).fillColor(WARN_INK).text(
    en ? 'Not financial advice' : 'No es asesoramiento financiero',
    left + 14,
    boxY + 12,
  );
  doc.font('Helvetica').fontSize(9).fillColor(WARN_INK).text(
    en
      ? 'Informational research document composed from the stored thesis version. ' +
          'Scenarios are model outputs under assumptions, not guaranteed price targets ' +
          'or a recommendation to buy or sell.'
      : 'Documento informativo de investigación compuesto desde la versión persistida ' +
          'de la tesis. Los escenarios son salidas de un modelo con supuestos, no ' +
          'precios objetivo garantizados ni recomendación de compra o venta.',
    left + 14,
    boxY + 28,
    { width: width - 28, lineGap: 2 },
  );
  if (meta?.fingerprint) {
    doc.font('Helvetica').fontSize(8).fillColor(MUTED).text(
      `${en ? 'Evidence fingerprint' : 'Huella de la evidencia'}: ${meta.fingerprint}`,
      left,
      boxY + 88,
    );
  }
}

/** Indice: secciones con pagina real (de la pasada anterior) y puntos guia. */
function renderToc(
  doc: PDFKit.PDFDocument,
  headings: Heading[],
  locale: 'es' | 'en',
  pageOffset: number,
) {
  const left = doc.page.margins.left;
  const width = doc.page.width - left - doc.page.margins.right;
  doc.font('Display').fontSize(22).fillColor(INK)
    .text(locale === 'en' ? 'Contents' : 'Índice', left, doc.y, { ...SIN_LIGADURAS });
  doc.moveDown(0.3);
  doc.moveTo(left, doc.y).lineTo(left + width, doc.y).lineWidth(0.75).strokeColor(ACCENT).stroke();
  doc.moveDown(0.8);
  for (const heading of headings) {
    if (doc.y > doc.page.height - doc.page.margins.bottom - 24) doc.addPage();
    const indent = heading.level === 3 ? 18 : 0;
    const y = doc.y;
    doc
      .font(heading.level === 2 ? 'Helvetica-Bold' : 'Helvetica')
      .fontSize(heading.level === 2 ? 10.5 : 9.5)
      .fillColor(INK)
      .text(heading.title, left + indent, y, { width: width - indent - 44, lineBreak: false, ellipsis: true });
    doc.font('Helvetica').fontSize(10).fillColor(MUTED)
      .text(String(heading.page - pageOffset), left + width - 40, y, { width: 40, align: 'right' });
    doc.y = y + (heading.level === 2 ? 22 : 18);
  }
}

async function renderMemo(
  markdown: string,
  options: MemoPdfOptions,
  tocHeadings: Heading[] | null,
): Promise<RenderResult> {
  const locale = options.locale === 'en' ? 'en' : 'es';
  const { metadata, markdown: body } = extractPdfMetadata(markdown);
  const title = body.split('\n')[0]?.replace(/^#\s*/, '') ?? 'Tesis';
  const doc = new PDFDocument({
    size: 'A4',
    // bufferPages: cabecera/pie se escriben al final en todas las paginas.
    bufferPages: true,
    margins: { top: 56, bottom: 56, left: 56, right: 56 },
    info: {
      Title: title,
      Author: 'GerarAI',
      Subject: metadata
        ? `${metadata.ticker} — ${metadata.name} (v${metadata.version})`
        : title,
      Keywords: metadata ? `${metadata.ticker}, tesis, GerarAI` : 'GerarAI',
    },
  });
  const chunks: Buffer[] = [];
  const done = new Promise<Buffer>((resolve, reject) => {
    doc.on('data', (chunk: Buffer) => chunks.push(chunk));
    doc.on('end', () => resolve(Buffer.concat(chunks)));
    doc.on('error', reject);
  });
  doc.registerFont('Display', DISPLAY);
  doc.registerFont('DisplayItalic', DISPLAY_ITALIC);

  const contentWidth = doc.page.width - 112;
  const left = doc.page.margins.left;
  const headings: Heading[] = [];
  let outlineSection: PDFKit.PDFOutline | null = null;
  const currentPage = () => doc.bufferedPageRange().start + doc.bufferedPageRange().count;

  let coverPages = 0;
  if (options.cover) {
    renderCover(doc, title, metadata, locale);
    coverPages = 1;
    doc.addPage();
  }
  if (options.toc && tocHeadings && tocHeadings.length >= 3) {
    renderToc(doc, tocHeadings, locale, coverPages);
    doc.addPage();
  }

  const lines = body.split('\n');
  let i = 0;
  let firstTitle = true;
  while (i < lines.length) {
    const rawLine = lines[i];
    const line = rawLine.trimEnd();
    if (line.startsWith('```')) {
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trimEnd().startsWith('```')) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1;
      for (const codeLine of code) {
        if (doc.y > doc.page.height - doc.page.margins.bottom - 16) doc.addPage();
        const y = doc.y;
        doc.rect(left, y - 1, contentWidth, 13).fill(ZEBRA);
        doc.font('Courier').fontSize(8.5).fillColor(INK)
          .text(codeLine || ' ', left + 6, y + 1, { width: contentWidth - 12, lineBreak: false, ellipsis: true });
        doc.y = y + 13;
        doc.x = left;
      }
      doc.moveDown(0.4);
      continue;
    }
    if (line.trimStart().startsWith('|')) {
      // Tabla GFM: la cabecera es la fila anterior al separador |---|.
      const rows: string[][] = [];
      let separatorIndex = -1;
      while (i < lines.length && lines[i].trimEnd().trimStart().startsWith('|')) {
        const cells = lines[i].trimEnd().trim().split('|').slice(1, -1).map((cell) => cell.trim());
        if (cells.every((cell) => /^:?-{2,}:?$/.test(cell))) {
          separatorIndex = rows.length;
        } else {
          rows.push(cells);
        }
        i += 1;
      }
      if (rows.length === 0) continue;
      const header = separatorIndex >= 0 ? rows[0] : null;
      const bodyRows = header ? rows.slice(1) : rows;
      const widths = columnWidths(rows, contentWidth);
      const bottom = () => doc.page.height - doc.page.margins.bottom;
      const rowHeight = (cells: string[], bold: boolean) => {
        doc.font(bold ? 'Helvetica-Bold' : 'Helvetica').fontSize(9.5);
        return (
          Math.max(
            ...cells.map((cell, c) =>
              doc.heightOfString(plainCell(cell).text, { width: widths[c] - 12 }),
            ),
          ) + 8
        );
      };
      if (header) {
        if (doc.y + rowHeight(header, true) + (bodyRows[0] ? rowHeight(bodyRows[0], false) : 0) > bottom()) {
          doc.addPage();
        }
        tableRow(doc, header, widths, left, true, false);
      }
      bodyRows.forEach((row, index) => {
        if (doc.y + rowHeight(row, false) > bottom()) {
          doc.addPage();
          // La cabecera se repite: una tabla partida nunca queda sin contexto.
          if (header) tableRow(doc, header, widths, left, true, false);
        }
        tableRow(doc, row, widths, left, false, index % 2 === 1);
      });
      doc.moveDown(0.5);
      continue;
    }
    if (line.startsWith('# ')) {
      if (options.cover && firstTitle) {
        // El titulo ya vive en la portada; no se repite en el cuerpo.
        firstTitle = false;
        i += 1;
        continue;
      }
      firstTitle = false;
      doc.moveDown(0.4);
      doc.font('Display').fontSize(22).fillColor(INK).text(line.slice(2), { lineGap: 2, ...SIN_LIGADURAS });
      doc.moveDown(0.2);
      doc.moveTo(left, doc.y).lineTo(left + contentWidth, doc.y).lineWidth(0.75).strokeColor(ACCENT).stroke();
      doc.moveDown(0.5);
    } else if (line.startsWith('## ')) {
      // Un título de sección nunca queda solo al pie de página.
      if (headingNeedsNewPage(doc.y, doc.page.height, doc.page.margins.bottom)) doc.addPage();
      doc.moveDown(0.8);
      const heading = plainCell(line.slice(3)).text;
      headings.push({ title: heading, level: 2, page: currentPage() });
      outlineSection = doc.outline.addItem(heading);
      doc.font('Display').fontSize(16).fillColor(ACCENT).text(heading, { lineGap: 2, ...SIN_LIGADURAS });
      doc.moveDown(0.25);
    } else if (line.startsWith('### ') || line.startsWith('#### ')) {
      const level4 = line.startsWith('#### ');
      if (doc.y > doc.page.height - doc.page.margins.bottom - 54) doc.addPage();
      doc.moveDown(0.5);
      const heading = plainCell(line.slice(level4 ? 5 : 4)).text;
      if (!level4) {
        headings.push({ title: heading, level: 3, page: currentPage() });
        (outlineSection ?? doc.outline).addItem(heading);
      }
      doc.font('Helvetica-Bold').fontSize(level4 ? 10 : 11).fillColor(INK)
        .text(heading, { lineGap: 2 });
      doc.moveDown(0.15);
    } else if (/^\s*[-*] /.test(line) || /^\s*\d+[.)] /.test(line)) {
      const indentMatch = line.match(/^(\s*)/)?.[1].length ?? 0;
      const level = Math.min(3, Math.floor(indentMatch / 2));
      const numbered = line.trimStart().match(/^(\d+[.)])\s+(.*)$/);
      const marker = numbered ? numbered[1] : '•';
      const content = numbered ? numbered[2] : line.trimStart().slice(2);
      const x = left + 12 + level * 16;
      // Marcador y texto juntos: si el item no cabe al pie, salta entero
      // (antes el marcador quedaba solo en una pagina casi en blanco).
      if (doc.y > doc.page.height - doc.page.margins.bottom - 34) doc.addPage();
      const y = doc.y;
      doc.font('Helvetica').fontSize(10).fillColor(ACCENT).text(marker, x, y, { width: 16 });
      doc.y = y;
      writeInline(doc, parseInline(content), 10, INK, { x: x + 16, width: contentWidth - 28 - level * 16 });
      doc.x = left;
      doc.moveDown(0.14);
    } else if (line.startsWith('> ')) {
      // Avisos como caja con barra lateral, no cursiva marron suelta.
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trimEnd().startsWith('>')) {
        quoteLines.push(lines[i].trimEnd().replace(/^>\s?/, ''));
        i += 1;
      }
      i -= 1;
      doc.moveDown(0.25);
      for (const quoteLine of quoteLines) {
        if (!quoteLine.trim()) continue;
        const isBullet = quoteLine.startsWith('- ');
        const text = isBullet ? `•  ${quoteLine.slice(2)}` : quoteLine;
        doc.font('Helvetica').fontSize(9.5);
        const height = doc.heightOfString(plainCell(text).text, { width: contentWidth - 24 }) + 6;
        if (doc.y + height > doc.page.height - doc.page.margins.bottom) doc.addPage();
        const y = doc.y;
        doc.rect(left, y - 2, contentWidth, height).fill(WARN_BG);
        doc.rect(left, y - 2, 3, height).fill(WARN_INK);
        doc.y = y + 1;
        writeInline(doc, parseInline(text), 9.5, WARN_INK, { x: left + 12, width: contentWidth - 24 });
        doc.y = Math.max(doc.y, y + height);
        doc.x = left;
      }
      doc.moveDown(0.35);
    } else if (line === '---') {
      doc.moveDown(0.6);
      doc.moveTo(left, doc.y).lineTo(left + contentWidth, doc.y).lineWidth(0.5).strokeColor(RULE).stroke();
      doc.moveDown(0.6);
    } else if (line.trim() !== '') {
      writeInline(doc, parseInline(line), 10, INK, { x: left, width: contentWidth });
      doc.x = left;
      doc.moveDown(0.12);
    } else {
      doc.moveDown(0.3);
    }
    i += 1;
  }

  // Cabecera y pie de cada pagina (la portada no lleva ninguno).
  const range = doc.bufferedPageRange();
  const total = range.start + range.count;
  for (let p = range.start; p < total; p += 1) {
    if (options.cover && p === 0) continue;
    doc.switchToPage(p);
    const bottomMargin = doc.page.margins.bottom;
    const topMargin = doc.page.margins.top;
    doc.page.margins.bottom = 0;
    doc.page.margins.top = 0;
    if (options.cover) {
      const header = metadata ? `${metadata.ticker} · ${metadata.name}` : title;
      doc.font('Helvetica').fontSize(8).fillColor(MUTED)
        .text(header, 56, 34, { width: contentWidth - 70, lineBreak: false, ellipsis: true });
      doc.font('Helvetica-Bold').fontSize(8).fillColor(ACCENT)
        .text('GERARAI', 56, 34, { width: contentWidth, align: 'right', lineBreak: false });
      doc.moveTo(left, 48).lineTo(left + contentWidth, 48).lineWidth(0.4).strokeColor(RULE).stroke();
    }
    const bottom = doc.page.height - 40;
    doc.font('DisplayItalic').fontSize(9).fillColor(MUTED).text(FOOTER_TEXT[locale], 56, bottom, {
      width: contentWidth, align: 'left', lineBreak: false, ...SIN_LIGADURAS,
    });
    const shown = options.cover ? p : p + 1;
    const shownTotal = options.cover ? total - 1 : total;
    doc.font('Helvetica').fontSize(9).fillColor(MUTED).text(`${shown} / ${shownTotal}`, 56, bottom, {
      width: contentWidth, align: 'right', lineBreak: false,
    });
    doc.page.margins.bottom = bottomMargin;
    doc.page.margins.top = topMargin;
  }

  doc.end();
  return { buffer: await done, headings, pages: total };
}

/** Convierte el memo Markdown de la tesis en un PDF listo para descargar. */
export async function buildMemoPdf(markdown: string, options: MemoPdfOptions = {}): Promise<Buffer> {
  if (!options.toc) {
    return (await renderMemo(markdown, options, null)).buffer;
  }
  // Dos pasadas: la primera mide en que pagina cae cada seccion con el
  // indice ya ocupando su sitio (titulos sin pagina), la segunda pinta los
  // numeros reales. El indice ocupa lo mismo en ambas, asi que no se mueve.
  const { markdown: body } = extractPdfMetadata(markdown);
  // Indice con las secciones principales (##); los ### viven en los marcadores.
  const titles: Heading[] = body
    .split('\n')
    .filter((line) => line.startsWith('## '))
    .map((line) => ({
      title: plainCell(line.slice(3)).text,
      level: 2 as const,
      page: 0,
    }));
  if (titles.length < 3) {
    return (await renderMemo(markdown, { ...options, toc: false }, null)).buffer;
  }
  const first = await renderMemo(markdown, options, titles);
  const second = await renderMemo(markdown, options, first.headings.filter((h) => h.level === 2));
  return second.buffer;
}
