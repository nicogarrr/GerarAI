import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// #6062 corrigió la atribución del frontend a Vercel. #9989 retiró los
// detalles de infraestructura de Metodología: deben seguir en Privacidad,
// mientras Metodología explica fuentes, motores y límites para el lector.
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
  it('/metodologia: explica el método sin atribuir ni exponer el alojamiento', async () => {
    mocks.locale = locale;
    const html = await renderHtml(await MetodologiaPage());
    expect(html).toContain(locale === 'es' ? '>Metodología</h1>' : '>Methodology</h1>');
    expect(html).toContain('id="fuentes"');
    expect(html).toContain('id="motores"');
    expect(html).toContain('id="limites"');
    expect(html).not.toMatch(/Vercel|Caddy|Oracle Cloud|eu-madrid-1|id="costes"/i);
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
