'use client';

import dynamic from 'next/dynamic';
import LazyMount from '@/components/ui/lazy-mount';
import type { SummaryQuote } from '@/components/research/ValuationSummaryGrid';

/**
 * Valoraciones de /portfolio bajo el pliegue: la rejilla vive tras todas las
 * pestañas, pero con import estático su JS viajaba en el bundle inicial y su
 * lectura (/api/valuation-summaries, lotes en el cliente) arrancaba al
 * hidratar, compitiendo con el resumen y el gráfico NAV por red y CPU en
 * móvil. Mismo patrón que el gráfico (dynamic + LazyMount): ni el chunk ni
 * la lectura existen hasta que la sección se acerca al viewport (400 px).
 * Las cifras no cambian: es el mismo componente con las mismas quotes.
 */
const ValuationSummaryGrid = dynamic(
  () => import('@/components/research/ValuationSummaryGrid'),
  { ssr: false, loading: () => <ValuationGridPlaceholder /> },
);

function ValuationGridPlaceholder() {
  return (
    <div aria-hidden="true" className="min-h-40 space-y-2">
      <span className="block h-6 w-56 max-w-full animate-pulse rounded-md bg-muted" />
      <div className="grid min-w-0 gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
        {Array.from({ length: 3 }).map((_, index) => (
          <span className="block h-28 animate-pulse rounded-lg border border-gray-800 bg-surface-1" key={index} />
        ))}
      </div>
    </div>
  );
}

export default function PortfolioValuationSummaryGrid({ quotes }: { quotes: SummaryQuote[] }) {
  if (quotes.length === 0) return null;
  return (
    <LazyMount rootMargin="400px" fallback={<ValuationGridPlaceholder />}>
      <ValuationSummaryGrid quotes={quotes} />
    </LazyMount>
  );
}
