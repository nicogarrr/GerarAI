import { describe, expect, it } from 'vitest';

import { CORRELATION_MATRIX_CAP, topWeightIndices } from '@/lib/portfolio/correlation-cap';

describe('topWeightIndices (tope de las matrices de correlación)', () => {
  it('el tope es 25', () => {
    expect(CORRELATION_MATRIX_CAP).toBe(25);
  });

  it('con cap o menos posiciones devuelve todas, en orden', () => {
    expect(topWeightIndices([0.1, 0.5, 0.2], 3)).toEqual([0, 1, 2]);
    expect(topWeightIndices([], 3)).toEqual([]);
  });

  it('elige las de mayor peso y las devuelve en el orden ORIGINAL (submatriz estable), con las grandes al final del input', () => {
    // 6 posiciones, cap 3: pesos 1,2,3 al principio y 40,50,60 al final.
    expect(topWeightIndices([1, 2, 3, 40, 50, 60], 3)).toEqual([3, 4, 5]);
    // grande en medio: no se queda con las primeras.
    expect(topWeightIndices([5, 90, 4, 3, 80, 2], 2)).toEqual([1, 4]);
  });

  it('un peso negativo (corta) pesa por su valor absoluto', () => {
    expect(topWeightIndices([10, -50, 20, 30], 2)).toEqual([1, 3]);
  });

  it('sin peso conocido (null/undefined/NaN) cae por debajo de un cero real, aunque se declare ANTES', () => {
    // null y undefined filed antes que el cero real; cap 1 deja el cero real.
    expect(topWeightIndices([null, undefined, 0, Number.NaN], 1)).toEqual([2]);
    expect(topWeightIndices([null, 0, undefined, 0], 2)).toEqual([1, 3]);
  });

  it('empates conservan el orden de llegada y el borde cae dentro del empate', () => {
    expect(topWeightIndices([7, 7, 7, 9], 2)).toEqual([0, 3]);
    expect(topWeightIndices([7, 9, 7, 7], 3)).toEqual([0, 1, 2]);
  });

  it('con el tope por defecto (25) recorta 40 posiciones a 25 y es la misma lista para filas y columnas', () => {
    const w = Array.from({ length: 40 }, (_, i) => i + 1); // la mayor va última
    const kept = topWeightIndices(w);
    expect(kept).toHaveLength(25);
    expect(kept[0]).toBe(15);
    expect(kept[24]).toBe(39);
    expect(kept).toEqual([...kept].sort((a, b) => a - b));
  });
});
