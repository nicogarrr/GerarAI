/**
 * Predicado demo/E2E de Comunidad en el frontend: el mismo contrato que
 * `data-engine/app/services/community_demo_visibility.py`. Sin opt-in el
 * motor oculta este contenido; cuando se ve (modo demo o lo propio) va
 * etiquetado Demo, nunca como actividad real. Antes cada superficie
 * miraba solo `demo_`/`[DEMO]` y el contenido E2E visible salía sin
 * insignia, como si fuera de una persona.
 */
export function isCommunityDemoAuthor(author?: string | null): boolean {
  if (!author) return false;
  // Por segmentos, espejo del motor: «prueba_e2e_gerarai» también es
  // cuenta de prueba aunque no empiece por e2e_. «democracia» no.
  const segments = author.trim().toLowerCase().replace(/^@/, '')
    .split(/[_-]+/).filter(Boolean);
  if (segments.length === 0) return false;
  return segments.some((seg) => seg === 'demo' || seg === 'e2e')
    || segments[0] === 'prueba'
    || segments[0] === 'test'
    || segments[0] === 'testing';
}

const TEST_TITLE_WORDS = ['e2e', 'demo', 'prueba', 'test', 'testing', 'qa', 'smoke'];

export function isCommunityDemoTitle(title?: string | null): boolean {
  if (!title) return false;
  const lowered = title.trim().toLowerCase();
  if (TEST_TITLE_WORDS.includes(lowered)) return true;
  if (TEST_TITLE_WORDS.some((word) => lowered.startsWith(`[${word}]`))) return true;
  // «Test de estrés» / «Prueba de dividendos» son contenido real.
  if (!lowered.startsWith('test de ') && !lowered.startsWith('prueba de ')
    && TEST_TITLE_WORDS.some((word) => [' ', ':', '-', '_']
      .some((sep) => lowered.startsWith(`${word}${sep}`)))) return true;
  const tail = lowered.replace(/[0-9 ]+$/, '').trimEnd();
  return [' de prueba', ' de test', ' de e2e', ' de demo']
    .some((suffix) => tail.endsWith(suffix));
}

export function isCommunityDemoBody(body?: string | null): boolean {
  // Mismo contrato que el título: «E2E probando…» sin corchetes también
  // es contenido de prueba, no solo [E2E].
  return isCommunityDemoTitle(body);
}
