import { describe, expect, it } from 'vitest';

import { correlationSummary } from '@/lib/portfolio/correlation-summary';

describe('correlationSummary', () => {
  it('pondera por |w_i*w_j| y encuentra el par máximo', () => {
    const out = correlationSummary(
      ['A', 'B', 'C'],
      [
        [1, 0.9, 0.1],
        [0.9, 1, 0.2],
        [0.1, 0.2, 1],
      ],
      [0.6, 0.3, 0.1],
    );
    // Pesos de par: AB .18, AC .06, BC .03 -> (.162+.006+.006)/.27
    expect(out.weightedAverage).toBeCloseTo(0.174 / 0.27, 12);
    expect(out.maxPair).toEqual({ left: 'A', right: 'B', value: 0.9 });
    expect(out.pairs).toBe(3);
  });

  it('una corta pesa por tamaño y un rho null no finge diversificación', () => {
    const out = correlationSummary(
      ['A', 'B', 'C'],
      [
        [1, null, 0.5],
        [null, 1, 0.5],
        [0.5, 0.5, 1],
      ],
      [0.5, -0.5, null],
    );
    // Solo AC/BC tienen rho pero C no tiene peso: media N/D, máximo sí.
    expect(out.weightedAverage).toBeNull();
    expect(out.maxPair?.value).toBe(0.5);
    expect(out.pairs).toBe(2);
  });

  it('sin pares válidos devuelve nulls, no ceros', () => {
    expect(correlationSummary(['A'], [[1]], [1])).toEqual({
      weightedAverage: null,
      maxPair: null,
      pairs: 0,
    });
    expect(correlationSummary([], [], [])).toEqual({
      weightedAverage: null,
      maxPair: null,
      pairs: 0,
    });
  });
});
