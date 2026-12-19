import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Cobertura de prerender de app/(public)/metodologia/page.tsx y guarda de la
// auditoría 375px (30-nov-2026, prod): los enlaces en prosa de la página
// medían menos de 44px («TradingView» 66,3x17). Caja atómica inline-flex
// min-h-11, el patrón aceptado para enlaces en prosa. El aviso superior de
// «esta página es pública… iniciar sesión» se retiró por ruido duplicado:
// la única llamada a crear cuenta es la CTA del final.
const mocks = vi.hoisted(() => ({ locale: 'es', requestedPath: '/metodologia', signedIn: false }));

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: mocks.locale }) }),
  headers: async () => new Headers({ 'x-gerarai-requested-path': mocks.requestedPath }),
}));

vi.mock('@/lib/auth/public-session', () => ({ isPublicSignedIn: async () => mocks.signedIn }));

import MetodologiaPage from '@/app/(public)/metodologia/page';

async function renderHtml() {
  const { prelude } = await prerender(await MetodologiaPage());
  return new Response(prelude).text();
}

beforeEach(() => {
  Object.assign(mocks, { locale: 'es', requestedPath: '/metodologia', signedIn: false });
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


describe('/metodologia: idioma de los enlaces del cuerpo', () => {
  it.each([
    ['/metodologia?lang=en', 'es', '?lang=en', false],
    ['/metodologia?lang=es', 'en', '?lang=es', false],
    ['/metodologia', 'es', '', false],
    ['/metodologia?lang=en', 'es', '?lang=en', true],
  ] as const)('%s con cookie %s, sufijo %s y sesión %s', async (requestedPath, locale, suffix, signedIn) => {
    Object.assign(mocks, { requestedPath, locale, signedIn });
    const html = await renderHtml();
    expect(html).toContain(`href="/help${suffix}"`);
    if (signedIn) {
      expect(html).toContain('href="/inicio"');
      expect(html).not.toContain('href="/inicio?');
      expect(html).not.toContain('href="/sign-up');
    } else {
      expect(html).toContain(`href="/sign-up${suffix}"`);
      expect(html).not.toContain('href="/inicio');
    }
  });
});
