import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Guarda de veracidad (hallazgo del auditor, 30-nov-2026): /metodologia decía
// «Frontend en Vercel» y /privacidad atribuía el frontend a Vercel (fra1,
// Fráncfort). Realidad comprobable: prod responde «via: 1.1 Caddy» y
// «x-powered-by: Next.js», sin cabeceras de Vercel; el repo documenta el
// frontend autoalojado en la VM de Oracle detrás de Caddy
// (docker-compose.frontend.yml, docs/frontend-oracle.md). El texto legal
// nombra lo que sirve de verdad: nada de Vercel ni fra1 en estas páginas.
const mocks = vi.hoisted(() => ({ locale: 'es' }));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));

import MetodologiaPage from '@/app/(public)/metodologia/page';
import PrivacyPage from '@/app/(public)/privacidad/page';

async function renderHtml(page: React.ReactElement) {
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
});

describe.each(['es', 'en'] as const)('alojamiento veraz en %s', (locale) => {
  it('/metodologia: el frontend no se atribuye a Vercel', async () => {
    mocks.locale = locale;
    const html = await renderHtml(await MetodologiaPage());
    expect(html).not.toContain('Vercel');
    expect(html).toContain('Caddy');
  });

  it('/privacidad: ni Vercel ni fra1; el frontend va en el servidor autoalojado', async () => {
    mocks.locale = locale;
    const html = await renderHtml(await PrivacyPage());
    expect(html).not.toContain('Vercel');
    expect(html).not.toContain('fra1');
    expect(html).not.toContain('Frankfurt');
    expect(html).not.toContain('Fráncfort');
    expect(html).toContain('Caddy');
    expect(html).toContain('eu-madrid-1');
  });
});
