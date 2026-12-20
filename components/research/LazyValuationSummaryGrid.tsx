'use client';

import dynamic from 'next/dynamic';
import LazyMount from '@/components/ui/lazy-mount';
import type { SummaryQuote } from '@/components/research/ValuationSummaryGrid';

/**
 * Rejilla de valoraciones bajo el pliegue: evita incluir su JS y lanzar
 * /api/valuation-summaries durante la hidratación inicial. Ni el chunk ni la
 * lectura arrancan hasta que la sección se acerca al viewport (400 px).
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

export default function LazyValuationSummaryGrid({ quotes }: { quotes: SummaryQuote[] }) {
  if (quotes.length === 0) return null;
  return (
    <LazyMount rootMargin="400px" fallback={<ValuationGridPlaceholder />}>
      <ValuationSummaryGrid quotes={quotes} />
    </LazyMount>
  );
}
