import { describe, expect, it } from 'vitest';

import { displayProbabilitiesPercent, probabilitiesFootToExpected } from '@/lib/research/scenario-probabilities';

describe('displayProbabilitiesPercent', () => {
  it('suma 100 exacto en el caso NVDA (no 13+64+24=101)', () => {
    const shown = displayProbabilitiesPercent({ bear: 0.125, base: 0.635, bull: 0.24 });
    expect(shown).toEqual({ bear: 12, base: 64, bull: 24 });
    expect((shown?.bear ?? 0) + (shown?.base ?? 0) + (shown?.bull ?? 0)).toBe(100);
  });

  it('no renormaliza repartos que no suman 1 y rechaza incompletos', () => {
    // 13/64/24 en porcentaje y 0,30/0,25/0,15 (suma 0,70) no se
    // renormalizan a 100 en silencio: son de otro modelo o incompletos.
    expect(displayProbabilitiesPercent({ bear: 13, base: 64, bull: 24 })).toBeNull();
    expect(displayProbabilitiesPercent({ bear: 0.3, base: 0.25, bull: 0.15 })).toBeNull();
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

  it.each([0.97, 1.03])('normaliza el redondeo de una suma %s admitida por el motor', (total) => {
    const scaled = { bear: 0.23 * total, base: 0.52 * total, bull: 0.25 * total };
    expect(probabilitiesFootToExpected(scaled, values, 160.54)).toBe(true);
    expect(displayProbabilitiesPercent(scaled)).toEqual({ bear: 23, base: 52, bull: 25 });
  });

  it('no normaliza una suma fuera de tolerancia aunque reprodujera el esperado', () => {
    // Σ p·valor / 0,70 reproduciría el esperado, pero el reparto no es utilizable.
    const scaled = { bear: 0.23 * 0.7, base: 0.52 * 0.7, bull: 0.25 * 0.7 };
    expect(probabilitiesFootToExpected(scaled, values, 160.54)).toBe(false);
  });

  it('valores persistidos como cadena numérica cuadran igual que números', () => {
    const stored = { bear: '40.08', base: '132.25', bull: '330.73' };
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, stored, '160.54',
    )).toBe(true);
    // Cadena vacía o no numérica es ausencia de valor, nunca 0.
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, { ...stored, base: '' }, '160.54',
    )).toBe(false);
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, stored, 'N/D',
    )).toBe(false);
  });

  it('incompletas o sin esperado no cuadran', () => {
    expect(probabilitiesFootToExpected({ bear: 0.5, bull: 0.5 }, values, 160.54)).toBe(false);
    expect(probabilitiesFootToExpected(
      { bear: 0.23, base: 0.52, bull: 0.25 }, values, null,
    )).toBe(false);
    expect(probabilitiesFootToExpected(null, values, 160.54)).toBe(false);
  });
});
