import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de prerender de app/(public)/metodologia/page.tsx y guarda de la
// auditoría 375px (30-nov-2026, prod): los enlaces en prosa de la página
// medían menos de 44px («TradingView» 66,3x17). Caja atómica inline-flex
// min-h-11, el patrón aceptado para enlaces en prosa. El aviso superior de
// «esta página es pública… iniciar sesión» se retiró por ruido duplicado:
// la única llamada a crear cuenta es la CTA del final.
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
  it('es: TradingView a 44px y sin aviso duplicado de iniciar sesión', async () => {
    const html = await renderHtml();
    expect(html).not.toContain('Esta página es pública');
    expect(html).toContain('inline-flex min-h-11 items-center underline underline-offset-2 hover:text-nav-active');
  });

  it('en: mismos enlaces con la misma caja', async () => {
    mocks.locale = 'en';
    const html = await renderHtml();
    expect(html.split('inline-flex min-h-11 items-center').length - 1).toBeGreaterThanOrEqual(1);
  });
});
