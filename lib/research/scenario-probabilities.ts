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
