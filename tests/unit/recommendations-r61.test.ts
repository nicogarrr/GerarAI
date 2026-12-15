/** R61: conteos duplicados, extremos, publicable y fallback. */
import { describe, expect, it } from 'vitest';

import {
  coverageBlocks,
  decisionScore,
  effectiveVerdict,
  rankingItem,
  saneRecommendationHorizonSummary,
  type Recommendation,
  type RecommendationHorizonSummary,
} from '@/lib/research/recommendations';

const base: Recommendation = {
  ticker: 'ACME', verdict: 'estudiar', verdict_label: 'Comprar ya',
  score: 90, score_max: 100, confidence: 0.9,
  score_components: { valoracion: 30, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 0 },
  confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f', 'dca'], confidence_blocks_total: 10,
  confidence_cap: null, confidence_cap_reason: null, upside_pct: 0.5,
  fair_value: {
    value: 150, currency: 'EUR', source: 'motor', rule: 'dcf', stale: false,
    publishable: true, as_of: '2026-12-01', thesis_version: 1, reason: null,
    plausible: true, },
  price: 100, price_as_of: '2026-12-01', thesis_as_of: '2026-12-01',
  what: 'x', why: [], risks: [], invalidators: [], sources: [],
  missing_data: [], disabled_sources: [], disclaimer: 'x', language: 'es',
};

describe('r61 recomendaciones', () => {
  it('un tope de confianza sin motivo cierra la puerta de estudiar', () => {
    expect(effectiveVerdict(rankingItem(base))).toBe('estudiar');
    expect(effectiveVerdict(rankingItem({ ...base, confidence_cap: 0.5 }))).toBe('vigilar');
  });

  it('la escala es 0-100: 90/1000 no es puntuación decisoria', () => {
    expect(decisionScore(rankingItem({ ...base, score_max: 1000 }))).toBeNull();
    expect(effectiveVerdict(rankingItem({ ...base, score_max: 1000 }))).toBe('vigilar');
  });

  it('un total de bloques absurdo no hunde la cobertura', () => {
    expect(coverageBlocks({
      confidence_blocks_present: ['fair_value', 'price'],
      confidence_blocks_total: 9999,
    })).toEqual({ present: 2, total: 10 });
  });

  it('resumen histórico con 0 empresas o tasa imposible no es publicable', () => {
    const horizon: RecommendationHorizonSummary = {
      samples: 10, distinct_companies: 5, few_samples: false,
      median_realized_return: 0.05, excess_samples: 10,
      excess_distinct_companies: 5, median_excess_return: 0.02,
      beat_benchmark_rate: 0.6, beat_benchmark_rate_ci95: [0.31, 0.83],
      negative_rate: 0.4, negative_rate_ci95: [0.17, 0.69],
    };
    expect(saneRecommendationHorizonSummary(horizon, 3)).toBe(true);
    expect(saneRecommendationHorizonSummary(
      { ...horizon, distinct_companies: 0, excess_distinct_companies: 0, few_samples: true }, 3,
    )).toBe(false);
    expect(saneRecommendationHorizonSummary(
      { ...horizon, beat_benchmark_rate: 0.99, beat_benchmark_rate_ci95: [0.9, 1] }, 3,
    )).toBe(false);
    expect(saneRecommendationHorizonSummary(
      { ...horizon, median_realized_return: null }, 3,
    )).toBe(false);
  });
});
