/**
 * Dividendo canónico (auditoría 7, hallazgo e; auditoría 6, hallazgo 5).
 *
 * Problema: la rentabilidad por dividendo de NVDA tenía tres valores
 * distintos — 0,39 % en Resumen, 0,6 % en Finanzas («fuentes en
 * desacuerdo») y 0,80 % calculado (1,00/125,15 US$) — y el payout (5,6 %)
 * no reconciliaba con ninguno de los dos BPA.
 *
 * Definiciones canónicas (las mismas que `lib/research/canonical-metrics.ts`
 * fija para todas las métricas; este módulo es el recorte de dividendo
 * para que la PR del dividendo no dependa de esa PR: cuando ambas estén
 * en main, estas dos funciones deben vivir solo en canonical-metrics.ts):
 * - Rentabilidad por dividendo = dividendo anual por acción (DPS, una
 *   sola fuente: el dividendo anual declarado) / precio vigente.
 * - Payout = DPS / BPA TTM, con el MISMO BPA TTM que alimenta el PER.
 *
 * `null` cuando falta una entrada: sin dato no se pinta nada, nunca una
 * cifra inventada ni un 0.
 */

const positive = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0;

/** Rentabilidad por dividendo canónica = DPS / precio vigente. */
export function canonicalDividendYield(dividendPerShare: unknown, price: unknown): number | null {
  if (!positive(dividendPerShare) || !positive(price)) return null;
  return (dividendPerShare as number) / (price as number);
}

/** Payout canónico = DPS / BPA TTM (el mismo BPA que el PER). */
export function canonicalPayout(dividendPerShare: unknown, epsTtm: unknown): number | null {
  if (!positive(dividendPerShare)) return null;
  if (typeof epsTtm !== 'number' || !Number.isFinite(epsTtm) || epsTtm <= 0) return null;
  return (dividendPerShare as number) / epsTtm;
}
