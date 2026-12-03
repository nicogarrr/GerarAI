export type NarrativeSegment =
  | { kind: 'text'; value: string }
  | { kind: 'link'; href: string; label: string };

/** Puntuación que cierra la frase, no forma parte de la URL. */
const TRAILING_PUNCTUATION = /[.,;:!?]+$/;

/** Recorta puntuación final; un «)» o «]» solo si está desbalanceado (URL tipo /Foo_(bar)). */
function splitTrailing(url: string): { href: string; trailing: string } {
  let end = url.length;
  for (;;) {
    const head = url.slice(0, end);
    const punct = TRAILING_PUNCTUATION.exec(head)?.[0];
    if (punct) { end -= punct.length; continue; }
    const last = head.at(-1);
    const open = last === ')' ? '(' : last === ']' ? '[' : null;
    if (open && head.split(last as string).length > head.split(open).length) { end -= 1; continue; }
    break;
  }
  return { href: url.slice(0, end), trailing: url.slice(end) };
}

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
      const { href, trailing } = splitTrailing(part);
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
