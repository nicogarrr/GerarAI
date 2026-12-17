import { readFileSync } from 'node:fs';
import path from 'node:path';

import PDFDocument from 'pdfkit';

import { naFor } from '@/lib/format';
import { probabilitiesFootToExpected } from '@/lib/research/scenario-probabilities';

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
const WARN_INK = '#52525b';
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

/**
 * Maqueta del PDF. La heredada (cuerpo 10 pt, líneas de ~105 caracteres)
 * es la de siempre; la legible (tras flag del backend, queja 2026-12-12
 * «muchísimo texto y pequeño») pone el cuerpo a 11,5 pt en una columna
 * de 392 pt (~74 caracteres/línea), interlineado 1,55, párrafos cortos
 * con blanco, tablas a 10 pt con relleno y gráficos grandes, aunque
 * salgan más páginas. Espeja `thesis_pdf_readability.py` del backend.
 */
export type PdfLayout = {
  readable: boolean;
  marginX: number;
  marginY: number;
  /** Ancho de la columna de texto (tablas/gráficos usan todo el ancho útil). */
  textWidth: number | null;
  bodyPt: number;
  lineGap: number;
  leadingRatio: number;
  tablePt: number;
  tablePadX: number;
  tablePadY: number;
  h1Pt: number;
  h2Pt: number;
  h3Pt: number;
  h4Pt: number;
  listPt: number;
  quotePt: number;
  codePt: number;
  chartHeight: number;
  chartPlotHeight: number;
  chartTitlePt: number;
  chartAxisPt: number;
  chartLabelPt: number;
  chartLegendPt: number;
  paragraphSpace: number;
  blankSpace: number;
  listSpace: number;
  headingMinRoom: number;
};

export const LEGACY_LAYOUT: PdfLayout = {
  readable: false, marginX: 56, marginY: 56, textWidth: null,
  bodyPt: 10, lineGap: 3, leadingRatio: 1.46,
  tablePt: 9.5, tablePadX: 6, tablePadY: 4,
  h1Pt: 22, h2Pt: 16, h3Pt: 11, h4Pt: 10,
  listPt: 10, quotePt: 9.5, codePt: 8.5,
  chartHeight: 196, chartPlotHeight: 128, chartTitlePt: 11,
  chartAxisPt: 7.5, chartLabelPt: 8, chartLegendPt: 8.5,
  paragraphSpace: 0.12, blankSpace: 0.3, listSpace: 0.14,
  headingMinRoom: HEADING_MIN_ROOM,
};

export const READABLE_LAYOUT: PdfLayout = {
  readable: true, marginX: 72, marginY: 64, textWidth: 392,
  bodyPt: 11.5, lineGap: 4.5, leadingRatio: 1.55,
  tablePt: 10, tablePadX: 9, tablePadY: 7,
  h1Pt: 26, h2Pt: 20, h3Pt: 13.5, h4Pt: 11.5,
  listPt: 11.5, quotePt: 11, codePt: 9.5,
  chartHeight: 272, chartPlotHeight: 184, chartTitlePt: 13,
  chartAxisPt: 9.5, chartLabelPt: 10, chartLegendPt: 10,
  paragraphSpace: 0.55, blankSpace: 0.35, listSpace: 0.32,
  headingMinRoom: 130,
};

/** Caracteres por línea estimados: Helvetica promedia ~0,457 em/carácter
 *  en castellano (medido con pdfkit sobre prosa real). */
export const AVG_CHAR_EM = 0.457;
export const MAX_CHARS_PER_PAGE = 3200;
export const MAX_PARAGRAPH_CHARS = 560;

export type ReadabilityReport = {
  ok: boolean;
  issues: string[];
  metrics: {
    bodyPt: number; tablePt: number; leadingRatio: number;
    lineChars: number; charsPerPage: number;
    headings2: number; headings3: number; longestParagraphChars: number;
  };
};

