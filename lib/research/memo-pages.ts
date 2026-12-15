// Sin 'use client': lo importan el servidor (ThesisMemo) y el paginador cliente.

export type MemoPage = { id: string; title: string; body: string };

/** Cercas Markdown de nivel superior; las líneas del bloque son literales. */
export function* memoMarkdownLines(markdown: string) {
  let fence: string | undefined;
  for (const line of markdown.split(/\r?\n/)) {
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (fence) {
      if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length && /^[ \t]*$/.test(marker[2])) {
        fence = undefined;
      }
      yield { line, fenced: true };
    } else {
      if (marker && (marker[1][0] === '~' || !marker[2].includes('`'))) fence = marker[1];
      yield { line, fenced: fence !== undefined };
    }
  }
}

/** Parte el memorando por encabezados `## ` fuera de bloques de código.
 * El texto previo se une a la primera sección sin duplicar el H1. */
export function splitMemoPages(markdown: string): MemoPage[] {
  const pages: MemoPage[] = [];
  let preface: string[] = [];
  let firstH1: string | undefined;
  let sectionIndex = 0;
  let current: { title: string; heading: string; before: string[]; after: string[] } | null = null;
  const flush = () => {
    if (!current) return;
    const { title, heading, before, after } = current;
    const id = `p${sectionIndex++}`;
    if ([...before, ...after].some(line => line.trim())) {
      pages.push({ id, title, body: [...before, heading, ...after].join('\n').trim() });
    }
  };
  for (const { line, fenced } of memoMarkdownLines(markdown)) {
    const h1 = !fenced && /^#\s+(.+?)\s*$/.exec(line);
    if (h1 && firstH1 === undefined) firstH1 = h1[1];
    const heading = !fenced && /^##\s+(.+?)\s*$/.exec(line);
    if (heading) {
      flush();
      // Evita duplicar la numeración del selector sin cambiar el cuerpo.
      const title = heading[1].replace(/[*_`]/g, '').replace(/^\d+[.\-)]\s+/, '');
      current = { title, heading: line, before: preface, after: [] };
      preface = [];
    } else if (current) {
      current.after.push(line);
    } else if (!h1) {
      preface.push(line);
    }
  }
  flush();
  if (pages.length > 0) return pages;
  // Conserva el contenido cuando no hay encabezados reales o secciones con cuerpo.
  if (!markdown.trim()) return [];
  return [{ id: 'p0', title: firstH1 ? firstH1.replace(/[*_`]/g, '') : 'Memo', body: markdown.trim() }];
}
