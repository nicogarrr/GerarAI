import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de ramas de app/(public)/privacidad/page.tsx y
// app/(public)/terminos/page.tsx (puerta >=85% por archivo, auditoría
// 30-nov-2026). Además guarda la zona táctil de los enlaces de la prosa:
// a 375px medían 19px de alto y, al partirse en dos líneas, el halo solo
// cubre el primer fragmento (medido en prod) — caja atómica inline-flex
// min-h-11 en los 13 enlaces (6 + 7).
const mocks = vi.hoisted(() => ({ locale: 'es' }));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));

import PrivacyPage, { generateMetadata as privacyMetadata } from '@/app/(public)/privacidad/page';
import TermsPage, { generateMetadata as termsMetadata } from '@/app/(public)/terminos/page';

async function renderHtml(page: React.ReactElement) {
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
});

describe('páginas legales públicas: cobertura y zona táctil de la prosa', () => {
  it('/privacidad: contenido y 15 enlaces con caja atómica de 44px (6 de prosa + 8 del índice + metodología)', async () => {
    const html = await renderHtml(await PrivacyPage());
    expect(html).toContain('Política de privacidad');
    expect(html).not.toContain('class="text-accent-ink underline"');
    expect(html.split('inline-flex min-h-11 items-center text-accent-ink underline').length - 1).toBe(15);
  });

  it('/terminos: contenido y 20 enlaces con caja atómica de 44px (8 de prosa + 11 del índice + metodología)', async () => {
    const html = await renderHtml(await TermsPage());
    expect(html).toContain('rmi');
    expect(html).not.toContain('class="text-accent-ink underline"');
    expect(html.split('inline-flex min-h-11 items-center text-accent-ink underline').length - 1).toBe(20);
  });

  it('metadatos: título propio y noindex mientras el texto no esté validado', async () => {
    const privacy = await privacyMetadata();
    expect(privacy.title).toBeTruthy();
    expect(privacy.robots).toMatchObject({ index: false, follow: false });
    const terms = await termsMetadata();
    expect(terms.title).toBeTruthy();
    expect(terms.robots).toMatchObject({ index: false, follow: false });
  });
});
