import { sameTargetUnit } from '@/lib/analyst-target-currency';
import type { KeyStats } from '@/lib/research/key-stats';

/**
 * Dividendo canónico (auditoría 7, hallazgo e; auditoría 6, hallazgo 5).
 *
 * Problema: la rentabilidad por dividendo de NVDA tenía tres valores
 * distintos — 0,39 % en Resumen, 0,6 % en Finanzas («fuentes en
 * desacuerdo») y 0,80 % calculado (1,00/125,15 US$) — y el payout (5,6 %)
 * no reconciliaba con ninguno de los dos BPA.
 *
 * El rendimiento se calcula solo si el DPS y la cotización tienen la
 * misma divisa y unidad. Sin esos datos se usa el ratio del proveedor,
 * identificado como tal. No se vuelve a calcular el payout con un BPA de
 * Yahoo presentado como si fuera el hecho canónico de Finanzas.
 *
 * `null` cuando falta una entrada: sin dato no se pinta nada, nunca una
 * cifra inventada ni un 0.
 */

const positive = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0;

/** Rentabilidad por dividendo canónica = DPS / precio vigente. */
export function canonicalDividendYield(
  dividendPerShare: unknown,
  price: unknown,
  dpsCurrency: string | null | undefined,
  quoteCurrency: string | null | undefined,
): number | null {
  if (!positive(dividendPerShare) || !positive(price) || !sameTargetUnit(dpsCurrency, quoteCurrency)) return null;
  return dividendPerShare / price;
}

export function dividendYieldReading(
  stats: KeyStats | null,
  price: number | null,
  quoteCurrency: string | null | undefined,
): { value: number; kind: 'derived' | 'provider' } | null {
  const value = canonicalDividendYield(stats?.dividend_rate, price, stats?.currency, quoteCurrency);
  if (value !== null) return { value, kind: 'derived' };
  return positive(stats?.dividend_yield) ? { value: stats.dividend_yield, kind: 'provider' } : null;
}
