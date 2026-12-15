import type { components } from '@/lib/research/openapi.generated';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { naFor } from '../format.ts';
// @ts-expect-error TS5097: node --experimental-strip-types necesita la extensión.
import { listingSession } from './candle-close.ts';
// Etiquetas de sesión bilingües: viven en los diccionarios y aquí solo se
// cruzan. Import relativo con atributo por los tests con node
// --experimental-strip-types (mismo patrón que lib/market/flow-text.ts).
import esMarkets from '../i18n/messages/es/markets.json' with { type: 'json' };
import enMarkets from '../i18n/messages/en/markets.json' with { type: 'json' };
export type ExtendedQuote = components['schemas']['ExtendedQuote'];

/** Idioma de las etiquetas: «es» (por defecto) o «en» (Ajustes → Idioma). */
export type QuoteLocale = 'es' | 'en';
const tag = (locale: QuoteLocale) => (locale === 'en' ? 'en-GB' : 'es-ES');
const na = (locale: QuoteLocale) => naFor(locale);

const clock = (timestamp: number, locale: QuoteLocale = 'es') => new Intl.DateTimeFormat(tag(locale), {
    timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hour12: false,
}).format(new Date(timestamp * 1000));
const datedClock = (timestamp: number, locale: QuoteLocale = 'es') => new Intl.DateTimeFormat(tag(locale), {
    timeZone: 'Europe/Madrid', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false,
    timeZoneName: 'short',
}).format(new Date(timestamp * 1000));

// Uso por literal para el guard de i18n (claves consumidas por objeto).
export const EXTENDED_QUOTE_KEY_LITERALS = [
    'markets.quote.pre',
    'markets.quote.post',
    'markets.quote.open',
    'markets.quote.lastPost',
    'markets.quote.lastPre',
    'markets.quote.close',
    'markets.quote.lastRegular',
    'markets.quote.overnight',
    'markets.quote.delayed',
] as const;

const LABELS = { es: esMarkets.quote, en: enMarkets.quote };

export function extendedQuoteLabel(quote: ExtendedQuote | null, locale: QuoteLocale = 'es'): string {
    if (!quote?.source || !validEpoch(quote.timestamp) || !positive(quote.price) || quote.status === 'unavailable') return na(locale);
    const time = datedClock(quote.timestamp, locale);
    const priceSession = quote.price_session;
    if (!priceSession || priceSession === 'cerrado') return na(locale);
    const l = LABELS[locale];
    // Overnight: union sin evidencia de sede (dom 21:00 - vie 04:00 ET; Nasdaq cierra 03:55 y Arca 04:00), solo con barras reales y siempre fechado:
    // nunca se confunde con el cierre regular ni se presenta como precio en vivo.
    if (priceSession === 'overnight') {
        const overnight = `${l.overnight} · ${time}`;
        return quote.status === 'retrasado' ? `${overnight} · ${l.delayed}` : overnight;
    }
    const sameSession = quote.session === priceSession;
    const sessionLabel = priceSession === 'pre' ? l.pre
        : priceSession === 'post' ? l.post : l.open;
    let label: string;
    if (sameSession) {
        label = `${sessionLabel} · ${time}`;
    } else {
        const datedLabel = priceSession === 'post' ? l.lastPost
            : priceSession === 'pre' ? l.lastPre
            : quote.regular_close_timestamp === quote.timestamp ? l.close : l.lastRegular;
        label = `${datedLabel} · ${time}`;
    }
    return quote.status === 'retrasado' ? `${label} · ${l.delayed}` : label;
}

/** Reuse the header wording for derived metrics, without printing N/D as a session. */
export function quoteObservationLabel(quote: ExtendedQuote | null, locale: QuoteLocale): string | null {
    const label = extendedQuoteLabel(quote, locale);
    return label === na(locale) ? null : label;
}

export function quoteTime(timestamp: number | null | undefined, locale: QuoteLocale = 'es'): string {
    return validEpoch(timestamp) ? clock(timestamp, locale) : na(locale);
}

export function quoteDate(timestamp: number | null | undefined, locale: QuoteLocale = 'es'): string {
    return validEpoch(timestamp) ? new Intl.DateTimeFormat(tag(locale), {
        timeZone: 'Europe/Madrid', day: 'numeric', month: 'short',
    }).format(new Date(timestamp * 1000)) : na(locale);
}

