import { ThesisDecisionCard } from '@/components/research/ThesisDecisionCard';
import type { ExtendedQuote } from '@/lib/market/extended-quote';

type CardProps = Parameters<typeof ThesisDecisionCard>[0];

/**
 * Lee la MISMA cotización que la cabecera de la ficha (la promesa que lanza la
 * página) para que «Precio actual» y el margen de la tarjeta no puedan diferir
 * del precio del encabezado. Si la lectura falla o no hay precio, la tarjeta
 * cae a rotular el precio de la tesis con su fecha.
 */
export async function LiveThesisDecisionCard({ quote, ...props }: Omit<CardProps, 'livePrice'> & { quote?: Promise<ExtendedQuote | null> }) {
  const read = quote ? await quote : null;
  const live = read && read.status !== 'unavailable' && typeof read.price === 'number' && read.currency
    ? { price: read.price, currency: read.currency }
    : null;
  return <ThesisDecisionCard {...props} livePrice={live} />;
}
