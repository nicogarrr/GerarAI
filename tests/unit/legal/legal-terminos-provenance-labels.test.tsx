import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Guarda de veracidad legal: /terminos nombra las etiquetas de procedencia
// que la app muestra de verdad. Las insignias OFICIAL / INFERIDO siguen
// visibles (p. ej. panel TTM de /research/[ticker], TtmPanel) y el dato
// ausente se pinta como «Sin datos» / «No data» vía ttmProvenanceLabel; el
// código interno SIN_DATOS / NO_DATA nunca llega al usuario. El texto legal
// debe nombrar lo visible, no el código interno (hallazgo del auditor,
// 30-nov-2026).
const mocks = vi.hoisted(() => ({ locale: 'es' }));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));

import TermsPage from '@/app/(public)/terminos/page';
import { ttmProvenanceLabel } from '@/lib/research/ttm-display';

async function renderTerms() {
  const { prelude } = await prerender(await TermsPage());
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
});

describe('/terminos: las etiquetas citadas son las que la app muestra', () => {
  it('es: nombra OFICIAL / INFERIDO / Sin datos, nunca el código interno SIN_DATOS', async () => {
    mocks.locale = 'es';
    const html = await renderTerms();
    expect(html).not.toContain('SIN_DATOS');
    expect(html).toContain(ttmProvenanceLabel('OFICIAL', 'es'));
    expect(html).toContain(ttmProvenanceLabel('INFERIDO', 'es'));
    expect(html).toContain(ttmProvenanceLabel('SIN_DATOS', 'es'));
  });

  it('en: names OFFICIAL / INFERRED / No data, never the internal NO_DATA code', async () => {
    mocks.locale = 'en';
    const html = await renderTerms();
    expect(html).not.toContain('NO_DATA');
    expect(html).toContain(ttmProvenanceLabel('OFICIAL', 'en'));
    expect(html).toContain(ttmProvenanceLabel('INFERIDO', 'en'));
    expect(html).toContain(ttmProvenanceLabel('SIN_DATOS', 'en'));
  });
});
