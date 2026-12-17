/** Cordura de recomendaciones: puerta explícita, curva de potencial
 *  extremo, veredicto coherente y plazo duro de carga. Funciones puras. */
import { describe, expect, it } from 'vitest';

import {
  cappedValuationPoints,
  coverageBlocks,
  decisionScore,
  effectiveVerdict,
  rankingItem,
  recommendationFunnel,
  isExtremeUpside,
  qualityCompleteness,
  saneRecommendationHorizonSummary,
  studyBlocker,
  valuationDecisionGrade,
  valuationPointsCap,
  withRecommendationsDeadline,
  type Recommendation,
  type RecommendationHorizonSummary,
} from '@/lib/research/recommendations';

const base: Recommendation = {
  ticker: 'ACME',
  verdict: 'estudiar',
  verdict_label: 'Estudiar',
  score: 95,
  score_max: 100,
  confidence: 0.8,
  score_components: { valoracion: 35, tesis: 10, analistas: 10, screener: 10, catalizadores: 10, noticias: 5, insider: 5, institucional: 5, dca: 5, cartera: 0 },
  confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'],
  confidence_blocks_total: 10,
  confidence_cap: null,
  confidence_cap_reason: null,
  upside_pct: 0.5,
  fair_value: {
    value: 150, currency: 'EUR', source: 'motor', rule: 'dcf',
    stale: false, publishable: true, as_of: '2026-12-10',
    thesis_version: 3, reason: null, plausible: true,
  },
  price: 100,
  what: 'x', why: [], risks: [], invalidators: [], sources: [],
  missing_data: [], disabled_sources: [],
  disclaimer: 'Not financial advice.', language: 'es',
};

describe('curva de cordura del potencial', () => {
  it('el máximo exige ~+100 % y el extremo no puntúa ni se publica', () => {
    expect(valuationPointsCap(1)).toBe(35);
    expect(valuationPointsCap(1.01)).toBe(0);
    expect(valuationPointsCap(1.66)).toBe(0);
    expect(valuationPointsCap(1.87)).toBe(0);
    expect(valuationPointsCap(4)).toBe(0);
    expect(valuationPointsCap(0.3)).toBe(26);
  });
  it('fuera de banda o sin potencial no hay puntos', () => {
    expect(valuationPointsCap(4.01)).toBe(0);
    expect(valuationPointsCap(-0.81)).toBe(0);
    expect(valuationPointsCap(null)).toBe(0);
    expect(valuationPointsCap(Number.NaN)).toBe(0);
  });
});

describe('puerta explícita (fail-closed)', () => {
  it('publicable/vigente/plausible con potencial en banda pasa', () => {
    expect(valuationDecisionGrade(rankingItem(base))).toBe(true);
  });
  it('plausible nulo, stale ausente o potencial ausente cierran la puerta', () => {
    const noPlausible = rankingItem({ ...base, fair_value: { ...base.fair_value!, plausible: null } });
    expect(valuationDecisionGrade(noPlausible)).toBe(false);
    expect(cappedValuationPoints(noPlausible)).toBe(0);
    const noStale = rankingItem(base);
    delete (noStale.fair_value as Record<string, unknown>).stale;
    expect(valuationDecisionGrade(noStale)).toBe(false);
    expect(valuationDecisionGrade(rankingItem({ ...base, upside_pct: null }))).toBe(false);
    expect(valuationDecisionGrade(rankingItem({ ...base, upside_pct: 26.06 }))).toBe(false);
  });
  it('+166 % cacheado con 35/35: puerta cerrada, sin puntos ni estudiar', () => {
    const row = rankingItem({ ...base, upside_pct: 1.66 });
    expect(valuationDecisionGrade(row)).toBe(false);
    expect(cappedValuationPoints(row)).toBe(0);
    // La puntuación decisoria pierde la valoración entera (60 del resto).
    expect(decisionScore(row)).toBe(60);
    expect(effectiveVerdict(row)).toBe('vigilar');
    expect(studyBlocker({ ...row, verdict: 'vigilar' })).toBe('extreme_upside');
    // Bloqueo declarado por el motor nuevo (upside ya viene null).
    const declared = rankingItem({
      ...base, verdict: 'vigilar', upside_pct: null,
      confidence_cap: 0.5, confidence_cap_reason: 'extreme_upside',
      study_blockers: ['extreme_upside'],
    });
    expect(studyBlocker(declared)).toBe('extreme_upside');
    expect(valuationDecisionGrade(declared)).toBe(false);
  });
});

