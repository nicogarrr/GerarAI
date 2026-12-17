/**
 * Probabilidades de escenario para mostrar: enteros que suman 100 exacto.
 *
 * Redondear cada probabilidad por su cuenta daba 13+64+24=101 en NVDA
 * (auditoría 2026-12-14). Mayor resto: suelo de cada porcentaje y los
 * puntos que faltan van a los restos más grandes (empate: probabilidad
 * mayor primero). Espejo de `display_probabilities_percent` del backend.
 */
export type ScenarioProbabilities = {
  bear?: number | null;
  base?: number | null;
  bull?: number | null;
};

const KEYS = ['bear', 'base', 'bull'] as const;
const PROBABILITY_SUM_TOLERANCE = 0.05; // Igual que valuation/guardrails.py.

export type ScenarioValues = {
  bear?: number | string | null;
  base?: number | string | null;
  bull?: number | string | null;
};

/** Valor de escenario como número: los persistidos en la tesis llegan
 *  como cadena numérica («160.54») y los listados por ADR como número.
 *  Cadena vacía o no numérica = sin valor, nunca 0. */
function numericValue(value: number | string | null | undefined): number | null {
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value !== 'string' || !value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * True si Σ p·valor reproduce el esperado publicado (tolerancia 1 %, la
 * misma del backend). Auditoría 2026-12-15 (UBER): tesis persistidas
 * antes del arreglo guardan probabilidades del modelo a largo plazo
 * (28/53/19 %) junto a valores del DCF (40,08/132,25/330,73): ponderan
 * 144,16 frente al esperado 160,54. Esas probabilidades no se pintan
 * junto a la tabla; sin cuadre, columna omitida hasta regenerar.
 */
export function probabilitiesFootToExpected(
  probabilities: ScenarioProbabilities | null | undefined,
  values: ScenarioValues | null | undefined,
  expected: number | string | null | undefined,
): boolean {
  if (!probabilities || !values) return false;
  const expectedValue = numericValue(expected);
  if (expectedValue === null) return false;
  let weighted = 0;
  let total = 0;
  for (const key of KEYS) {
    const probability = probabilities[key];
    const value = numericValue(values[key]);
    if (typeof probability !== 'number' || !Number.isFinite(probability)
      || probability < 0 || probability > 1) return false;
    if (value === null) return false;
    weighted += probability * value;
    total += probability;
  }
  // Solo normaliza el redondeo admitido por el backend. Fuera de la
  // tolerancia, no se usa un reparto de otro modelo o incompleto.
  if (Math.abs(total - 1) > PROBABILITY_SUM_TOLERANCE) return false;
  return Math.abs(weighted / total - expectedValue) <= Math.max(Math.abs(expectedValue) * 0.01, 0.05);
}

export function displayProbabilitiesPercent(
  probabilities: ScenarioProbabilities | null | undefined,
): Record<(typeof KEYS)[number], number> | null {
  if (!probabilities) return null;
  const raw = KEYS.map((key) => probabilities[key]);
  if (raw.some((value) => typeof value !== 'number' || !Number.isFinite(value) || value < 0 || value > 1)) {
    return null;
  }
  const total = raw.reduce<number>((sum, value) => sum + (value as number), 0);
  // No convierte un reparto incompleto en porcentajes de apariencia válida.
  if (Math.abs(total - 1) > PROBABILITY_SUM_TOLERANCE) return null;
  const exact = KEYS.map((key, i) => ((raw[i] as number) / total) * 100);
  const shown = exact.map((value) => Math.floor(value));
  const missing = 100 - shown.reduce((sum, value) => sum + value, 0);
  const order = KEYS.map((_, i) => i).sort(
    (a, b) =>
      exact[b] - shown[b] - (exact[a] - shown[a]) ||
      exact[b] - exact[a] ||
      a - b,
  );
  for (const i of order.slice(0, missing)) shown[i] += 1;
  return { bear: shown[0], base: shown[1], bull: shown[2] };
}