/** Session date only: never claim the daily bar's opening time is its close. */
export function quoteSessionDate(value: string | null | undefined, locale: QuoteLocale = 'es'): string {
    if (!isQuoteDay(value)) return na(locale);
    return new Intl.DateTimeFormat(tag(locale), { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(`${value}T12:00:00Z`));
}

function positive(value: unknown): value is number {
    return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

function validEpoch(value: unknown): value is number {
    return positive(value) && Number.isSafeInteger(value) && Number.isFinite(new Date(value * 1000).getTime());
}

function isQuoteDay(value: unknown): value is string {
    return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
        && new Date(`${value}T12:00:00Z`).toJSON()?.slice(0, 10) === value;
}

/** Apply the same validity rules to the SSR seed and subsequent polls. A bad
 * prior must not leak into the OHLC strip even if the change is hidden. */
export function headerQuoteOrNull(q: ExtendedQuote | null): ExtendedQuote | null {
    if (!q || q.status === 'unavailable') return null;
    const { previous_close: price, previous_close_date: date, previous_close_timestamp: epoch } = q;
    if (positive(price) && (date == null || (isQuoteDay(date) && (!q.trading_date || date < q.trading_date)))
        && (epoch == null || (validEpoch(epoch) && epoch < (q.timestamp ?? 0)))) return q;
    return { ...q, previous_close: null, previous_close_date: null, previous_close_timestamp: null };
}

/** The print must agree with the reported session in the listing's time zone.
 * Two matching date fields alone can both refer to a stale session. */
function printSession(q: ExtendedQuote) {
    const { timestamp, trading_date: tradingDay } = q;
    if (!validEpoch(timestamp) || !isQuoteDay(tradingDay)) return null;
    const market = listingSession(q.listing_symbol ?? q.ticker, q.currency);
    const calendar = market && new Intl.DateTimeFormat('sv-SE', { timeZone: market.tz });
    if (calendar && calendar.format(timestamp * 1000) !== tradingDay) return null;
    return { market, calendar, timestamp, tradingDay };
}

/** Daily changes come from a different source (official closes in the DB). */
export function matchesDailyClose(q: ExtendedQuote, symbol: string | null, currency: string | null | undefined): boolean {
    return !!symbol && q.listing_symbol === symbol && q.currency === currency
        && isQuoteDay(q.close_change_date) && isQuoteDay(q.close_change_previous_date)
        && q.close_change_previous_date < q.close_change_date && q.close_change_date === q.trading_date
        && printSession(q) !== null
        && Number.isFinite(q.close_change_percent)
        && (q.close_change == null || (Number.isFinite(q.close_change) && Math.sign(q.close_change) === Math.sign(q.close_change_percent!)));
}

/** Never reconstruct a close from a rounded change, or mix a DB daily change
 * with an extended print. The session of the print can differ from today's. */
export function quoteChangeBasis(q: ExtendedQuote) {
    const regular = q.price_session === 'regular';
    if (regular && q.session !== 'regular') return null;
    if (!regular && q.price_session !== 'pre' && q.price_session !== 'post' && q.price_session !== 'overnight') return null;
    const price = regular ? q.previous_close : q.regular_close;
    const epoch = regular ? q.previous_close_timestamp : q.regular_close_timestamp;
    const date = regular ? q.previous_close_date : q.regular_close_date;
    if (!positive(price) || !positive(q.price)) return null;
    const session = printSession(q);
    if (!session) return null;
    const { market, calendar, timestamp, tradingDay } = session;
    if (epoch != null && (!validEpoch(epoch) || epoch > timestamp)) return null;

    const epochDay = epoch && calendar ? calendar.format(epoch * 1000) : null;
    const day = date ?? epochDay;
    if (!isQuoteDay(day) || (epochDay && day !== epochDay)) return null;
    // The overnight tail until 04:00 ET belongs to the preceding evening.
    if (q.price_session === 'overnight') {
        if (market?.tz !== 'America/New_York' || calendar?.format((timestamp - 4 * 3600) * 1000) !== day) return null;
    } else if (q.price_session === 'post' ? day !== tradingDay : day >= tradingDay) return null;

    // The provider may round to cents or hundredths of a percentage point.
    // Validate the supplied values; never replace a missing one with ours.
    const delta = q.price - price;
    const matches = (value: number | null | undefined, expected: number) => value == null ||
        (Number.isFinite(value) && Math.sign(value) === Math.sign(expected) && Math.abs(value - expected) <= 0.005);
    if (!matches(q.change, delta) || !matches(q.change_percent, delta / price * 100)) return null;
    return { price, day, regular };
}
