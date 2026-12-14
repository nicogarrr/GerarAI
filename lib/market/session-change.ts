/** A provider's placeholder zero is not a session return without a prior close. */
export function hasPriorClose<T extends { pc?: number | null }>(quote: T | null | undefined): quote is T & { pc: number } {
  return typeof quote?.pc === 'number' && Number.isFinite(quote.pc) && quote.pc > 0;
}