describe('veredicto coherente', () => {
  it('estudiar legítimo se mantiene; tras la puerta cerrada baja a vigilar', () => {
    expect(effectiveVerdict(rankingItem(base))).toBe('estudiar');
    const indicative = rankingItem({
      ...base,
      confidence_cap: 0.5,
      confidence_cap_reason: 'not_publishable',
      fair_value: { ...base.fair_value!, publishable: false },
    });
    expect(effectiveVerdict(indicative)).toBe('vigilar');
  });
  it('el embudo no cuenta plausible nulo como plausible', () => {
    const row = rankingItem({ ...base, verdict: 'vigilar', fair_value: { ...base.fair_value!, plausible: null } });
    const funnel = recommendationFunnel([row]);
    expect(funnel).toMatchObject({ evaluated: 1, publishable: 1, fresh: 1, plausible: 0, study: 0 });
  });
});

describe('motivo llano de no llegar a estudiar', () => {
  it('+166 % con confianza 70 %: frena el extremo, no la puntuación', () => {
    const row = rankingItem({
      ...base, verdict: 'vigilar', score: 44, confidence: 0.7, upside_pct: 1.66,
      score_components: { valoracion: 35, tesis: 0, analistas: 5, screener: 4, catalizadores: 3, noticias: 0, insider: 0, institucional: 0, dca: 0, cartera: 0 },
      confidence_blocks_present: ['fair_value', 'price', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f'],
    });
    expect(decisionScore(row)).toBe(9);
    expect(studyBlocker(row)).toBe('extreme_upside');
    expect(isExtremeUpside(row)).toBe(true);
    expect(isExtremeUpside(rankingItem({ ...base, upside_pct: 0.5 }))).toBe(false);
  });
  it('orientativo, desactualizado o fuera de banda: ese es el motivo, en orden de embudo', () => {
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', confidence_cap: 0.5, confidence_cap_reason: 'not_publishable',
      fair_value: { ...base.fair_value!, publishable: false },
    }))).toBe('not_publishable');
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', fair_value: { ...base.fair_value!, stale: true },
    }))).toBe('stale');
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', upside_pct: 26.06,
    }))).toBe('upside_out_of_band');
    expect(studyBlocker(rankingItem(base))).toBeNull();
    // Bloqueos declarados por el motor que la recomputación perdía:
    // sin valor justo y divisa no comparable tienen motivo propio.
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', fair_value: null, study_blockers: ['no_fair_value'],
    }))).toBe('no_fair_value');
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', study_blockers: ['currency_mismatch'],
    }))).toBe('currency_mismatch');
    // Un bloqueo desconocido no se pinta crudo: cae a la recomputación.
    expect(studyBlocker(rankingItem({
      ...base, verdict: 'vigilar', study_blockers: ['bloqueo_nuevo'],
      fair_value: { ...base.fair_value!, stale: true },
    }))).toBe('stale');
  });
  it('el embudo acaba en el conteo «para estudiar» del resumen', () => {
    const funnel = recommendationFunnel([rankingItem(base), rankingItem({ ...base, ticker: 'OTRA', verdict: 'vigilar' })]);
    expect(funnel.study).toBe(1);
    expect(funnel.study).toBeLessThanOrEqual(funnel.confidence);
    expect(funnel.confidence).toBeLessThanOrEqual(funnel.score);
  });
});

