import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import type { CanonicalFairValue } from '@/lib/research/fair-value';
import { extendedQuoteLabel, type ExtendedQuote } from '@/lib/market/extended-quote';
import { naFor } from '@/lib/format';
import { createTranslator } from '@/lib/i18n/translate';

type CardProps = Parameters<typeof ThesisDecisionCard>[0];

/**
 * Lee la MISMA cotización que la cabecera de la ficha (la promesa que lanza la
 * página) para que «Precio actual» y el margen de la tarjeta no puedan diferir
 * del precio del encabezado. Si la lectura falla o no hay precio, la tarjeta
 * cae a rotular el precio de la tesis con su fecha.
 */
export async function LiveThesisDecisionCard({ quote, fairValue, quoteSymbol, ...props }: Omit<CardProps, 'livePrice' | 'canonicalFairValue'> & {
  quote?: Promise<ExtendedQuote | null>;
  quoteSymbol?: string | null;
  /** Promesa de la lectura canónica de valor justo (la misma que Vistazo). */
  fairValue?: Promise<CanonicalFairValue | null>;
}) {
  const [read, canonical] = await Promise.all([
    quote?.catch(() => null),
    fairValue?.catch(() => null),
  ]);
  const t = createTranslator(props.locale ?? 'es');
  let live: CardProps['livePrice'] = null;
  if (read && quoteSymbol && read.listing_symbol === quoteSymbol && typeof read.price === 'number' && read.currency
    && typeof read.timestamp === 'number' && Number.isFinite(read.timestamp) && read.timestamp > 0) {
    const quoteLabel = extendedQuoteLabel(read, props.locale);
    if (quoteLabel !== naFor(props.locale)) {
      const current = read.status === 'available' && read.session === 'regular' && read.price_session === 'regular'
        && read.timestamp !== read.regular_close_timestamp;
      live = { price: read.price, currency: read.currency, label: current ? t('research.thesisDecision.price') : quoteLabel };
    }
  }
  const verifiedCanonical = canonical && props.ticker && canonical.ticker?.toUpperCase() !== props.ticker.toUpperCase()
    ? { ...canonical, share_basis: null } : canonical;
  return <ThesisDecisionCard {...props} canonicalFairValue={verifiedCanonical} livePrice={live} />;
}
