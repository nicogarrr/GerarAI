/**
 * Resumen interpretable de una matriz de correlación de cartera.
 *
 * La matriz N×N sola no dice si la cartera diversifica: dos carteras con la
 * misma matriz visual pueden concentrar el riesgo en un par muy correlado y
 * pesado. Se resumen dos cifras sobre los pares fuera de la diagonal:
 *
 * - Correlación media ponderada por peso: media de rho_ij con peso
 *   |w_i * w_j| (los pares que mueven la varianza de la cartera cuentan
 *   más; el signo del peso no, una corta también concentra cola conjunta).
 * - Par más correlado (rho máximo) con sus tickers: el primer sitio donde
 *   mirar si la diversificación es aparente.
 *
 * Pares con rho null/no finito o sin peso conocido se excluyen de la media
 * (nunca cuentan como 0, que fingiría diversificación); el par máximo solo
 * exige rho válido. Sin pares válidos, ambas cifras son null.
 */
export interface CorrelationSummary {
  weightedAverage: number | null;
  maxPair: { left: string; right: string; value: number } | null;
  pairs: number;
}

export function correlationSummary(
  tickers: ReadonlyArray<string>,
  matrix: ReadonlyArray<ReadonlyArray<number | null | undefined>>,
  weights: ReadonlyArray<number | null | undefined>,
): CorrelationSummary {
  let weightedSum = 0;
  let weightTotal = 0;
  let pairs = 0;
  let maxPair: CorrelationSummary['maxPair'] = null;
  for (let i = 0; i < tickers.length; i += 1) {
    for (let j = i + 1; j < tickers.length; j += 1) {
      const value = matrix[i]?.[j];
      if (typeof value !== 'number' || !Number.isFinite(value)) continue;
      pairs += 1;
      if (maxPair === null || value > maxPair.value) {
        maxPair = { left: tickers[i], right: tickers[j], value };
      }
      const wi = weights[i];
      const wj = weights[j];
      if (typeof wi !== 'number' || !Number.isFinite(wi)) continue;
      if (typeof wj !== 'number' || !Number.isFinite(wj)) continue;
      const pairWeight = Math.abs(wi * wj);
      weightedSum += pairWeight * value;
      weightTotal += pairWeight;
    }
  }
  return {
    weightedAverage: weightTotal > 0 ? weightedSum / weightTotal : null,
    maxPair,
    pairs,
  };
}
