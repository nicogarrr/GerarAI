/** Ranking de recomendaciones: etiqueta combinada de cobertura fijada con
 * fixtures sintéticos (es/en) y formato numérico ligado al locale. El aviso
 * de universo truncado se fija en recomendaciones-page.test.tsx. */
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));

vi.mock('@/lib/i18n/server', async () => {
  const { createTranslator } = await import('@/lib/i18n/translate');
  const { createFormatters } = await import('@/lib/format');
  return {
    getT: async () => createTranslator(h.locale),
    getFormat: async () => createFormatters(h.locale),
  };
});



import { RecommendationsRanking } from '@/components/research/RecommendationsRanking';
import type { Recommendation } from '@/lib/research/recommendations';

/** Espacios normales, duros y estrechos colapsan: lo que se fija es la cifra. */
const squash = (s: string) => s.replace(/[\s  ]+/g, ' ');

const fixture: Recommendation = {
  ticker: 'ACME',
  verdict: 'vigilar',
  verdict_label: 'Vigilar',
  score: 88,
  score_max: 100,
  confidence: 0.6,
  score_components: { valoracion: 35, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 0, dca: 3, cartera: 0 },
  confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news'],
  confidence_blocks_total: 10,
  confidence_cap: 0.6,
  confidence_cap_reason: 'stale_fair_value',
  upside_pct: 0.125,
  fair_value: {
    value: 114,
    currency: 'USD',
    source: 'motor',
    rule: 'dcf',
    stale: true,
    publishable: true,
    as_of: '2026-12-01',
    thesis_version: 3,
    reason: null,
  },
  price: 100.8,
  what: 'Caso de prueba sintético.',
  why: [],
  risks: [],
  invalidators: [],
  sources: [],
  missing_data: ['SIN_DATOS: insider / 13F', 'SIN_DATOS: nivel DCA', 'SIN_DATOS: cartera'],
  disabled_sources: [],
  disclaimer: 'Not financial advice.',
  language: 'es',
};

async function renderRow() {
  render(await RecommendationsRanking({ items: [fixture], origins: { ACME: 'portfolio' } }));
}

beforeEach(() => {
  h.locale = 'es';
});

describe('etiqueta combinada de cobertura (UX-5)', () => {
  it('en español: «7 de 10 bloques de datos · Tope 0,6: el valor justo está desactualizado»', async () => {
    await renderRow();
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).toContain('7 de 10 bloques de datos · Tope 0,6: el valor justo está desactualizado');
  });

  it('en inglés: «7 of 10 data blocks · Cap 0.6: the fair value is stale» (punto decimal)', async () => {
    h.locale = 'en';
    await renderRow();
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).toContain('7 of 10 data blocks · Cap 0.6: the fair value is stale');
    expect(text).not.toContain('0,6');
  });
});

describe('formato ligado al locale', () => {
  it('el upside se pinta con las reglas del locale, nunca con coma a fuego', async () => {
    await renderRow();
    expect(squash(screen.getByTestId('recommendation-ACME').textContent ?? '')).toContain('+12,5 %');
    h.locale = 'en';
    render(await RecommendationsRanking({ items: [fixture], origins: { ACME: 'portfolio' } }));
    expect(squash(screen.getAllByTestId('recommendation-ACME')[1].textContent ?? '')).toContain('+12.5%');
  });
});

