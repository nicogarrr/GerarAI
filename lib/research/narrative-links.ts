export type NarrativeSegment =
  | { kind: 'text'; value: string }
  | { kind: 'link'; href: string; label: string };

/** Puntuación que cierra la frase, no forma parte de la URL. */
const TRAILING_PUNCTUATION = /[.,;:!?)\]]+$/;

function hostLabel(href: string, fallback: string): string {
  try {
    return new URL(href).hostname.replace(/^www\./, '') || fallback;
  } catch {
    return fallback;
  }
}

/**
 * Parte un párrafo de la tesis en texto y enlaces. El motor escribe
 * «Fuente: <url>.»: si el enlace se rotulaba con «Fuente» salía «Fuente: Fuente».
 * Cuando el texto previo ya dice «Fuente:», el enlace se rotula con el dominio
 * (dato real de la URL, nada inventado). La puntuación final de la frase se
 * queda como texto y no se pega al href.
 */
export function splitNarrativeLinks(text: string, fallbackLabel: string): NarrativeSegment[] {
  const out: NarrativeSegment[] = [];
  let previous = '';
  for (const part of text.split(/(https?:\/\/[^\s<>]+)/g)) {
    if (/^https?:\/\//.test(part)) {
      const trailing = TRAILING_PUNCTUATION.exec(part)?.[0] ?? '';
      const href = trailing ? part.slice(0, -trailing.length) : part;
      const label = /(?:^|\s)(?:fuente|source):\s*$/i.test(previous) ? hostLabel(href, fallbackLabel) : fallbackLabel;
      out.push({ kind: 'link', href, label });
      if (trailing) out.push({ kind: 'text', value: trailing });
      previous = trailing;
    } else if (part) {
      out.push({ kind: 'text', value: part });
      previous = part;
    }
  }
  return out;
}
