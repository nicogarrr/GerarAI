import { describe, expect, it } from 'vitest';

import { displayProbabilitiesPercent, probabilitiesFootToExpected } from '@/lib/research/scenario-probabilities';

describe('displayProbabilitiesPercent', () => {
  it('suma 100 exacto en el caso NVDA (no 13+64+24=101)', () => {
    const shown = displayProbabilitiesPercent({ bear: 0.125, base: 0.635, bull: 0.24 });
    expect(shown).toEqual({ bear: 12, base: 64, bull: 24 });
    expect((shown?.bear ?? 0) + (shown?.base ?? 0) + (shown?.bull ?? 0)).toBe(100);
  });

  it('normaliza repartos que no suman 1 y rechaza incompletos', () => {
    expect(displayProbabilitiesPercent({ bear: 13, base: 64, bull: 24 })).toEqual({
      bear: 13,
      base: 63,
      bull: 24,
    });
    expect(displayProbabilitiesPercent({ bear: 0.5, base: null, bull: 0.5 })).toBeNull();
    expect(displayProbabilitiesPercent(null)).toBeNull();
  });

  it('no inventa pesos ausentes ni confunde cero con un dato inválido', () => {
    expect(displayProbabilitiesPercent({ bear: 0.5, bull: 0.5 })).toBeNull();
    for (const base of [Number.NaN, Number.POSITIVE_INFINITY, -0.5]) {
      expect(displayProbabilitiesPercent({ bear: 0.5, base, bull: 0.5 })).toBeNull();
    }
    expect(displayProbabilitiesPercent({ bear: 0, base: 0, bull: 0 })).toBeNull();
    expect(displayProbabilitiesPercent({ bear: 0, base: 1, bull: 0 })).toEqual({ bear: 0, base: 100, bull: 0 });
  });
});

describe('probabilitiesFootToExpected', () => {
  const values = { bear: 40.08, base: 132.25, bull: 330.73 };

  it('UBER: probabilidades de otro modelo (28/53/19 %) no cuadran con 160,54', () => {
    // Ponderan 144,16: +11,4 % sin explicar junto al esperado publicado.
    expect(probabilitiesFootToExpected(
      { bear: 0.28, base: 0.53, bull: 0.19 }, values, 160.54,
    )).toBe(false);
  });

  it('probabilidades del motor que ponderan el esperado sí cuadran', () => {
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, values, 160.54,
    )).toBe(true);
  });

  it('incompletas o sin esperado no cuadran', () => {
    expect(probabilitiesFootToExpected({ bear: 0.5, bull: 0.5 }, values, 160.54)).toBe(false);
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, values, null,
    )).toBe(false);
    expect(probabilitiesFootToExpected(null, values, 160.54)).toBe(false);
  });
});
