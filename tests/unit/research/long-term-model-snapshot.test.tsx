import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { LongTermModelPanel } from '@/components/research/FundamentalModelPanels';
import type { ResearchLongTermModel } from '@/lib/actions/research.actions';
import { hasMarketDetail } from '@/lib/research/model-readiness';
import { createTranslator } from '@/lib/i18n/translate';
import { MODELO_SIN_VALORACION } from './fixtures/long-term-model-sin-valoracion';

const renderPanel = (model: unknown, locale: 'es' | 'en') =>
  renderToStaticMarkup(<LongTermModelPanel model={model as ResearchLongTermModel} t={createTranslator(locale)} locale={locale} />);

describe.each(['es', 'en'] as const)('lectura del modelo persistido (%s)', (locale) => {
  const t = createTranslator(locale);
  const text = (value: string) => value.replaceAll("'", '&#x27;');
  const error = (title: string) => text(t('research.sectionLoadError', { title }));

  it.each([
    {},
    { persistence: { status: 'persisted', version: 1 } },
    { persistence: { status: 'persisted' }, current_price: null, reverse_dcf: {} },
    { ...MODELO_SIN_VALORACION, scenarios: { base: null } },
  ])('aísla un snapshot incompleto sin decir que nunca se generó', (model) => {
    const html = renderPanel(model, locale);
    expect(html).toContain(error(t('research.fichaSecModelo')));
    expect(html).not.toContain(text(t('research.ficha.marketEmptyTitle')));
    expect(html).not.toContain('<table');
  });

  it.each([undefined, {}, { implied_by_valuation: { share: 0 } }, { ...MODELO_SIN_VALORACION.market_opportunity, verdict: {} }])(
    'si falta la oportunidad conserva la valoración y las demás métricas', (opportunity) => {
      const model = structuredClone(MODELO_SIN_VALORACION);
      model.scenarios.base.valuation = { value_per_share: 123, currency: 'USD' } as typeof model.scenarios.base.valuation;
      const html = renderPanel({ ...model, market_opportunity: opportunity }, locale);
      expect(html).toContain(error(t('research.fichaSecOportunidad')));
      expect(html).toContain('<table');
      expect(html).toContain('123');
      expect(html).toContain(t('research.model.growthQuality'));
    },
  );

  it('el resumen no necesita SAM/SOM ni fórmulas y admite TAM explícitamente nulo', () => {
    const html = renderPanel(MODELO_SIN_VALORACION, locale);
    expect(html).not.toContain(error(t('research.fichaSecOportunidad')));
    expect(html).toContain('TAM');
  });
});

describe('detalle de oportunidad en la ficha', () => {
  const market = {
    ...MODELO_SIN_VALORACION.market_opportunity,
    top_down: {
      tam: { value: 0, unit: 'USD' }, sam: { value: null, unit: 'unknown' }, som: { value: 12, unit: 'EUR' },
    },
    bottom_up: {
      value: null,
      formulas: [{ label: 'ingresos', status: 'insufficient_data', value: null, missing_inputs: ['revenue'] }],
    },
    verdict: { label: 'unknown', confidence: 'low', conclusion: '' },
  };
  const readable = (value: unknown) => hasMarketDetail(value as ResearchLongTermModel['market_opportunity']);

  it('no descarta ceros ni nulos explícitos, ni convierte un dato ausente en cero', () => {
    expect(readable(market)).toBe(true);
    expect(readable({ ...market, top_down: { ...market.top_down, tam: {} } })).toBe(false);
  });

  it('un TAM/SAM/SOM desordenado o negativo en la misma unidad no se pinta como hecho', () => {
    const usd = (value: number) => ({ value, unit: 'USD' });
    expect(readable({ ...market, top_down: { tam: usd(100), sam: usd(50), som: usd(10) } })).toBe(true);
    expect(readable({ ...market, top_down: { tam: usd(100), sam: usd(150), som: usd(10) } })).toBe(false);
    expect(readable({ ...market, top_down: { tam: usd(100), sam: usd(50), som: usd(80) } })).toBe(false);
    expect(readable({ ...market, top_down: { tam: usd(-1), sam: usd(50), som: usd(10) } })).toBe(false);
    // Unidades distintas: no se compara ni se inventa conversión.
    expect(readable({ ...market, top_down: { tam: usd(100), sam: { value: 150, unit: 'EUR' }, som: usd(10) } })).toBe(true);
  });

  it.each([
    undefined, {}, { implied_by_valuation: { share: 0 } },
    MODELO_SIN_VALORACION.market_opportunity,
    { ...market, top_down: { ...market.top_down, som: undefined } },
    { ...market, constraints: null },
    { ...market, bottom_up: { value: null } },
    { ...market, bottom_up: { value: 0, formulas: [null] } },
    { ...market, bottom_up: { value: 0, formulas: [{ label: 'x', value: 0, missing_inputs: 'revenue' }] } },
  ])('degrada solo el detalle si una rama que consume está incompleta', (item) => {
    expect(readable(item)).toBe(false);
  });
});