/** Parte un párrafo-muro en párrafos cortos por frases, sin tocar palabras. */
export function splitReadableParagraph(text: string, maxChars = MAX_PARAGRAPH_CHARS): string[] {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (clean.length <= maxChars) return clean ? [clean] : [];
  const sentences = clean.split(/(?<=[.!?…])\s+(?=[¿¡"«(A-ZÁÉÍÓÚÑ0-9])/u);
  const parts: string[] = [];
  let current = '';
  for (const sentence of sentences) {
    if (current && current.length + 1 + sentence.length > maxChars) {
      parts.push(current);
      current = sentence;
    } else {
      current = current ? `${current} ${sentence}` : sentence;
    }
  }
  if (current) parts.push(current);
  return parts;
}

/**
 * Puerta de legibilidad: fuente mínima de cuerpo/tablas, densidad máxima
 * de caracteres por página, jerarquía presente y longitud de línea. Si
 * no cumple, el PDF se rotula y no se presenta como informe profesional
 * (no bloquea la descarga ni oculta cifras).
 */
export function evaluatePdfReadability(
  markdown: string,
  layout: PdfLayout = READABLE_LAYOUT,
  pageWidth = 595.28,
  pageHeight = 841.89,
): ReadabilityReport {
  const contentWidth = pageWidth - layout.marginX * 2;
  const textWidth = layout.textWidth ?? contentWidth;
  const lineChars = textWidth / (layout.bodyPt * AVG_CHAR_EM);
  const linesPerPage = Math.floor(
    (pageHeight - layout.marginY * 2) / (layout.bodyPt * layout.leadingRatio),
  );
  const charsPerPage = Math.round(linesPerPage * lineChars);
  let headings2 = 0;
  let headings3 = 0;
  let longest = 0;
  let inFence = false;
  for (const line of markdown.split('\n')) {
    const trimmed = line.trim();
    if (trimmed.startsWith('```')) { inFence = !inFence; continue; }
    if (inFence || !trimmed) continue;
    if (trimmed.startsWith('## ')) headings2 += 1;
    else if (trimmed.startsWith('### ')) headings3 += 1;
    else if (/^(# |\||>|[-*] )/.test(trimmed)) continue;
    else {
      for (const part of splitReadableParagraph(trimmed)) {
        longest = Math.max(longest, part.length);
      }
    }
  }
  const issues: string[] = [];
  if (layout.bodyPt < 11) issues.push(`cuerpo a ${layout.bodyPt} pt (< 11 pt)`);
  if (layout.tablePt < 9.5) issues.push(`tablas a ${layout.tablePt} pt (< 9,5 pt)`);
  if (layout.leadingRatio < 1.45) issues.push(`interlineado ${layout.leadingRatio} (< 1,45)`);
  if (lineChars < 65 || lineChars > 75) {
    issues.push(`línea de ${Math.round(lineChars)} caracteres (fuera de 65-75)`);
  }
  if (charsPerPage > MAX_CHARS_PER_PAGE) {
    issues.push(`densidad de ${charsPerPage} caracteres/página (> ${MAX_CHARS_PER_PAGE})`);
  }
  if (headings2 < 3) issues.push(`jerarquía insuficiente: ${headings2} secciones (mínimo 3)`);
  if (headings2 >= 5 && headings3 === 0) {
    issues.push('sin subtítulos: secciones largas sin jerarquía interna');
  }
  if (longest > MAX_PARAGRAPH_CHARS) {
    issues.push(`párrafo de ${longest} caracteres sin corte de frase (máximo ${MAX_PARAGRAPH_CHARS})`);
  }
  return {
    ok: issues.length === 0,
    issues,
    metrics: {
      bodyPt: layout.bodyPt, tablePt: layout.tablePt,
      leadingRatio: layout.leadingRatio, lineChars: Math.round(lineChars * 10) / 10,
      charsPerPage, headings2, headings3, longestParagraphChars: longest,
    },
  };
}

export type MemoPdfOptions = {
  /** Idioma del pie de página. Por defecto castellano (las tesis no cambian). */
  locale?: 'es' | 'en';
  /** Portada profesional (KPIs + escenarios) antes del cuerpo. */
  cover?: boolean;
  /** Índice con páginas reales tras la portada (si hay secciones suficientes). */
  toc?: boolean;
  /** Maqueta legible; por defecto manda el flag del backend en los metadatos. */
  readable?: boolean;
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
  valuation_review?: 'missing_weights' | 'unreconciled';
  probabilities: { bear: number | null; base: number | null; bull: number | null };
  scores: {
    data_confidence: number;
    source_coverage: number;
    red_team: number;
    valuation_risk: number;
  };
  fingerprint: string | null;
  /** Puerta de completitud (backend, tras flag): ausente con el flag apagado. */
  completeness?: {
    complete: boolean;
    missing: string[];
    blocks: Record<string, 'present' | 'missing' | 'not_applicable'>;
    /** Barrido automático de descubrimiento (backend, tras su flag). */
    discovery_sweep?: {
      executed: boolean;
      scanned: Record<string, number>;
      truncated: string[];
      findings: Record<string, number>;
      gaps: string[];
    };
  };
  /** Legibilidad (backend, tras flag): ausente con el flag apagado. */
  readability?: { enabled: boolean; body_pt?: number; table_pt?: number };
};

const COMPLETENESS_LABELS: Record<string, { es: string; en: string }> = {
  verdict_scenarios: { es: 'veredicto y escenarios', en: 'verdict and scenarios' },
  finances: { es: 'finanzas', en: 'finances' },
  sources: { es: 'fuentes por afirmación', en: 'sources per claim' },
  milestones_bottlenecks: { es: 'hitos y cuellos de botella', en: 'milestones and bottlenecks' },
  risks_invalidation: { es: 'riesgos e invalidación', en: 'risks and invalidation' },
  position: { es: 'posición declarada', en: 'declared position' },
  discovery_sweep: {
    es: 'barrido automático (geografía, acuerdos/JV, últimas noticias)',
    en: 'automatic sweep (geography, agreements/JVs, latest news)',
  },
  // Bloques de calidad del estándar profesional (tras su flag en backend).
  quality_decision_card: { es: 'tarjeta de decisión (p. 1)', en: 'decision card (p. 1)' },
  quality_two_questions: {
    es: 'dos preguntas (empresa vs oportunidad)',
    en: 'two questions (company vs opportunity)',
  },
  quality_ev_equity_bridge: {
    es: 'puente EV→equity y dilución',
    en: 'EV→equity bridge and dilution',
  },
  quality_inline_citations: { es: 'citas inline por afirmación', en: 'inline citations per claim' },
  quality_kill_switches: {
    es: 'kill switches métrica+umbral+fuente+acción',
    en: 'kill switches metric+threshold+source+action',
  },
  quality_company_introduction: { es: 'introducción de la empresa', en: 'company introduction' },
  quality_history: { es: 'historia y promesa contra entrega', en: 'history and promise versus delivery' },
  quality_management_governance: { es: 'directivos y gobierno', en: 'management and governance' },
  quality_narrative_style: { es: 'prosa cohesionada, lógica antes que cifras', en: 'cohesive prose, logic before figures' },
  quality_moat_falsifiable: { es: 'foso falsable con erosión', en: 'falsifiable moat with erosion' },
  quality_premortem: { es: 'pre-mortem y contratesis mediocre', en: 'pre-mortem and mediocre counter-thesis' },
  quality_price_bands: { es: 'bandas de precio', en: 'price bands' },
  quality_sensitivity: {
    es: 'sensibilidad y cálculo inverso',
    en: 'sensitivity and reverse calculation',
  },
  quality_review_expiry: {
    es: 'calendario de revisión y caducidad',
    en: 'review calendar and expiry',
  },
  quality_portfolio_rule: { es: 'regla de cartera', en: 'portfolio rule' },
  quality_one_figure_consistency: {
    es: 'consistencia, una cifra por métrica',
    en: 'consistency, one figure per metric',
  },
  quality_verified_arithmetic: {
    es: 'aritmética verificada (sello Lean)',
    en: 'verified arithmetic (Lean seal)',
  },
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
      // Solo http(s) es enlace clicable en el PDF; otro esquema queda texto.
      tokens.push(/^https?:\/\//i.test(url) ? { text: label, url } : { text: label });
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
  opts: { x?: number; width?: number; lineGap?: number } = {},
) {
  tokens.forEach((token, index) => {
    const last = index === tokens.length - 1;
    doc
      .font(token.bold ? 'Helvetica-Bold' : token.italic ? 'Helvetica-Oblique' : 'Helvetica')
      .fontSize(size)
      .fillColor(token.url ? ACCENT_DARK : token.italic ? MUTED : color);
    const options: PDFKit.Mixins.TextOptions = {
      continued: !last,
      lineGap: opts.lineGap ?? 3,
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
  layout: PdfLayout = LEGACY_LAYOUT,
) {
  const plain = cells.map(plainCell);
  doc.font(header ? 'Helvetica-Bold' : 'Helvetica').fontSize(layout.tablePt);
  const rowHeight =
    Math.max(...plain.map((cell, i) => doc.heightOfString(cell.text, {
      width: widths[i] - layout.tablePadX * 2, lineGap: layout.readable ? 2 : 0,
    }))) + layout.tablePadY * 2;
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
      .fontSize(layout.tablePt)
      .fillColor(header ? '#ffffff' : cell.url ? ACCENT_DARK : INK)
      .text(cell.text, cx + layout.tablePadX, y + layout.tablePadY - 2, {
        width: widths[i] - layout.tablePadX * 2,
        lineGap: layout.readable ? 2 : 0,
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

/** Gráfico declarado en el memo: bloque cercado ```gerarai-chart con JSON. */
export type MemoChart = {
  type: 'bar' | 'line';
  title: string;
  labels: string[];
  /** null = punto sin dato: hueco en el gráfico, nunca barra/punto a cero. */
  series: Array<{ name: string; values: Array<number | null> }>;
  unit: string;
};

/**
 * Valida el JSON de un bloque gerarai-chart. Inválido = null y el bloque se
 * omite sin romper el documento: un gráfico mal declarado nunca tumba el PDF
 * ni se rellena con ceros.
 */
export function parseMemoChart(raw: string): MemoChart | null {
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!data || typeof data !== 'object') return null;
  const chart = data as Record<string, unknown>;
  if (chart.type !== 'bar' && chart.type !== 'line') return null;
  if (!Array.isArray(chart.labels) || chart.labels.length === 0) return null;
  const labels = chart.labels.map((label) => String(label));
  if (!Array.isArray(chart.series) || chart.series.length === 0) return null;
  const series: MemoChart['series'] = [];
  for (const item of chart.series) {
    if (!item || typeof item !== 'object') return null;
    const entry = item as Record<string, unknown>;
    if (!Array.isArray(entry.values) || entry.values.length !== labels.length) return null;
    // null es «sin dato» y viaja como hueco; cualquier otra cosa que no sea
    // un número finito (o su texto numérico) invalida el bloque. Antes
    // Number(null)/Number('') daban 0 y el PDF pintaba un cero inventado.
    const values: Array<number | null> = [];
    for (const value of entry.values) {
      if (value === null) { values.push(null); continue; }
      const parsed = typeof value === 'number'
        ? value
        : typeof value === 'string' && value.trim() !== '' ? Number(value) : Number.NaN;
      if (!Number.isFinite(parsed)) return null;
      values.push(parsed);
    }
    series.push({ name: String(entry.name ?? ''), values });
  }
  // Sin ningún punto con dato no hay gráfico que pintar: se omite el bloque
  // en vez de dibujar ejes sobre ceros inventados.
  if (series.every((entry) => entry.values.every((value) => value === null))) return null;
  return {
    type: chart.type,
    title: typeof chart.title === 'string' ? chart.title : '',
    labels,
    series,
    unit: typeof chart.unit === 'string' ? chart.unit : '',
  };
}

const CHART_COLORS = [ACCENT, '#2563eb', BEAR, BULL, '#9333ea', '#0891b2'];

/** Número de eje/etiqueta en es-ES (o en-US), sin decimales de relleno. */
function fmtChartValue(value: number, unit: string, locale: 'es' | 'en'): string {
  const text = new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', {
    maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2,
  }).format(value);
  return unit ? `${text} ${unit}` : text;
}

/** Pinta un gráfico de barras o líneas con ejes, etiquetas y leyenda. */
function renderChart(
  doc: PDFKit.PDFDocument,
  chart: MemoChart,
  left: number,
  width: number,
  locale: 'es' | 'en',
  layout: PdfLayout = LEGACY_LAYOUT,
) {
  const height = layout.chartHeight;
  if (doc.y + height > doc.page.height - doc.page.margins.bottom) doc.addPage();
  const top = doc.y;
  if (chart.title) {
    doc.font('Helvetica-Bold').fontSize(layout.chartTitlePt).fillColor(INK)
      .text(chart.title, left, top, { width });
  }
  const plotX = left + 58;
  const plotW = width - 70;
  const plotY = top + (chart.title ? (layout.readable ? 30 : 24) : 6);
  const plotH = layout.chartPlotHeight;
  const all = chart.series.flatMap((entry) => entry.values.filter((value): value is number => value !== null));
  let lo = Math.min(0, ...all);
  let hi = Math.max(0, ...all);
  if (hi === lo) hi = lo + 1;
  const pad = (hi - lo) * 0.08;
  hi += pad;
  if (lo < 0) lo -= pad;
  const yFor = (value: number) => plotY + plotH - ((value - lo) / (hi - lo)) * plotH;

  // Rejilla horizontal + etiquetas del eje Y.
  for (let i = 0; i <= 4; i += 1) {
    const value = lo + ((hi - lo) * i) / 4;
    const y = yFor(value);
    doc.moveTo(plotX, y).lineTo(plotX + plotW, y).lineWidth(0.4).strokeColor(RULE).stroke();
    doc.font('Helvetica').fontSize(layout.chartAxisPt).fillColor(MUTED)
      .text(fmtChartValue(value, chart.unit, locale), left, y - 4, { width: 52, align: 'right' });
  }
  // Eje cero destacado cuando hay negativos.
  if (lo < 0) {
    doc.moveTo(plotX, yFor(0)).lineTo(plotX + plotW, yFor(0))
      .lineWidth(0.8).strokeColor(MUTED).stroke();
  }

  const groupW = plotW / chart.labels.length;
  if (chart.type === 'bar') {
    const barW = Math.min(layout.readable ? 46 : 34, (groupW * 0.72) / chart.series.length);
    chart.labels.forEach((label, gi) => {
      const groupX = plotX + gi * groupW + (groupW - barW * chart.series.length) / 2;
      chart.series.forEach((entry, si) => {
        const value = entry.values[gi];
        const x = groupX + si * barW;
        if (value === null) {
          // Hueco declarado: sin barra y, en serie única, «N/D» donde iría
          // la cifra (nunca una barra a cero que parezca un dato).
          if (chart.series.length === 1) {
            doc.font('Helvetica-Bold').fontSize(layout.chartAxisPt).fillColor(MUTED).text(
              naFor(locale), x - 8, yFor(0) - 11,
              { width: barW + 16, align: 'center' },
            );
          }
          return;
        }
        const y = yFor(Math.max(value, 0));
        const h = Math.max(1, Math.abs(yFor(value) - yFor(0)));
        doc.rect(x + 1, value >= 0 ? y : yFor(0), barW - 2, h)
          .fill(CHART_COLORS[si % CHART_COLORS.length]);
        if (chart.series.length === 1) {
          doc.font('Helvetica-Bold').fontSize(layout.chartAxisPt).fillColor(INK).text(
            fmtChartValue(value, '', locale),
            x - 8,
            (value >= 0 ? y : yFor(0) + h) + (value >= 0 ? -11 : 3),
            { width: barW + 16, align: 'center' },
          );
        }
      });
      doc.font('Helvetica').fontSize(layout.chartLabelPt).fillColor(MUTED).text(
        label, plotX + gi * groupW, plotY + plotH + 5,
        { width: groupW, align: 'center', lineBreak: false, ellipsis: true },
      );
    });
  } else {
    chart.series.forEach((entry, si) => {
      const color = CHART_COLORS[si % CHART_COLORS.length];
      // La línea se corta en los huecos: unir a través de un null (o bajar
      // a cero) inventaría el tramo que falta.
      let penDown = false;
      entry.values.forEach((value, gi) => {
        if (value === null) { penDown = false; return; }
        const x = plotX + gi * groupW + groupW / 2;
        const y = yFor(value);
        if (!penDown) doc.moveTo(x, y);
        else doc.lineTo(x, y);
        penDown = true;
      });
      doc.lineWidth(1.8).strokeColor(color).stroke();
      entry.values.forEach((value, gi) => {
        if (value === null) return;
        const x = plotX + gi * groupW + groupW / 2;
        doc.circle(x, yFor(value), 2.6).fill(color);
      });
    });
    chart.labels.forEach((label, gi) => {
      doc.font('Helvetica').fontSize(layout.chartLabelPt).fillColor(MUTED).text(
        label, plotX + gi * groupW, plotY + plotH + 5,
        { width: groupW, align: 'center', lineBreak: false, ellipsis: true },
      );
    });
  }

  // Leyenda (solo si aporta: varias series o serie con nombre).
  const legendY = plotY + plotH + (layout.readable ? 28 : 22);
  if (chart.series.length > 1 || chart.series[0]?.name) {
    let lx = plotX;
    chart.series.forEach((entry, si) => {
      const name = entry.name || `${locale === 'en' ? 'Series' : 'Serie'} ${si + 1}`;
      doc.rect(lx, legendY + 1, 10, 7).fill(CHART_COLORS[si % CHART_COLORS.length]);
      doc.font('Helvetica').fontSize(layout.chartLegendPt).fillColor(INK)
        .text(name, lx + 14, legendY, { lineBreak: false });
      lx += 14 + doc.widthOfString(name) + 18;
    });
  }
  doc.y = top + height;
  doc.x = left;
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

/** Margen (V-P)/V para el PDF: misma banda 0,2x-5x y suelo «≤ -100 %» que
 *  la web (marginOfSafetyDisplay); fuera de banda, pendiente/N/D, nunca
 *  un -776 % impreso como cifra normal. */
const fmtMargin = (value: number | null, locale: 'es' | 'en') => {
  if (value === null || !Number.isFinite(value) || value < -4 * (1 + 1e-9) || value > 0.8 * (1 + 1e-9)) {
    return locale === 'en' ? 'pending' : 'pendiente';
  }
  return value < -1 ? `≤ ${fmtPct(-1, locale)}` : fmtPct(value, locale);
};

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

// Durante despliegues escalonados el memo puede venir sin motivo explícito.
// Los pesos nulos antiguos podrían estar ausentes O descartados por descuadre.
function coverReview(meta: ThesisPdfMetadata) {
  if (meta.draft) return null;
  if (meta.valuation_review) return meta.valuation_review;
  const p = meta.probabilities;
  if (p?.bear == null || p.base == null || p.bull == null) return 'unverified';
  if (!probabilitiesFootToExpected(p, meta, meta.expected)
      || Math.abs(p.bear + p.base + p.bull - 1) > 1e-12
      || meta.bear == null || meta.base == null || meta.bull == null
      || meta.bear > meta.base || meta.base > meta.bull) return 'unreconciled';
  return null;
}

/** Portada: marca, empresa, veredicto, KPIs, escenarios y aviso legal. */
function renderCover(
  doc: PDFKit.PDFDocument,
  title: string,
  meta: ThesisPdfMetadata | null,
  locale: 'es' | 'en',
  layout: PdfLayout = LEGACY_LAYOUT,
  readability: ReadabilityReport | null = null,
) {
  const left = doc.page.margins.left;
  const width = doc.page.width - left - doc.page.margins.right;
  const en = locale === 'en';
  // Reserva sitio para la huella al coincidir avisos de legibilidad y completitud.
  const compact = meta?.completeness?.complete === false && readability?.ok === false;
  doc.y = compact ? layout.marginY : 72;
  doc.font('Helvetica-Bold').fontSize(11).fillColor(ACCENT).text('GERARAI', left, doc.y, {
    characterSpacing: 3,
  });
  doc.moveDown(0.4);
  doc
    .font('Helvetica')
    .fontSize(layout.readable ? 11 : 10)
    .fillColor(MUTED)
    .text(en ? 'Investment thesis memo' : 'Memo de tesis de inversión', left, doc.y);
  doc.moveDown(compact ? 0.4 : 1.6);
  if (meta) {
    doc.font('Display').fontSize(compact ? 28 : 34).fillColor(INK).text(meta.ticker, left, doc.y, {
      lineGap: 2,
      ...SIN_LIGADURAS,
    });
    doc.moveDown(0.15);
    doc.font('Display').fontSize(compact ? 16 : 19).fillColor(MUTED).text(meta.name, left, doc.y, {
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
  doc.moveDown(compact ? 0.4 : 0.9);

  if (meta) {
    // Puerta de completitud: incompleto se rotula en portada, antes que el
    // rating; las cifras publicadas no se ocultan (son las de la ficha),
    // pero el documento no se presenta como informe profesional completo.
    const incomplete = meta.completeness !== undefined && !meta.completeness.complete;
    const unreadable = readability !== null && !readability.ok;
    const review = coverReview(meta);
    const chips = [
      incomplete ? (en ? 'Incomplete report' : 'Informe incompleto') : null,
      meta.draft ? (en ? 'Draft' : 'Borrador') : review ? null : meta.rating,
      meta.status,
      `${en ? 'Version' : 'Versión'} ${meta.version}`,
      fmtDate(meta.generated_at, locale),
      unreadable ? (en ? 'Readability not verified' : 'Legibilidad no verificada') : null,
    ].filter(Boolean) as string[];
    let cx = left;
    const cy = doc.y;
    doc.font('Helvetica-Bold').fontSize(layout.readable ? 10 : 9.5);
    for (const chip of chips) {
      const w = doc.widthOfString(chip) + 18;
      if (cx + w > left + width) break;
      doc.roundedRect(cx, cy, w, 20, 10).fill(ZEBRA);
      doc.fillColor(ACCENT_DARK).text(chip, cx, cy + 5.5, { width: w, align: 'center' });
      cx += w + 8;
    }
    doc.y = cy + 34;

    if (incomplete) {
      // El listado completo ya va en el cuerpo. No desbordar la portada con
      // claves técnicas ni relegar el aviso legal a otra página.
      const missing = meta.completeness?.missing ?? [];
      const examples = missing.map((key) => COMPLETENESS_LABELS[key]?.[en ? 'en' : 'es'])
        .filter(Boolean).slice(0, 3).join(', ');
      const detail = !unreadable && examples ? ` (${examples}${missing.length > 3 ? '…' : ''})` : '';
      const warning = en
        ? `Pending checks: ${missing.length}${detail}. See details in the report.`
        : `Controles pendientes: ${missing.length}${detail}. Ver detalle en el informe.`;
      doc.font('Helvetica-Bold').fontSize(layout.readable ? 10.5 : 9.5).fillColor(INK)
        .text(warning, left, doc.y, { width, lineGap: 2 });
      doc.moveDown(0.8);
    }
    if (unreadable) {
      const warning = en
        ? `Readability not verified (${readability.issues.join('; ')}).`
        : `Legibilidad no verificada (${readability.issues.join('; ')}).`;
      doc.font('Helvetica-Bold').fontSize(layout.readable ? 10.5 : 9.5).fillColor(INK)
        .text(warning, left, doc.y, { width, lineGap: layout.readable ? 4 : 2 });
      doc.moveDown(0.8);
    }

    if (review) {
      const reason = review === 'missing_weights'
        ? en ? 'Missing weights for this version’s scenarios.' : 'Faltan pesos de escenario en esta versión.'
        : review === 'unreconciled'
          ? en ? 'The stored weights, scenarios and expected value do not reconcile.'
            : 'Los pesos, escenarios y valor esperado de esta versión no cuadran.'
          : en ? 'The original weights cannot be verified.' : 'Los pesos originales no se pueden verificar.';
      doc.font('Helvetica-Bold').fontSize(14).fillColor(WARN_INK)
        .text(en ? 'Valuation under review' : 'Valoración en revisión', left, doc.y, { width });
      doc.moveDown(0.35);
      doc.font('Helvetica').fontSize(11).fillColor(INK).text(reason, left, doc.y, { width });
      if (Number.isFinite(meta.expected)) {
        const label = en ? 'Historical expected value' : 'Valor esperado histórico';
        doc.moveDown(0.35);
        doc.font('Helvetica-Bold').fontSize(11)
          .text(`${label}: ${fmtMoney(meta.expected, meta.currency, locale)}`, left, doc.y, { width });
      }
      doc.moveDown(0.8);
    } else if (!meta.draft) {
      // Caja de veredicto: rating + esperado frente a precio + margen.
      const vsPrice =
        meta.expected !== null && meta.price !== null && meta.price !== 0
          ? meta.expected / meta.price - 1
          : null;
      const verdictY = doc.y;
      doc.roundedRect(left, verdictY, width, 56, 6).fill(ACCENT);
      doc.font('Helvetica-Bold').fontSize(8.5).fillColor('#ccfbf1')
        .text((en ? 'Verdict' : 'Veredicto').toUpperCase(), left + 14, verdictY + 9);
      doc.font('Display').fontSize(19).fillColor('#ffffff')
        .text(meta.rating ?? (en ? 'no rating' : 'sin rating'), left + 14, verdictY + 21, {
          width: width * 0.34, ...SIN_LIGADURAS,
        });
      const verdictLines = [
        `${en ? 'Expected' : 'Esperado'} ${fmtMoney(meta.expected, meta.currency, locale)}` +
          ` ${en ? 'vs price' : 'frente a precio'} ${fmtMoney(meta.price, meta.currency, locale)}` +
          (vsPrice !== null && vsPrice >= -0.8 * (1 + 1e-9) && vsPrice <= 4 * (1 + 1e-9) ? ` (${fmtPct(vsPrice, locale)})` : ''),
        `${en ? 'Margin of safety' : 'Margen de seguridad'} ${fmtMargin(meta.margin_of_safety, locale)} (V - P) / V`,
      ];
      verdictLines.forEach((line, i) => {
        doc.font(i === 0 ? 'Helvetica-Bold' : 'Helvetica').fontSize(10).fillColor('#ffffff')
          .text(line, left + width * 0.38, verdictY + 14 + i * 18, { width: width * 0.58 });
      });
      doc.y = verdictY + 68;

      // KPIs ampliados: precio/esperado/margen + bajista/base/alcista con
      // su probabilidad. Sin cifras (borrador) no se llega aquí.
      const priceDate = fmtDate(meta.price_as_of, locale);
      const weight = new Intl.NumberFormat(en ? 'en-US' : 'es-ES', {
        style: 'percent', maximumFractionDigits: 4,
      });
      const probNote = (prob: number | null) =>
        prob !== null ? `${weight.format(prob)} ${en ? 'probability' : 'de probabilidad'}` : '';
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
          fmtMargin(meta.margin_of_safety, locale),
          '(V - P) / V',
        ],
        [en ? 'Bear' : 'Bajista', fmtMoney(meta.bear, meta.currency, locale), probNote(meta.probabilities.bear)],
        ['Base', fmtMoney(meta.base, meta.currency, locale), probNote(meta.probabilities.base)],
        [en ? 'Bull' : 'Alcista', fmtMoney(meta.bull, meta.currency, locale), probNote(meta.probabilities.bull)],
      ];
      const cardW = (width - 16) / 3;
      const cardY = doc.y;
      kpis.forEach(([label, value, note], i) => {
        const x = left + (i % 3) * (cardW + 8);
        const y = cardY + Math.floor(i / 3) * 60;
        doc.roundedRect(x, y, cardW, 52, 6).fill(ZEBRA);
        doc.font('Helvetica-Bold').fontSize(8).fillColor(MUTED)
          .text(label.toUpperCase(), x + 10, y + 8, { width: cardW - 20 });
        doc.font('Display').fontSize(16).fillColor(INK)
          .text(value, x + 10, y + 20, { width: cardW - 20, ...SIN_LIGADURAS });
        doc.font('Helvetica').fontSize(8).fillColor(MUTED)
          .text(note, x + 10, y + 40, { width: cardW - 20 });
      });
      doc.y = cardY + 128;

      // Barra de rango bajista–alcista con marcador de precio y esperado.
      const rangeValues = [meta.bear, meta.base, meta.bull, meta.expected, meta.price]
        .filter((v): v is number => v !== null);
      if (meta.bear !== null && meta.bull !== null && rangeValues.length >= 3) {
        doc.font('Helvetica-Bold').fontSize(10).fillColor(INK)
          .text(en ? 'Bear–bull range' : 'Rango bajista–alcista', left, doc.y);
        doc.moveDown(0.9);
        const barY = doc.y;
        const lo = Math.min(...rangeValues);
        const hi = Math.max(...rangeValues);
        const pad = (hi - lo || Math.abs(hi) || 1) * 0.06;
        const scale = (v: number) => left + ((v - (lo - pad)) / (hi - lo + pad * 2)) * width;
        doc.roundedRect(left, barY, width, 10, 5).fill(RULE);
        doc.roundedRect(scale(meta.bear), barY, Math.max(4, scale(meta.bull) - scale(meta.bear)), 10, 5)
          .fill('#5eead4');
        const tick = (value: number | null, color: string, label: string, above: boolean) => {
          if (value === null) return;
          const x = scale(value);
          doc.moveTo(x, barY - 5).lineTo(x, barY + 15).lineWidth(2).strokeColor(color).stroke();
          const text = `${label} ${fmtMoney(value, meta.currency, locale)}`;
          doc.font('Helvetica-Bold').fontSize(8).fillColor(color);
          const w = doc.widthOfString(text);
          doc.text(text, Math.max(left, Math.min(x - w / 2, left + width - w)), above ? barY - 18 : barY + 19);
        };
        tick(meta.price, INK, en ? 'price' : 'precio', true);
        tick(meta.expected, ACCENT_DARK, en ? 'expected' : 'esperado', false);
        const endLabel = (value: number, label: string, align: 'left' | 'right') => {
          doc.font('Helvetica').fontSize(8.5).fillColor(MUTED).text(
            `${label} ${fmtMoney(value, meta.currency, locale)}`,
            align === 'left' ? left : left + width - 150,
            barY + 34,
            { width: 150, align },
          );
        };
        endLabel(meta.bear, en ? 'Bear' : 'Bajista', 'left');
        endLabel(meta.bull, en ? 'Bull' : 'Alcista', 'right');
        if (meta.base !== null) {
          doc.font('Helvetica').fontSize(8.5).fillColor(MUTED).text(
            `Base ${fmtMoney(meta.base, meta.currency, locale)}`,
            Math.max(left, Math.min(scale(meta.base) - 60, left + width - 120)),
            barY + 34,
            { width: 120, align: 'center' },
          );
        }
        doc.y = barY + 52;
      }
    }

    if (!meta.draft) {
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
          .text(score === 0 ? (en ? 'no data' : 'sin dato') : `${score}/100`,
            x + half - 52, y, { width: 52, align: 'right' });
        doc.roundedRect(x, y + 12, half, 5, 2).fill(RULE);
        doc.roundedRect(x, y + 12, (Math.max(0, Math.min(100, score)) / 100) * half, 5, 2)
          .fill(ACCENT);
      });
      doc.y = scoresY + 56;
    }
  }

  // Aviso legal visible en portada, no escondido en el pie.
  const boxY = Math.max(doc.y + 14, doc.page.height - 168);
  doc.roundedRect(left, boxY, width, 74, 6).fill(WARN_BG);
  doc.font('Helvetica-Bold').fontSize(9.5).fillColor(WARN_INK).text(
    en ? 'Not financial advice' : 'No es asesoramiento financiero',
    left + 14,
    boxY + 12,
  );
  doc.font('Helvetica').fontSize(layout.readable ? 10 : 9).fillColor(WARN_INK).text(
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
  layout: PdfLayout = LEGACY_LAYOUT,
) {
  const left = doc.page.margins.left;
  const width = doc.page.width - left - doc.page.margins.right;
  doc.font('Display').fontSize(layout.readable ? 24 : 22).fillColor(INK)
    .text(locale === 'en' ? 'Contents' : 'Índice', left, doc.y, { ...SIN_LIGADURAS });
  doc.moveDown(0.3);
  doc.moveTo(left, doc.y).lineTo(left + width, doc.y).lineWidth(0.75).strokeColor(ACCENT).stroke();
  doc.moveDown(0.8);
  let sectionNumber = 0;
  for (const heading of headings) {
    if (doc.y > doc.page.height - doc.page.margins.bottom - 24) doc.addPage();
    const indent = heading.level === 3 ? 18 : 0;
    const y = doc.y;
    if (heading.level === 2) sectionNumber += 1;
    const label = heading.level === 2 ? `${sectionNumber}. ${heading.title}` : heading.title;
    doc
      .font(heading.level === 2 ? 'Helvetica-Bold' : 'Helvetica')
      .fontSize(heading.level === 2 ? (layout.readable ? 11.5 : 10.5) : (layout.readable ? 10.5 : 9.5))
      .fillColor(INK)
      .text(label, left + indent, y, { width: width - indent - 44, lineBreak: false, ellipsis: true });
    doc.font('Helvetica').fontSize(10).fillColor(MUTED)
      .text(String(heading.page - pageOffset), left + width - 40, y, { width: 40, align: 'right' });
    doc.y = y + (heading.level === 2 ? (layout.readable ? 27 : 22) : (layout.readable ? 23 : 18));
  }
}

async function renderMemo(
  markdown: string,
  options: MemoPdfOptions,
  tocHeadings: Heading[] | null,
): Promise<RenderResult> {
  const locale = options.locale === 'en' ? 'en' : 'es';
  const { metadata, markdown: body } = extractPdfMetadata(markdown);
  const readable = options.readable ?? metadata?.readability?.enabled === true;
  const layout = readable ? READABLE_LAYOUT : LEGACY_LAYOUT;
  const readability = readable ? evaluatePdfReadability(body, layout) : null;
  const title = body.split('\n')[0]?.replace(/^#\s*/, '') ?? 'Tesis';
  const doc = new PDFDocument({
    size: 'A4',
    // bufferPages: cabecera/pie se escriben al final en todas las paginas.
    bufferPages: true,
    margins: { top: layout.marginY, bottom: layout.marginY, left: layout.marginX, right: layout.marginX },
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

  const contentWidth = doc.page.width - layout.marginX * 2;
  const left = doc.page.margins.left;
  const textWidth = layout.textWidth ?? contentWidth;
  const textLeft = left + (contentWidth - textWidth) / 2;
  const headings: Heading[] = [];
  let outlineSection: PDFKit.PDFOutline | null = null;
  const currentPage = () => doc.bufferedPageRange().start + doc.bufferedPageRange().count;

  let coverPages = 0;
  if (options.cover) {
    renderCover(doc, title, metadata, locale, layout, readability);
    coverPages = 1;
    doc.addPage();
  }
  if (options.toc && tocHeadings && tocHeadings.length >= 3) {
    renderToc(doc, tocHeadings, locale, coverPages, layout);
    doc.addPage();
  }

  if (readability && !readability.ok && !options.cover) {
    const warning = locale === 'en'
      ? `Readability not verified (${readability.issues.join('; ')}). ` +
        'This is not presented as a complete professional report.'
      : `Legibilidad no verificada (${readability.issues.join('; ')}). ` +
        'No se presenta como informe profesional completo.';
    doc.font('Helvetica-Bold').fontSize(10.5);
    const height = doc.heightOfString(warning, { width: textWidth - 24, lineGap: 4 }) + 14;
    const y = doc.y;
    doc.rect(textLeft, y - 2, textWidth, height).fill(WARN_BG);
    doc.rect(textLeft, y - 2, 3, height).fill(WARN_INK);
    doc.fillColor(WARN_INK).text(warning, textLeft + 12, y + 5, { width: textWidth - 24, lineGap: 4 });
    doc.y = y + height + 10;
    doc.x = left;
  }

  const lines = body.split('\n');
  let i = 0;
  let firstTitle = true;
  while (i < lines.length) {
    const rawLine = lines[i];
    const line = rawLine.trimEnd();
    if (line.startsWith('```')) {
      const isChart = line.trim() === '```gerarai-chart';
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trimEnd().startsWith('```')) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1;
      if (isChart) {
        // Gráfico declarado: válido se pinta; inválido se omite sin romper.
        const chart = parseMemoChart(code.join('\n'));
        if (chart) renderChart(doc, chart, left, contentWidth, locale, layout);
        continue;
      }
      for (const codeLine of code) {
        if (doc.y > doc.page.height - doc.page.margins.bottom - 16) doc.addPage();
        const y = doc.y;
        const codeH = layout.readable ? 16 : 13;
        doc.rect(left, y - 1, contentWidth, codeH).fill(ZEBRA);
        doc.font('Courier').fontSize(layout.codePt).fillColor(INK)
          .text(codeLine || ' ', left + 6, y + 1, { width: contentWidth - 12, lineBreak: false, ellipsis: true });
        doc.y = y + codeH;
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
        doc.font(bold ? 'Helvetica-Bold' : 'Helvetica').fontSize(layout.tablePt);
        return (
          Math.max(
            ...cells.map((cell, c) =>
              doc.heightOfString(plainCell(cell).text, {
                width: widths[c] - layout.tablePadX * 2,
                lineGap: layout.readable ? 2 : 0,
              }),
            ),
          ) + layout.tablePadY * 2
        );
      };
      if (header) {
        if (doc.y + rowHeight(header, true) + (bodyRows[0] ? rowHeight(bodyRows[0], false) : 0) > bottom()) {
          doc.addPage();
        }
        tableRow(doc, header, widths, left, true, false, layout);
      }
      bodyRows.forEach((row, index) => {
        if (doc.y + rowHeight(row, false) > bottom()) {
          doc.addPage();
          // La cabecera se repite: una tabla partida nunca queda sin contexto.
          if (header) tableRow(doc, header, widths, left, true, false, layout);
        }
        tableRow(doc, row, widths, left, false, index % 2 === 1, layout);
      });
      doc.moveDown(layout.readable ? 0.8 : 0.5);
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
      doc.font('Display').fontSize(layout.h1Pt).fillColor(INK)
        .text(line.slice(2), textLeft, doc.y, { width: textWidth, lineGap: layout.readable ? 3 : 2, ...SIN_LIGADURAS });
      doc.moveDown(0.2);
      doc.moveTo(textLeft, doc.y).lineTo(textLeft + textWidth, doc.y).lineWidth(0.75).strokeColor(ACCENT).stroke();
      doc.moveDown(layout.readable ? 0.8 : 0.5);
    } else if (line.startsWith('## ')) {
      // Un título de sección nunca queda solo al pie de página.
      if (doc.y > doc.page.height - doc.page.margins.bottom - layout.headingMinRoom) doc.addPage();
      doc.moveDown(layout.readable ? 1.1 : 0.8);
      const heading = plainCell(line.slice(3)).text;
      headings.push({ title: heading, level: 2, page: currentPage() });
      outlineSection = doc.outline.addItem(heading);
      doc.font('Display').fontSize(layout.h2Pt).fillColor(ACCENT)
        .text(heading, textLeft, doc.y, { width: textWidth, lineGap: layout.readable ? 3 : 2, ...SIN_LIGADURAS });
      doc.moveDown(layout.readable ? 0.45 : 0.25);
    } else if (line.startsWith('### ') || line.startsWith('#### ')) {
      const level4 = line.startsWith('#### ');
      if (doc.y > doc.page.height - doc.page.margins.bottom - (layout.readable ? 76 : 54)) doc.addPage();
      doc.moveDown(layout.readable ? 0.8 : 0.5);
      const heading = plainCell(line.slice(level4 ? 5 : 4)).text;
      if (!level4) {
        headings.push({ title: heading, level: 3, page: currentPage() });
        (outlineSection ?? doc.outline).addItem(heading);
      }
      doc.font('Helvetica-Bold').fontSize(level4 ? layout.h4Pt : layout.h3Pt).fillColor(INK)
        .text(heading, textLeft, doc.y, { width: textWidth, lineGap: layout.readable ? 3 : 2 });
      doc.moveDown(layout.readable ? 0.35 : 0.15);
    } else if (/^\s*[-*] /.test(line) || /^\s*\d+[.)] /.test(line)) {
      const indentMatch = line.match(/^(\s*)/)?.[1].length ?? 0;
      const level = Math.min(3, Math.floor(indentMatch / 2));
      const numbered = line.trimStart().match(/^(\d+[.)])\s+(.*)$/);
      const marker = numbered ? numbered[1] : '•';
      const content = numbered ? numbered[2] : line.trimStart().slice(2);
      const x = textLeft + 12 + level * 16;
      // Marcador y texto juntos: si el item no cabe al pie, salta entero
      // (antes el marcador quedaba solo en una pagina casi en blanco).
      if (doc.y > doc.page.height - doc.page.margins.bottom - (layout.readable ? 44 : 34)) doc.addPage();
      const y = doc.y;
      doc.font('Helvetica').fontSize(layout.listPt).fillColor(ACCENT).text(marker, x, y, { width: 16 });
      doc.y = y;
      writeInline(doc, parseInline(content), layout.listPt, INK, {
        x: x + 16, width: textWidth - 28 - level * 16, lineGap: layout.lineGap,
      });
      doc.x = left;
      doc.moveDown(layout.listSpace);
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
        doc.font('Helvetica').fontSize(layout.quotePt);
        const height = doc.heightOfString(plainCell(text).text, {
          width: textWidth - 24, lineGap: layout.readable ? layout.lineGap : 0,
        }) + (layout.readable ? 12 : 6);
        if (doc.y + height > doc.page.height - doc.page.margins.bottom) doc.addPage();
        const y = doc.y;
        doc.rect(textLeft, y - 2, textWidth, height).fill(WARN_BG);
        doc.rect(textLeft, y - 2, 3, height).fill(WARN_INK);
        doc.y = y + (layout.readable ? 4 : 1);
        writeInline(doc, parseInline(text), layout.quotePt, WARN_INK, {
          x: textLeft + 12, width: textWidth - 24, lineGap: layout.lineGap,
        });
        doc.y = Math.max(doc.y, y + height);
        doc.x = left;
      }
      doc.moveDown(layout.readable ? 0.6 : 0.35);
    } else if (line === '---') {
      doc.moveDown(layout.readable ? 0.9 : 0.6);
      doc.moveTo(textLeft, doc.y).lineTo(textLeft + textWidth, doc.y).lineWidth(0.5).strokeColor(RULE).stroke();
      doc.moveDown(layout.readable ? 0.9 : 0.6);
    } else if (line.trim() !== '') {
      // Legible: el párrafo-muro se parte por frases con blanco entre
      // partes (mismas palabras, otra respiración). Heredado: tal cual.
      const parts = layout.readable ? splitReadableParagraph(line) : [line];
      for (const part of parts) {
        writeInline(doc, parseInline(part), layout.bodyPt, INK, {
          x: textLeft, width: textWidth, lineGap: layout.lineGap,
        });
        doc.x = left;
        doc.moveDown(layout.paragraphSpace);
      }
    } else {
      doc.moveDown(layout.blankSpace);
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
      doc.font('Helvetica').fontSize(layout.readable ? 9 : 8).fillColor(MUTED)
        .text(header, left, 34, { width: contentWidth - 70, lineBreak: false, ellipsis: true });
      doc.font('Helvetica-Bold').fontSize(layout.readable ? 9 : 8).fillColor(ACCENT)
        .text('GERARAI', left, 34, { width: contentWidth, align: 'right', lineBreak: false });
      doc.moveTo(left, 48).lineTo(left + contentWidth, 48).lineWidth(0.4).strokeColor(RULE).stroke();
    }
    const bottom = doc.page.height - 40;
    doc.font('DisplayItalic').fontSize(layout.readable ? 9.5 : 9).fillColor(MUTED).text(FOOTER_TEXT[locale], left, bottom, {
      width: contentWidth, align: 'left', lineBreak: false, ...SIN_LIGADURAS,
    });
    const shown = options.cover ? p : p + 1;
    const shownTotal = options.cover ? total - 1 : total;
    const footerDate = fmtDate(metadata?.generated_at ?? new Date().toISOString(), locale);
    doc.font('Helvetica').fontSize(layout.readable ? 9.5 : 9).fillColor(MUTED).text(
      `${footerDate ? `${footerDate} · ` : ''}${shown} / ${shownTotal}`,
      left, bottom, { width: contentWidth, align: 'right', lineBreak: false },
    );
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