describe('plazo duro de carga', () => {
  it('resuelve ok, timeout y error sin rechazar ni colgarse', async () => {
    await expect(withRecommendationsDeadline(async () => 7, 1000)).resolves.toEqual({ status: 'ok', value: 7 });
    await expect(
      withRecommendationsDeadline(() => new Promise(() => {}), 10),
    ).resolves.toEqual({ status: 'timeout' });
    const boom = new Error('motor caído');
    await expect(
      withRecommendationsDeadline(async () => { throw boom; }, 1000),
    ).resolves.toEqual({ status: 'error', error: boom });
  });
});

describe('extremos r62: fechas, cordura y duplicados', () => {
  it('declaredIsoDate solo acepta días reales no futuros', async () => {
    const { declaredIsoDate } = await import('@/lib/research/recommendations');
    const now = new Date('2026-12-15T12:00:00Z');
    expect(declaredIsoDate('2026-12-14', now)).toBe('2026-12-14');
    expect(declaredIsoDate('2026-12-14T23:00:00Z', now)).toBe('2026-12-14');
    expect(declaredIsoDate('2026-02-30', now)).toBeNull();
    expect(declaredIsoDate('9999-01-01', now)).toBeNull();
    expect(declaredIsoDate('ayer', now)).toBeNull();
    expect(declaredIsoDate(20261214, now)).toBeNull();
  });
  it('fecha del valor justo futura cierra la puerta aunque stale=false', () => {
    const row = rankingItem({ ...base, fair_value: { ...base.fair_value!, as_of: '9999-01-01' } });
    expect(valuationDecisionGrade(row)).toBe(false);
    expect(cappedValuationPoints(row)).toBe(0);
    expect(effectiveVerdict(row)).toBe('vigilar');
  });
  it('confianza imposible o precio fechado en el futuro baja estudiar a vigilar', () => {
    expect(effectiveVerdict(rankingItem({ ...base, confidence: 2 }))).toBe('vigilar');
    expect(effectiveVerdict(rankingItem({ ...base, confidence: Number.NaN }))).toBe('vigilar');
    expect(effectiveVerdict(rankingItem({ ...base, price_as_of: '9999-01-01' }))).toBe('vigilar');
    expect(effectiveVerdict(rankingItem({ ...base, thesis_as_of: '2026-13-01' }))).toBe('vigilar');
  });
  it('puntuación imposible se lee sin puntuación, no manda en el ranking', () => {
    expect(decisionScore(rankingItem({ ...base, score: 9999 }))).toBeNull();
    expect(decisionScore(rankingItem({ ...base, score: Number.NaN }))).toBeNull();
    expect(decisionScore(rankingItem({ ...base, score: -5 }))).toBeNull();
    expect(decisionScore(rankingItem({ ...base, score_max: 0 }))).toBeNull();
  });
  it('el embudo no deja pasar un potencial fuera de banda hasta confianza', () => {
    const row = rankingItem({ ...base, upside_pct: 26.06 });
    const funnel = recommendationFunnel([row]);
    expect(funnel).toMatchObject({ evaluated: 1, plausible: 1, upside: 0, score: 0, confidence: 0, study: 0 });
  });
  it('duplicados por capitalización cuentan una vez en el embudo', () => {
    const funnel = recommendationFunnel([rankingItem(base), rankingItem({ ...base, ticker: 'acme' })]);
    expect(funnel.evaluated).toBe(1);
  });
});

