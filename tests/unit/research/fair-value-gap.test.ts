import { describe, expect, it } from 'vitest';

import {
  FAIR_VALUE_GAP_LABELS,
  guardedSafetyMargin,
  guardedStoredSafetyMargin,
  guardedStoredUpside,
  guardedUpside,
  PERCENT_SANITY_REASONS,
  reconcileFairValueGap,
  safetyMarginFromUpside,
  upsideFromSafetyMargin,
} from '@/lib/research/fair-value-gap';

/**
 * Auditoría 15-dic-2026: NVDA +66,3 % (screener) frente a +196,8 %
 * (recomendaciones), AAPL −67,5 % frente a −74 %, UBER +167 % (Inicio)
 * frente a +158,7 % (recomendaciones). El margen es (V−P)/V y el
 * potencial (V−P)/P: dos lecturas con nombre y fórmula propios.
 */
describe('hueco precio ↔ valor justo canónico', () => {
  it('NVDA: el margen del screener y el potencial de recomendaciones son el mismo V/P', () => {
    expect(upsideFromSafetyMargin(0.663)).toBeCloseTo(1.968, 2);
    expect(safetyMarginFromUpside(1.968)).toBeCloseTo(0.663, 3);
    const rec = reconcileFairValueGap(0.663, 1.968);
    expect(rec.consistent).toBe(true);
    expect(rec.marginRatio).toBeCloseTo(2.967, 2);
    expect(rec.upsideRatio).toBeCloseTo(2.968, 3);
  });

  it('AAPL: −67,5 % y −74 % no reconcilian; son entradas distintas, no una cifra', () => {
    const rec = reconcileFairValueGap(-0.675, -0.74);
    expect(rec.consistent).toBe(false);
    expect(rec.marginRatio).toBeCloseTo(0.597, 3);
    expect(rec.upsideRatio).toBeCloseTo(0.26, 3);
    // El margen equivalente al potencial publicado sería ≤ −100 %,
    // nunca el −67,5 % del screener: la discrepancia se declara.
    expect(safetyMarginFromUpside(-0.74)).toBeLessThan(-1);
  });

  it('UBER: mismo potencial, precio en vivo frente a cierre; diferencia declarada pequeña', () => {
    // +167 % (Inicio, precio en vivo) y +158,7 % (recomendaciones,
    // precio a fecha de sesión) implican márgenes próximos: la
    // diferencia es de precio/fecha, no de fórmula.
    expect(safetyMarginFromUpside(1.67)).toBeCloseTo(0.625, 3);
    expect(safetyMarginFromUpside(1.587)).toBeCloseTo(0.613, 3);
    const marginHome = safetyMarginFromUpside(1.67);
    expect(reconcileFairValueGap(marginHome, 1.587).consistent).toBe(true);
  });

  it('sin cifra legible no hay conversión inventada', () => {
    expect(upsideFromSafetyMargin(null)).toBeNull();
    expect(upsideFromSafetyMargin(1)).toBeNull();
    expect(safetyMarginFromUpside(undefined)).toBeNull();
    expect(safetyMarginFromUpside(-1)).toBeNull();
    expect(reconcileFairValueGap(null, 0.5).consistent).toBe(false);
  });

  it('las etiquetas canónicas llevan la fórmula y no comparten nombre', () => {
    for (const locale of ['es', 'en'] as const) {
      expect(FAIR_VALUE_GAP_LABELS[locale].safetyMargin).toContain('(V−P)/V');
      expect(FAIR_VALUE_GAP_LABELS[locale].upside).toContain('(V−P)/P');
      expect(FAIR_VALUE_GAP_LABELS[locale].safetyMargin)
        .not.toBe(FAIR_VALUE_GAP_LABELS[locale].upside);
    }
  });
});

describe('guarda general de porcentajes del valor justo', () => {
  // General para toda empresa: plataforma, pre-revenue, madura, europea.
  it.each([
    ['plataforma', 188, 95, true],
    ['pre-revenue', 3, 50, false], // V/P 0,06: el -1.546 % de ASTS
    ['madura', 160, 95, true],
    ['europea', 42, 38, true],
    ['europea extrema', 400, 38, false],
  ])('%s: margen/potencial solo dentro de la banda 0,2x-5x', (_perfil, value, price, ok) => {
    const margin = guardedSafetyMargin(value, price);
    const upside = guardedUpside(value, price);
    if (ok) {
      expect(margin.value).toBeCloseTo((value - price) / value);
      expect(upside.value).toBeCloseTo((value - price) / price);
      expect(margin.reason).toBeNull();
    } else {
      expect(margin).toEqual({ value: null, reason: 'ratio_out_of_band' });
      expect(upside).toEqual({ value: null, reason: 'ratio_out_of_band' });
      expect(PERCENT_SANITY_REASONS.es.ratio_out_of_band).toContain('muy lejos del precio');
    }
  });

  it('denominador no positivo o casi cero: no calculable con motivo', () => {
    expect(guardedSafetyMargin(-12, 50)).toEqual({ value: null, reason: 'non_positive_value' });
    expect(guardedUpside(0, 50)).toEqual({ value: null, reason: 'non_positive_value' });
    expect(guardedUpside(10, 0)).toEqual({ value: null, reason: 'non_positive_price' });
    expect(guardedSafetyMargin(Number.NaN, 50)).toEqual({ value: null, reason: 'not_finite' });
  });

  it('porcentaje archivado absurdo no se publica', () => {
    expect(guardedStoredSafetyMargin(-15.46)).toEqual({ value: null, reason: 'ratio_out_of_band' });
    expect(guardedStoredSafetyMargin(-0.25)).toEqual({ value: -0.25, reason: null });
    expect(guardedStoredUpside(-15.46)).toEqual({ value: null, reason: 'ratio_out_of_band' });
    expect(guardedStoredUpside(1.67)).toEqual({ value: 1.67, reason: null });
  });
});
