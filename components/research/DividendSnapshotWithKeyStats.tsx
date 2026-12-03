import { DividendSnapshotPanel } from '@/components/research/DividendSnapshotPanel';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';

/**
 * Altura del esqueleto del Suspense según el histórico ya conocido (llega antes
 * del Suspense). Con tabla llena (>= 7 filas, max-h-80) el panel mide ≈1060 px a
 * 375 px [medido]; con pocas filas, sin histórico o con null mide menos
 * [estimado, sin medir]. Desde md se mantiene h-48.
 */
export function dividendSkeletonHeightClass(dividends: CompanyDividends | null): string {
  const count = dividends?.count ?? 0;
  if (count >= 7) return 'h-[66rem] md:h-48';
  if (count > 0) return 'h-[56rem] md:h-48';
  return 'h-[48rem] md:h-48';
}

/**
 * Dividendos del resumen con los key-stats en su propia promesa (misma que el
 * QuickGlance, una sola petición): la ficha no espera a Yahoo para pintar. Se
 * monta dentro de un Suspense; si la promesa resuelve null el panel declara N/D.
 */
export async function DividendSnapshotWithKeyStats({
  currency,
  dividends,
  keyStatsPromise,
}: {
  currency: string | null | undefined;
  dividends: CompanyDividends | null;
  keyStatsPromise: Promise<KeyStats | null>;
}) {
  const keyStats = await keyStatsPromise;
  return <DividendSnapshotPanel currency={currency} dividends={dividends} keyStats={keyStats} />;
}
