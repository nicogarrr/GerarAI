import { DividendSnapshotPanel } from '@/components/research/DividendSnapshotPanel';
import type { CompanyDividends } from '@/lib/research/dividends';
import type { KeyStats } from '@/lib/research/key-stats';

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
