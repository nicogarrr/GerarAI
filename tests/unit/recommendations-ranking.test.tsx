/** Ranking de recomendaciones: etiqueta combinada de cobertura fijada con
 * fixtures sintéticos (es/en) y formato numérico ligado al locale. El aviso
 * de universo truncado se fija en recomendaciones-page.test.tsx. */
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ locale: 'es' as 'es' | 'en' }));

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock('@/lib/i18n/client', async () => {
  const { createTranslator } = await import('@/lib/i18n/translate');
  const { createFormatters } = await import('@/lib/format');
  return {
    useT: () => createTranslator(h.locale),
    useFormat: () => createFormatters(h.locale),
  };
});



import { RecommendationsRanking } from '@/components/research/RecommendationsRanking';
import { rankingItem, recommendationFunnel, type Recommendation } from '@/lib/research/recommendations';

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
  render(<RecommendationsRanking items={[rankingItem(fixture)]} origins={{ ACME: 'portfolio' }} />);
}

/** Misma fila pero con valor vigente: pasa la puerta y pinta potencial. */
const freshFixture: Recommendation = {
  ...fixture,
  confidence_cap: null,
  confidence_cap_reason: null,
  fair_value: { ...fixture.fair_value!, stale: false, plausible: true },
};

beforeEach(() => {
  h.locale = 'es';
  window.history.replaceState(null, '', '/recomendaciones');
});

describe('etiqueta combinada de cobertura (UX-5)', () => {
  it('en español: «7 de 10 bloques de datos · Tope 60 %: el valor justo está desactualizado»', async () => {
    await renderRow();
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).toContain('7 de 10 bloques de datos · Tope 60 %: el valor justo está desactualizado');
  });

  it('en inglés: «7 of 10 data blocks · Cap 60%: the fair value is stale»', async () => {
    h.locale = 'en';
    await renderRow();
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).toContain('7 of 10 data blocks · Cap 60%: the fair value is stale');
    expect(text).not.toContain('0,6');
  });
});

describe('formato ligado al locale', () => {
  it('el upside se pinta con las reglas del locale, nunca con coma a fuego', async () => {
    render(<RecommendationsRanking items={[rankingItem(freshFixture)]} origins={{ ACME: 'portfolio' }} />);
    expect(squash(screen.getByTestId('recommendation-ACME').textContent ?? '')).toContain('+12,5 %');
    h.locale = 'en';
    render(<RecommendationsRanking items={[rankingItem(freshFixture)]} origins={{ ACME: 'portfolio' }} />);
    expect(squash(screen.getAllByTestId('recommendation-ACME')[1].textContent ?? '')).toContain('+12.5%');
  });
});

describe('ranking paginado en memoria', () => {
  const rows = Array.from({ length: 22 }, (_, i) =>
    rankingItem({ ...fixture, ticker: `ZZ${String(i).padStart(2, '0')}`, score: i < 21 ? i : null }),
  );
  const list = (items = rows) => <RecommendationsRanking items={items} origins={{}} />;

  it('ordena globalmente antes del corte, mantiene los enlaces y conserva la URL', () => {
    window.history.replaceState(null, '', '/recomendaciones?filter=portfolio#ranking');
    const { rerender } = render(list());
    expect(screen.getAllByRole('listitem')).toHaveLength(10);
    expect(screen.getAllByRole('listitem')[0]).toHaveAttribute('data-testid', 'recommendation-ZZ20');
    expect(screen.getByRole('link', { name: 'ZZ20' })).toHaveAttribute('href', '/research/ZZ20');
    expect(screen.getAllByRole('link', { name: 'Ver tesis' })[0]).toHaveAttribute('href', '/research/ZZ20/tesis');
    expect(screen.getAllByRole('button', { name: /Página anterior/ })[0]).toBeDisabled();
    fireEvent.click(screen.getAllByRole('button', { name: /Página siguiente/ })[1]);
    expect(location.search).toBe('?filter=portfolio&page=2');
    expect(location.hash).toBe('#ranking');
    rerender(list());
    expect(screen.getByRole('list')).toHaveFocus();
    expect(screen.getByRole('list')).toHaveAttribute('start', '11');
    expect(screen.getAllByRole('listitem')[0]).toHaveAttribute('data-testid', 'recommendation-ZZ10');
    fireEvent.click(screen.getAllByRole('button', { name: /Página anterior/ })[0]);
    expect(location.search).toBe('?filter=portfolio');
  });

  it('acota el enlace directo y presenta el cero por delante de sin base', () => {
    h.locale = 'en';
    window.history.replaceState(null, '', '?page=99');
    const { rerender } = render(list());
    expect(screen.getAllByRole('listitem').map((i) => i.dataset.testid))
      .toEqual(['recommendation-ZZ00', 'recommendation-ZZ21']);
    expect(screen.getAllByRole('button', { name: /Next page/ })[0]).toBeDisabled();
    expect(screen.getAllByText('21–22 / 22')).toHaveLength(2);
    rerender(list(rows.slice(0, 3)));
    expect(screen.queryByRole('navigation')).toBeNull();
    expect(screen.getAllByRole('listitem')).toHaveLength(3);
  });

  it('no envía al cliente el análisis ni las fuentes fuera del resumen', () => {
    const row = rankingItem(fixture);
    expect(row.missing_data).toEqual([fixture.missing_data[0]]);
    expect(row).not.toHaveProperty('sources');
    expect(row).not.toHaveProperty('risks');
    expect(row.fair_value).toEqual({ thesis_version: 3, publishable: true, stale: true, plausible: null, as_of: '2026-12-01' });
  });
});

