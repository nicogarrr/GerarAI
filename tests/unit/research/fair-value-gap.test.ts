import { describe, expect, it } from 'vitest';

import {
  FAIR_VALUE_GAP_LABELS,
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
