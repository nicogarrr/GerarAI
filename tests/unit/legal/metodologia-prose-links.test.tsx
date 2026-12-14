import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de prerender de app/(public)/metodologia/page.tsx y guarda de la
// auditoría 375px (30-nov-2026, prod): los tres enlaces en prosa de la página
// medían menos de 44px («Crear cuenta» 84,34x19, «iniciar sesión» 270,53x43
// partido en dos líneas, «TradingView» 66,3x17). Caja atómica inline-flex
// min-h-11, el patrón aceptado para enlaces en prosa.
const mocks = vi.hoisted(() => ({ locale: 'es' }));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers(),
}));

import MetodologiaPage from '@/app/(public)/metodologia/page';

async function renderHtml() {
  const { prelude } = await prerender(await MetodologiaPage());
  return new Response(prelude).text();
}

beforeEach(() => {
  mocks.locale = 'es';
});

describe('/metodologia: enlaces de prosa con caja atómica de 44px', () => {
  it('es: crear cuenta, iniciar sesión y TradingView a 44px', async () => {
    const html = await renderHtml();
    expect(html).toContain('public-footer-link inline-flex min-h-11 items-center');
    expect(html).toContain('inline-flex min-h-11 items-center underline underline-offset-2 hover:text-teal-400');
  });

  it('en: mismos enlaces con la misma caja', async () => {
    mocks.locale = 'en';
    const html = await renderHtml();
    expect(html.split('inline-flex min-h-11 items-center').length - 1).toBeGreaterThanOrEqual(3);
  });
});
