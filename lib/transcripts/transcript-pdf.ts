import path from 'node:path';
import { readFileSync } from 'node:fs';

import PDFDocument from 'pdfkit';

import type { TranscriptPayload, TranscriptTurn } from './fetch-transcript';
import esResearch from '../i18n/messages/es/research.json' with { type: 'json' };

/**
 * PDF limpio de una transcripcion oficial de earnings: cabecera con titulo,
 * ticker y periodo; turnos con hablante en negrita y rol atenuado; pie con
 * la fuente oficial. Misma tipografia de marca que el memo de tesis
 * (Instrument Serif, OFL) y Helvetica para el cuerpo. Sin proveedores
 * externos: pdfkit corre en el route handler.
 */

const FONT_DIR = path.join(process.cwd(), 'app', 'fonts');
const DISPLAY = readFileSync(path.join(FONT_DIR, 'InstrumentSerif-Regular.ttf'));
const DISPLAY_ITALIC = readFileSync(path.join(FONT_DIR, 'InstrumentSerif-Italic.ttf'));

const INK = '#111827';
const MUTED = '#6b7280';
const ACCENT = '#0f766e';
const RULE = '#d1d5db';

/** Sin ligaduras OpenType en la tipografia de marca (ver memo-pdf.ts). */
const SIN_LIGADURAS = {
  features: { liga: false } as unknown as never[],
} as const;

/**
 * Helvetica en pdfkit escribe WinAnsi (CP1252): un caracter fuera de ese
 * alfabeto (p.ej. un simbolo matematico o una flecha) sale corrupto en el
 * PDF. Se sustituye por un equivalente legible y el resto de no
 * representables cae a "?".
 */
const WINANSI_EQUIV: Record<string, string> = {
  '\u2265': '>=',
  '\u2264': '<=',
  '\u2192': '->',
  '\u2190': '<-',
  '\u2194': '<->',
  '\u2260': '!=',
  '\u2248': '~=',
  '\u2212': '-',
  '\u2010': '-',
  '\u2011': '-',
  '\u2713': 'v',
  '\u2717': 'x',
};

// CP1252: ASCII imprimible, Latin-1 (0xA0-0xFF) y estos extras de 0x80-0x9F.
const CP1252_EXTRA = new Set(
  Array.from('\u20ac\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152\u017d\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\u017e\u0178'),
);

export function winAnsiSafe(text: string): string {
  let out = '';
  for (const ch of text) {
    const equiv = WINANSI_EQUIV[ch];
    if (equiv !== undefined) {
      out += equiv;
      continue;
    }
    const code = ch.codePointAt(0) ?? 0;
    if (ch === '\n' || ch === '\r' || ch === '\t') {
      out += ch;
    } else if ((code >= 0x20 && code <= 0x7e) || (code >= 0xa0 && code <= 0xff) || CP1252_EXTRA.has(ch)) {
      out += ch;
    } else {
      out += '?';
    }
  }
  return out;
}

function formatDate(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toISOString().slice(0, 10);
}

/** Convierte la transcripcion en un PDF listo para descargar. */
/** Copy del PDF inyectado por la ruta (idioma de la cookie); por defecto, espanol. */
export type TranscriptPdfCopy = { footerDisclaimer?: string };

/** Pie discreto: fuente oficial si la hay; si no, el aviso (inyectado por la ruta). */
export function transcriptFooterLeft(transcript: TranscriptPayload, copy: TranscriptPdfCopy = {}): string {
    return transcript.source_url
        ? `Fuente: ${transcript.source_url}`
        : (copy.footerDisclaimer ?? esResearch.transcriptsPdf.footerDisclaimer);
}

export async function buildTranscriptPdf(transcript: TranscriptPayload, copy: TranscriptPdfCopy = {}): Promise<Buffer> {
  const doc = new PDFDocument({
    size: 'A4',
    bufferPages: true,
    margins: { top: 56, bottom: 56, left: 56, right: 56 },
    info: { Title: transcript.title },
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

  // Cabecera: titulo, linea de contexto y regla de acento.
  doc.font('Display').fontSize(22).fillColor(INK).text(winAnsiSafe(transcript.title), { lineGap: 2, ...SIN_LIGADURAS });
  doc.moveDown(0.2);
  const context = [transcript.ticker, transcript.period, formatDate(transcript.published_at)]
    .filter((part): part is string => Boolean(part))
    .join(' · ');
  if (context) {
    doc.font('Helvetica').fontSize(10).fillColor(MUTED).text(winAnsiSafe(context), { lineGap: 2 });
  }
  doc.moveDown(0.2);
  doc.moveTo(left, doc.y).lineTo(left + contentWidth, doc.y).lineWidth(0.75).strokeColor(ACCENT).stroke();
  doc.moveDown(0.6);

  for (const turn of transcript.turns) {
    writeTurn(doc, turn);
  }

  // Pie de cada pagina: fuente oficial + pagina, discreto.
  const footerLeft = transcriptFooterLeft(transcript, copy);
  const range = doc.bufferedPageRange();
  for (let i = range.start; i < range.start + range.count; i += 1) {
    doc.switchToPage(i);
    const bottomMargin = doc.page.margins.bottom;
    doc.page.margins.bottom = 0;
    const bottom = doc.page.height - 40;
    doc.font('DisplayItalic').fontSize(9).fillColor(MUTED).text(winAnsiSafe(footerLeft), 56, bottom, {
      width: contentWidth, align: 'left', lineBreak: false, ...SIN_LIGADURAS,
    });
    doc.font('Helvetica').fontSize(9).fillColor(MUTED).text(`${i + 1} / ${range.start + range.count}`, 56, bottom, {
      width: contentWidth, align: 'right', lineBreak: false,
    });
    doc.page.margins.bottom = bottomMargin;
  }

  doc.end();
  return done;
}

function writeTurn(doc: PDFKit.PDFDocument, turn: TranscriptTurn): void {
  if (turn.speaker) {
    const role = turn.role && turn.role !== turn.speaker ? ` — ${turn.role}` : '';
    doc
      .font('Helvetica-Bold')
      .fontSize(10)
      .fillColor(INK)
      .text(winAnsiSafe(turn.speaker), { continued: true, lineGap: 3 });
    doc.font('Helvetica').fontSize(10).fillColor(MUTED).text(winAnsiSafe(role), { lineGap: 3 });
    doc.moveDown(0.1);
  }
  for (const paragraph of turn.text.split('\n')) {
    const line = paragraph.trimEnd();
    if (line) {
      doc.font('Helvetica').fontSize(10).fillColor(INK).text(winAnsiSafe(line), { lineGap: 3 });
    } else {
      doc.moveDown(0.35);
    }
  }
  doc.moveDown(0.5);
}
