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
 * Ronda A11 (datos-coherencia): el ratio del proveedor es OTRA
 * definición (el trailing yield de Yahoo, de su propia fecha), no el
 * derivado DPS / precio vivo. En vivo, la misma ficha mostraba 0,41 %
 * (proveedor, sin cotización viva) o 0,80 % (derivado, con ella) según
 * llegase la cotización: dos rentabilidades para el mismo dividendo. Los
 * paneles de la ficha piden el derivado con `providerFallback: false`;
 * sin precio vivo la rentabilidad es N/D con motivo, nunca el ratio de
 * otra fecha. El fallback se conserva (opt-in por defecto) para otros
 * usos que ya lo esperan.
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
  options?: { providerFallback?: boolean },
): { value: number; kind: 'derived' | 'provider' } | null {
  const value = canonicalDividendYield(stats?.dividend_rate, price, stats?.currency, quoteCurrency);
  if (value !== null) return { value, kind: 'derived' };
  // Sin dividendo declarado por el proveedor (yield trailing 0 y sin DPS):
  // es un 0 real, no un hueco. El screener ya escribe dividend_yield_ttm=0
  // sin dividendos en 12m; la ficha pintaba N/D para la misma empresa
  // (UBER, A22). Se rotula como proveedor (Yahoo), nunca derivado.
  if (stats && stats.provider_dividend_yield === 0 && !positive(stats.dividend_rate)) {
    return { value: 0, kind: 'provider' };
  }
  if (options?.providerFallback === false) return null;
  return positive(stats?.provider_dividend_yield) ? { value: stats.provider_dividend_yield, kind: 'provider' } : null;
}
