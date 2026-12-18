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
  const lowered = author.trim().toLowerCase().replace(/^@/, '');
  return lowered === 'demo'
    || lowered === 'e2e'
    || lowered.startsWith('demo_')
    || lowered.startsWith('demo-')
    || lowered.startsWith('e2e_')
    || lowered.startsWith('e2e-');
}

export function isCommunityDemoTitle(title?: string | null): boolean {
  if (!title) return false;
  const lowered = title.trim().toLowerCase();
  return lowered.startsWith('[demo]')
    || lowered.startsWith('[e2e]')
    || lowered === 'e2e'
    || lowered.startsWith('e2e ')
    || lowered.startsWith('e2e:')
    || lowered.startsWith('e2e-');
}

export function isCommunityDemoBody(body?: string | null): boolean {
  // Mismo contrato que el título: «E2E probando…» sin corchetes también
  // es contenido de prueba, no solo [E2E].
  return isCommunityDemoTitle(body);
}
