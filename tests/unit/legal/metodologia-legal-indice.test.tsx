import { prerender } from 'react-dom/static';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => ({ value: 'es' }) }),
  // /metodologia consulta la sesión pública (CTA con sesión): sin este export
  // el mock explota antes de pintar la página.
  headers: async () => new Headers(),
}));

import MetodologiaPage from '@/app/(public)/metodologia/page';
import PrivacyPage from '@/app/(public)/privacidad/page';
import TermsPage from '@/app/(public)/terminos/page';
import CookiesPage from '@/app/(public)/cookies/page';

async function renderHtml(page: React.ReactElement) {
  const { prelude } = await prerender(page);
  return new Response(prelude).text();
}

describe('Frente C: metodología y legales con índice y resumen', () => {
  it('/metodologia: índice fijo, tres capas, ejemplo resuelto, anexo y CTA de registro', async () => {
    const html = await renderHtml(await MetodologiaPage());
    expect(html).toContain('sticky top-[calc(var(--safe-top)+4.75rem)]');
    expect(html).toContain('Tres capas: evidencia, modelo y tesis');
    expect(html).toContain('id="capas"');
    expect(html).toContain('Ejemplo resuelto: DCF con cifras redondas');
    // Ejemplo DCF: FCF6 = 161 × 1,025 (terminal), no × 1,10 (explícito):
    // TV 2.201, no 2.362; 16,67/acción, no 17,67.
    expect(html).toContain('2.201');
    expect(html).toContain('16,67 por acción');
    expect(html).not.toContain('17,67 por acción');
    expect(html).toContain('Anexo técnico');
    expect(html).toContain('href="/sign-up"');
  });

  it('/metodologia: selector móvil «Ir a una sección» con las 9 anclas, sin costes internos ni CTA al espacio de trabajo', async () => {
    const html = await renderHtml(await MetodologiaPage());
    // QA real 2026-12-15: a 320px la fila desplazable solo mostraba 1 de 9
    // secciones sin señal de scroll; el selector plegable las lista todas.
    expect(html).toContain('Ir a una sección');
    expect(html).toContain('aria-expanded="false"');
    for (const anchor of ['#capas', '#fuentes', '#motores', '#propicks', '#valoracion', '#foso', '#limites', '#ejemplo', '#anexo']) {
      expect(html).toContain(`href="${anchor}"`);
    }
    // Sin ruido interno ni navegación duplicada: ni la sección de costes
    // del dueño (proveedor LLM, servidor, Caddy) ni botones al espacio de
    // trabajo que solo piden iniciar sesión; la única CTA es la del final.
    expect(html).not.toContain('id="costes"');
    expect(html).not.toContain('OpenCode');
    expect(html).not.toContain('href="/mercados"');
    expect(html).not.toContain('href="/research"');
    expect(html).not.toContain('href="/knowledge"');
  });

  it('/privacidad: resumen de tres líneas e índice con anclas a cada sección', async () => {
    const html = await renderHtml(await PrivacyPage());
    expect(html).toContain('En resumen');
    for (let i = 1; i <= 8; i += 1) {
      expect(html).toContain(`href="#privacidad-s${i}"`);
      expect(html).toContain(`id="privacidad-s${i}"`);
    }
  });

  it('/terminos: resumen, índice y enlace a metodología', async () => {
    const html = await renderHtml(await TermsPage());
    expect(html).toContain('En resumen');
    expect(html).toContain('href="#terminos-s11"');
    expect(html).toContain('id="terminos-s11"');
    expect(html).toContain('href="/metodologia"');
  });

  it('/cookies: resumen e índice; la validación pendiente no se cierra sin constar', async () => {
    const html = await renderHtml(await CookiesPage());
    expect(html).toContain('En resumen');
    expect(html).toContain('href="#cookies-s1"');
    expect(html).toContain('pendiente de validación por el titular');
  });
});
