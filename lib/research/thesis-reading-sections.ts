import { memoMarkdownLines, splitMemoPages } from '@/lib/research/memo-pages';

export type ReadingSection = { titulo: string; parrafos: string[] };

type ReadingThesis = {
  narrative_sections?: ReadingSection[] | null;
  thesis_markdown?: string | null;
  executive_summary?: string | null;
  hypothesis?: string | null;
};

const normalize = (text: string) =>
  text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().toLowerCase();

/** Párrafos legibles de un cuerpo markdown: sin encabezados, viñetas ni énfasis. */
function markdownParagraphs(body: string): string[] {
  const paragraphs: string[] = [];
  let prose: string[] = [];
  const flush = () => {
    if (prose.length) paragraphs.push(prose.join(' '));
    prose = [];
  };
  for (const { line: raw, fenced } of memoMarkdownLines(body)) {
    const line = raw.trim();
    if (fenced || !line || /^#{1,6}\s/.test(line) || /^[-*_]{3,}$/.test(line) || /^\|/.test(line)) {
      flush();
      continue;
    }
    const bullet = /^(?:[-*+]|\d+[.)])\s+(.*)$/.exec(line);
    const text = (bullet ? bullet[1] : line).replace(/\*\*|__|`/g, '').trim();
    if (!text) continue;
    if (bullet) {
      flush();
      paragraphs.push(text);
    } else {
      prose.push(text);
    }
  }
  flush();
  return paragraphs;
}

/**
 * Secciones de la lectura editorial de una tesis. Las versiones actuales traen
 * `narrative_sections`; una tesis antigua solo tiene `thesis_markdown` y la
 * lectura salía sin catalizadores ni riesgos (el texto solo estaba en la
 * descarga Markdown; auditoría A10). Sin secciones, se derivan de los `## ` del
 * memo. Se omiten las que ya pinta la página aparte (resumen, hipótesis) y las
 * tablas y código, que en prosa serían ilegibles (siguen en el memo completo).
 */
export function readingSections(thesis: ReadingThesis): ReadingSection[] {
  if (thesis.narrative_sections && thesis.narrative_sections.length > 0) return thesis.narrative_sections;
  const markdown = thesis.thesis_markdown?.trim();
  if (!markdown) return [];
  const shownApart = new Set<string>();
  if (thesis.executive_summary?.trim()) shownApart.add('resumen ejecutivo');
  if (thesis.hypothesis?.trim()) shownApart.add('hipotesis');
  return splitMemoPages(markdown)
    .filter((page) => !shownApart.has(normalize(page.title)))
    .map((page) => ({ titulo: page.title, parrafos: markdownParagraphs(page.body) }))
    .filter((section) => section.parrafos.length > 0);
}

/**
 * Hueco de evidencia en el núcleo narrativo («sin evidencia de…», «no hay
 * datos disponibles»): un párrafo cuyo contenido ES la ausencia, no una
 * afirmación sobre la empresa. La frase debe abrir el párrafo. Si contiene
 * además otra oración o una cláusula separada incluso por coma, se conserva entero:
 * perder una afirmación es peor que mantener una nota de cautela visible.
 */
const EVIDENCE_GAP =
  /\b(sin evidencia|no hay evidencia|evidencia (insuficiente|no disponible|escasa)|no se (encontr[oó]|hall[oó]|localiz[oó]) evidencia|sin datos (suficientes|disponibles|verificables)|no hay datos (suficientes|disponibles)|no evidence|insufficient evidence|evidence (is )?(missing|unavailable|insufficient)|no (reliable )?data (is )?available)\b/i;

export function isEvidenceGapParagraph(text: string): boolean {
  const trimmed = text.trim();
  const evidenceGap = EVIDENCE_GAP.exec(trimmed);
  if (evidenceGap?.index !== 0) return false;
  // Con enlace a fuente el párrafo afirma algo comprobable: no es un hueco.
  if (/https?:\/\//.test(trimmed)) return false;
  const afterGap = trimmed.slice(evidenceGap[0].length);
  const followingClause = /[,.!?;:]\s+\S|\b(?:pero|aunque|sin embargo|no obstante|en cambio|mientras que|but|although|however|whereas|nevertheless|yet)\b/i;
  return !followingClause.test(afterGap);
}

/**
 * Degrada los huecos «sin evidencia» del núcleo: salen del cuerpo de lectura
 * (no se inventa el dato que falta) y el llamante pinta UNA nota honesta de
 * evidencia parcial con `gapCount`. Las secciones que quedan vacías se
 * omiten del índice de capítulos.
 */
export function demoteEvidenceGaps(sections: ReadingSection[]): { sections: ReadingSection[]; gapCount: number } {
  let gapCount = 0;
  const kept: ReadingSection[] = [];
  for (const section of sections) {
    const parrafos = section.parrafos.filter((parrafo) => {
      if (isEvidenceGapParagraph(parrafo)) {
        gapCount += 1;
        return false;
      }
      return parrafo.trim().length > 0;
    });
    if (parrafos.length > 0) kept.push({ titulo: section.titulo, parrafos });
  }
  return { sections: kept, gapCount };
}