describe('valor justo no publicable (coherencia 15-dic-2026)', () => {
  it('sin potencial, sin 35/35 y tras lo publicable aunque puntúe más', () => {
    const indicative = rankingItem({
      ...fixture, ticker: 'ORIE', score: 95, upside_pct: 0.9,
      confidence_cap: 0.5, confidence_cap_reason: 'not_publishable',
      fair_value: { ...fixture.fair_value!, publishable: false, stale: false },
    });
    const publishable = rankingItem({ ...freshFixture, ticker: 'PUBL', score: 40 });
    render(<RecommendationsRanking items={[indicative, publishable]} origins={{}} />);
    const rows = screen.getAllByRole('listitem');
    expect(rows[0]).toHaveAttribute('data-testid', 'recommendation-PUBL');
    const text = squash(screen.getByTestId('recommendation-ORIE').textContent ?? '');
    expect(text).not.toContain('35/35');
    expect(text).not.toContain('+90');
    expect(text).toContain('Valoración sin publicar');
    // Puntuación decisoria: lo que ganan los bloques sin valoración
    // no publicable (88 de desglose - 35), no 95 - 35 de una cifra
    // que los bloques nunca ganaron.
    expect(text).toContain('Puntuación 53/100');
  });
  it('sin valor justo tampoco hay 35/35 ni potencial (fail-closed)', () => {
    const noFair = rankingItem({ ...fixture, ticker: 'NOFV', score: 88, fair_value: null, confidence_cap_reason: null });
    render(<RecommendationsRanking items={[noFair]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-NOFV').textContent ?? '');
    expect(text).not.toContain('35/35');
    expect(text).not.toContain('+12,5');
    expect(text).toContain('Puntuación 53/100');
  });
});

describe('puerta única: desactualizado tampoco puntúa (coherencia con el margen)', () => {
  it('stale publicable: sin potencial, sin 35/35 y puntuación sin valoración', async () => {
    await renderRow();
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).not.toContain('+12,5');
    expect(text).not.toContain('35/35');
    expect(text).toContain('Valoración desactualizada');
    expect(text).toContain('Puntuación 53/100');
  });

  it('embudo del cero: conteos secuenciales por filtro', () => {
    const items = [
      rankingItem({ ...freshFixture, ticker: 'OKOK', verdict: 'vigilar', score: 70, upside_pct: 0.2, confidence: 0.4 }),
      rankingItem({ ...fixture, ticker: 'STAL', verdict: 'vigilar', upside_pct: 1.66 }),
      rankingItem({
        ...freshFixture, ticker: 'ORIE', verdict: 'vigilar', upside_pct: 1.66,
        fair_value: { ...freshFixture.fair_value!, publishable: false },
      }),
      rankingItem({ ...freshFixture, ticker: 'LOWU', verdict: 'vigilar', score: 90, upside_pct: 0.1, confidence: 0.9 }),
    ];
    expect(recommendationFunnel(items)).toEqual({
      evaluated: 4, publishable: 3, fresh: 2, plausible: 2,
      upside: 1, score: 1, confidence: 0, study: 0,
    });
  });
});

describe('cordura: potencial extremo y plausibilidad explícita', () => {
  it('+166 % aunque venga publicable: no se publica el % ni puntúa valoración', () => {
    const extreme = rankingItem({
      ...freshFixture, ticker: 'EXTRE', score: 95, upside_pct: 1.66,
      fair_value: { ...freshFixture.fair_value!, as_of: '2026-12-10' },
    });
    render(<RecommendationsRanking items={[extreme]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-EXTRE').textContent ?? '');
    expect(text).not.toContain('+166');
    expect(text).not.toContain('35/35');
    expect(text).toContain('Valoración extrema, sin publicar');
    expect(text).toContain('potencial extremo');
    // Puntuación decisoria sin valoración: 53 del resto de bloques.
    expect(text).toContain('Puntuación 53/100');
    expect(text).toContain('Valor justo a 2026-12-10');
    expect(text).toContain('precio sin fecha de sesión declarada');
  });

  it('plausible nulo cierra la puerta: sin potencial ni puntos de valoración', () => {
    const unknown = rankingItem({
      ...freshFixture, ticker: 'UNKN', score: 95, upside_pct: 1.87,
      fair_value: { ...freshFixture.fair_value!, plausible: null },
    });
    render(<RecommendationsRanking items={[unknown]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-UNKN').textContent ?? '');
    expect(text).not.toContain('+187');
    expect(text).not.toContain('35/35');
    expect(text).toContain('Valoración fuera de banda');
    expect(text).toContain('Puntuación 53/100');
  });
});

describe('extremos r62: fechas precio/tesis y bloques acotados', () => {
  it('enseña fecha de tesis y una fecha de precio imposible se lee no declarada', () => {
    const row = rankingItem({
      ...freshFixture, ticker: 'FECH', price_as_of: '9999-01-01', thesis_as_of: '2026-12-09',
    });
    render(<RecommendationsRanking items={[row]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-dates-FECH').textContent ?? '');
    expect(text).toContain('precio sin fecha de sesión declarada');
    expect(text).toContain('tesis a 2026-12-09');
    expect(text).not.toContain('9999');
  });
  it('un bloque con 999 puntos se acota a su máximo y los bloques a cero salen de la leyenda', () => {
    const row = rankingItem({
      ...freshFixture, ticker: 'BLOC',
      score_components: { ...freshFixture.score_components, tesis: 999, analistas: -4 },
    });
    render(<RecommendationsRanking items={[row]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-BLOC').textContent ?? '');
    expect(text).toContain('Tesis 10/10');
    expect(text).not.toContain('Analistas 0/10');
    expect(text).not.toContain('Institucional 0/5');
    expect(text).not.toContain('999');
  });
});

describe('extremos r63: cobertura, duplicados y veredicto desconocido', () => {
  it('bloques inventados o repetidos no inflan la cobertura y el origen casa por capitalización', () => {
    const row = rankingItem({
      ...freshFixture, ticker: 'acme',
      confidence_blocks_present: ['fair_value', 'fair_value', 'inventado', 'price'],
      confidence_blocks_total: 10,
    });
    render(<RecommendationsRanking items={[row]} origins={{ ACME: 'portfolio' }} />);
    const text = squash(screen.getByTestId('recommendation-ACME').textContent ?? '');
    expect(text).toContain('2 de 10 bloques de datos');
    expect(text).toContain('En cartera');
    expect(screen.getByRole('link', { name: 'ACME' })).toHaveAttribute('href', '/research/ACME');
  });

  it('un veredicto desconocido se pinta sin base, no con su etiqueta cruda', () => {
    const row = rankingItem({
      ...freshFixture, ticker: 'UNKN2',
      verdict: 'comprar' as Recommendation['verdict'], verdict_label: 'Comprar ya',
    });
    render(<RecommendationsRanking items={[row]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-UNKN2').textContent ?? '');
    expect(text).toContain('Sin base');
    expect(text).not.toContain('Comprar ya');
  });

  it('el hueco principal repetido en el texto no se pinta dos veces', () => {
    const row = rankingItem({
      ...freshFixture, ticker: 'DUPL', what: 'Falta insider / 13F',
      missing_data: ['SIN_DATOS: Falta insider / 13F'],
    });
    render(<RecommendationsRanking items={[row]} origins={{}} />);
    const text = squash(screen.getByTestId('recommendation-DUPL').textContent ?? '');
    expect(text.match(/Falta insider/g)).toHaveLength(1);
    expect(text).not.toContain('Hueco principal');
    expect(text).not.toContain('Cobertura completa');
  });
});
