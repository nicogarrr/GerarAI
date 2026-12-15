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

export type ScenarioValues = {
  bear?: number | null;
  base?: number | null;
  bull?: number | null;
};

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
  expected: number | null | undefined,
): boolean {
  if (!probabilities || !values) return false;
  if (typeof expected !== 'number' || !Number.isFinite(expected)) return false;
  let weighted = 0;
  let total = 0;
  for (const key of KEYS) {
    const probability = probabilities[key];
    const value = values[key];
    if (typeof probability !== 'number' || !Number.isFinite(probability)
      || probability < 0 || probability > 1) return false;
    if (typeof value !== 'number' || !Number.isFinite(value)) return false;
    weighted += probability * value;
    total += probability;
  }
  if (total <= 0) return false;
  return Math.abs(weighted / total - expected) <= Math.max(Math.abs(expected) * 0.01, 0.05);
}

export function displayProbabilitiesPercent(
  probabilities: ScenarioProbabilities | null | undefined,
): Record<(typeof KEYS)[number], number> | null {
  if (!probabilities) return null;
  const raw = KEYS.map((key) => probabilities[key]);
  if (raw.some((value) => typeof value !== 'number' || !Number.isFinite(value) || value < 0)) {
    return null;
  }
  const total = raw.reduce<number>((sum, value) => sum + (value as number), 0);
  if (total <= 0) return null;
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
