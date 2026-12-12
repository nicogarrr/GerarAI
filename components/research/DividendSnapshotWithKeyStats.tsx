import { headerPriceOf } from '@/lib/research/analyst-upside';
import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { DividendSnapshotPanel } from '@/components/research/DividendSnapshotPanel';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';
import type { ResearchTtm } from '@/lib/research/ttm-display';

/**
 * Altura (px) del esqueleto del Suspense a 375 px, según el histórico ya
 * conocido. Medida en fixture del panel [medido]: null 798, sin filas 874, 1 fila
 * 835, +37 por fila hasta 7 filas (1057); con más, la tabla topa en max-h-80 y
 * el panel ronda 1084. Se suma un margen de 4 px y se acota en 1088.
 */
export function dividendSkeletonHeightPx(dividends: CompanyDividends | null): number {
  if (dividends === null) return 802;
  const count = dividends.count;
  if (count <= 0) return 878;
  return Math.min(1088, 802 + 37 * count);
}

/** Clase y variable CSS del esqueleto: altura medida en móvil, h-48 desde md. */
export const DIVIDEND_SKELETON_CLASS = 'h-[var(--dividend-skeleton-h)] md:h-48';

/**
 * Dividendos del resumen con los key-stats en su propia promesa (misma que el
 * QuickGlance, una sola petición): la ficha no espera a Yahoo para pintar. Se
 * monta dentro de un Suspense; si la promesa resuelve null el panel declara N/D.
 */
export async function DividendSnapshotWithKeyStats({
  currency,
  dividends,
  keyStatsPromise,
  quotePromise,
  ttmPromise,
}: {
  currency: string | null | undefined;
  dividends: CompanyDividends | null;
  keyStatsPromise: Promise<KeyStats | null>;
  quotePromise?: Promise<ExtendedQuote | null>;
  /** TTM canónico para el payout (mismo BPA que Vistazo, A15). */
  ttmPromise?: Promise<ResearchTtm | null>;
}) {
  const [keyStats, headerQuote, ttm] = await Promise.all([keyStatsPromise, quotePromise, ttmPromise]);
  const quote = headerPriceOf(headerQuote);
  return <DividendSnapshotPanel currency={currency} dividends={dividends} keyStats={keyStats} liveCurrency={quote?.currency} livePrice={quote?.price} ttm={ttm ?? null} />;
}