describe('extremos r63: cobertura, histórico y veredicto desconocido', () => {
  it('la cobertura cuenta solo bloques canónicos, sin duplicados ni recorte del total', () => {
    expect(coverageBlocks({
      confidence_blocks_present: ['fair_value', 'fair_value', 'inventado', 'price'],
      confidence_blocks_total: 10,
    })).toEqual({ present: 2, total: 10 });
    expect(coverageBlocks({
      confidence_blocks_present: ['fair_value', 'price', 'thesis', 'news'],
      confidence_blocks_total: 2,
    })).toEqual({ present: 4, total: 4 });
    expect(coverageBlocks({ confidence_blocks_present: undefined, confidence_blocks_total: undefined })).toBeNull();
  });

  const horizon = (over: Partial<RecommendationHorizonSummary> = {}): RecommendationHorizonSummary => ({
    samples: 40, distinct_companies: 8, few_samples: true,
    median_realized_return: 0.05, excess_samples: 30, excess_distinct_companies: 7,
    median_excess_return: 0.02, beat_benchmark_rate: 0.6,
    beat_benchmark_rate_ci95: [0.42, 0.75], negative_rate: 0.4,
    negative_rate_ci95: [0.26, 0.56], ...over,
  });

  it('un resumen histórico que cuadra pasa; conteos/tasas imposibles no', () => {
    expect(saneRecommendationHorizonSummary(horizon(), 10)).toBe(true);
    expect(saneRecommendationHorizonSummary(horizon({ distinct_companies: 41 }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({ excess_samples: 41 }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({ beat_benchmark_rate: 2.5 }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({ beat_benchmark_rate_ci95: [0.7, 0.8] }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({ median_realized_return: -1.5 }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({ few_samples: false }), 10)).toBe(false);
    expect(saneRecommendationHorizonSummary(horizon({
      excess_samples: 0, excess_distinct_companies: 0,
      median_excess_return: null, beat_benchmark_rate: null, beat_benchmark_rate_ci95: null,
    }), 10)).toBe(true);
    expect(saneRecommendationHorizonSummary(horizon({ excess_samples: 0, excess_distinct_companies: 0 }), 10)).toBe(false);
  });

  it('un veredicto desconocido se lee sin base y suma en los conteos', () => {
    const row = rankingItem({ ...base, verdict: 'comprar' as Recommendation['verdict'] });
    expect(effectiveVerdict(row)).toBe('sin_base');
  });
});

describe('coherencia bloques/confianza/puntuación (ronda 15-dic b)', () => {
  it('0 bloques presentes con confianza 80 % no sostiene estudiar', () => {
    const row = rankingItem({ ...base, confidence_blocks_present: [] });
    expect(effectiveVerdict(row)).toBe('vigilar');
    expect(recommendationFunnel([row])).toMatchObject({ confidence: 0, study: 0 });
  });
  it('confianza por encima de la cobertura declarada baja a vigilar', () => {
    const row = rankingItem({
      ...base, confidence: 0.9,
      confidence_blocks_present: ['fair_value', 'price'],
    });
    expect(effectiveVerdict(row)).toBe('vigilar');
  });
  it('la puntuación no supera lo que ganan los bloques declarados', () => {
    // 90 puntos con solo 30 en bloques, y 95 con todos los bloques a cero.
    expect(decisionScore(rankingItem({
      ...base, score: 90, upside_pct: 0.5, score_components: { valoracion: 30 },
    }))).toBe(30);
    expect(decisionScore(rankingItem({
      ...base, score_components: { valoracion: 0, tesis: 0, analistas: 0 },
    }))).toBe(0);
    // Un bloque extremo se acota a su máximo también en la suma.
    expect(decisionScore(rankingItem({
      ...base, score_components: { valoracion: 0, tesis: 999, analistas: -4 },
    }))).toBe(10);
  });
  it('una puntuación por debajo del desglose no se resta dos veces', () => {
    // 20 puntos con 35 de valoración desactualizada leía 0 y el ranking
    // perdía el orden entre filas bajas.
    const row = rankingItem({
      ...base, score: 20, confidence_cap: 0.6, confidence_cap_reason: 'stale_fair_value',
      fair_value: { ...base.fair_value!, stale: true },
    });
    expect(decisionScore(row)).toBe(20);
  });
});

describe('coherencia de modelos y umbral rec-v3 (15-dic)', () => {
  it('cifra fuera de su rango: la puerta cierra y el motivo es la discrepancia', () => {
    const row = rankingItem({
      ...base, verdict: 'vigilar', confidence: 0.5,
      confidence_cap: 0.5, confidence_cap_reason: 'model_discrepancy',
      fair_value: { ...base.fair_value!, scenario_range: { low: 300, high: 400 }, model_discrepancy: true },
    });
    expect(valuationDecisionGrade(row)).toBe(false);
    expect(studyBlocker(row)).toBe('model_discrepancy');
    expect(effectiveVerdict({ ...row, verdict: 'estudiar' })).toBe('vigilar');
  });
  it('tope suave (rango ancho) baja confianza pero no cierra la puerta', () => {
    const row = rankingItem({
      ...base, confidence: 0.6,
      confidence_cap: 0.6, confidence_cap_reason: 'wide_scenario_range',
    });
    expect(valuationDecisionGrade(row)).toBe(true);
    expect(effectiveVerdict(row)).toBe('estudiar');
    // Un tope suave con otro valor es incoherente y cierra.
    expect(valuationDecisionGrade({ ...row, confidence_cap: 0.5 })).toBe(false);
  });
  it('potencial alto sin corroboración no llega a estudiar; corroborado sí', () => {
    const solo = rankingItem({
      ...base, score: 40, upside_pct: 0.5, confidence: 0.6,
      score_components: { valoracion: 30, tesis: 10 },
      confidence_blocks_present: ['fair_value', 'price', 'thesis', 'news', 'catalysts', 'screener'],
    });
    expect(effectiveVerdict(solo)).toBe('vigilar');
    expect(studyBlocker({ ...solo, verdict: 'vigilar' })).toBe('score_below_threshold');
    const corroborada = rankingItem({
      ...base, score: 52, upside_pct: 0.5, confidence: 0.6,
      score_components: { valoracion: 30, tesis: 10, noticias: 5, catalizadores: 7 },
      confidence_blocks_present: ['fair_value', 'price', 'thesis', 'news', 'catalysts', 'screener'],
    });
    expect(effectiveVerdict(corroborada)).toBe('estudiar');
    expect(recommendationFunnel([corroborada])).toMatchObject({ score: 1, study: 1 });
  });
});

describe('calidad de señal frente a completitud', () => {
  it('separa señal y cobertura también en respuestas antiguas sin los campos', () => {
    const row = rankingItem(base);
    // Señal: valoración acotada 30 (+50 %) + analistas 10 + noticias 5 +
    // insider 5 + institucional 5 + DCA 5 = 60/65; completitud: 8 de 10.
    expect(qualityCompleteness(row)).toEqual({ quality: 92, completeness: 80 });
  });
  it('datos completos pero señal floja no leen como calidad alta', () => {
    const row = rankingItem({
      ...base, verdict: 'vigilar', score: 40, upside_pct: 0.02,
      quality_score: 9999, completeness_score: 100,
      score_components: { valoracion: 10, tesis: 10, analistas: 0, screener: 10, catalizadores: 10, noticias: 0, insider: 0, institucional: 0, dca: 0, cartera: 0 },
      confidence_blocks_present: ['fair_value', 'price', 'thesis', 'analysts', 'screener', 'catalysts', 'news', 'insider_13f', 'dca', 'portfolio'],
    });
    // quality_score imposible se descarta y se recalcula del desglose.
    expect(qualityCompleteness(row)).toEqual({ quality: 15, completeness: 100 });
  });
  it('los bloqueos del motor viajan a la fila saneados', () => {
    const row = rankingItem({ ...base, study_blockers: ['not_publishable'], study_blocker_reason: 'borrador' });
    expect(row.study_blockers).toEqual(['not_publishable']);
    expect(row.study_blocker_reason).toBe('borrador');
  });
});
