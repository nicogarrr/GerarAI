import type { ExtendedQuote } from '@/lib/market/extended-quote';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { hasCurrentQuote, listingStatus } from '@/lib/research/listing-status';

/**
 * Aviso de ficha sin cotización vigente. Espera la misma cotización que pinta
 * la cabecera: si hay precio actual, no hay aviso contradictorio encima.
 */
export async function ListingStaleBanner({
  exchange,
  priceAsOf,
  quote,
}: {
  exchange: string | null | undefined;
  priceAsOf: string | null | undefined | Promise<string | null | undefined>;
  quote?: Promise<ExtendedQuote | null>;
}) {
  const asOf = await priceAsOf;
  const live = quote ? await quote.catch(() => null) : null;
  const now = new Date();
  const [ti, locale, f] = await Promise.all([getT(), getLocale(), getFormat()]);
  // El español conserva su «dd/mm/aaaa»; en inglés la fecha usa el formato del idioma.
  const formatDate = locale === 'en' ? (iso: string) => f.formatMarketDate(iso) : undefined;
  const listing = listingStatus(exchange, asOf, now, hasCurrentQuote(live, now), ti, formatDate);
  return listing.stale ? (
    <p className="rounded-lg border border-gray-600/30 bg-gray-500/10 px-3 py-2 text-sm text-gray-300" role="status">
      {listing.message}
    </p>
  ) : null;
}
