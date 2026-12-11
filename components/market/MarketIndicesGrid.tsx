import { changeToneClass } from '@/lib/format';
import type { Formatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { MarketIndex } from '@/lib/actions/market.actions';
import { marketIndexName } from '@/lib/market/index-name';
import { marketIndexCurrency } from '@/lib/marketIndexUnit';

/**
 * Rejilla de índices reutilizada por Inicio y Descubrir. Solo pinta lo que
 * devuelve el backend: un índice sin precio o sin fecha se declara, nunca se
 * rellena a cero. El nivel y la variación vienen de la última vela diaria.
 *
 * Frescura: dos cargas con la misma etiqueta
 * «Sesión del 10 dic» mostraban valores distintos (BTC, oro) y parecían un
 * error. La fecha de sesión es UNA para toda la rejilla (el día de la
 * `priceAsOf` más reciente) y cada cifra lleva su hora de última
 * actualización visible: el cambio entre cargas queda explicado por la hora.
 * Una cifra cuya vela es de otro día (p. ej. un índice en fin de semana
 * frente a cripto) muestra su propia fecha y hora, no la de la sesión.
 */
export function MarketIndicesGrid({
    indices,
    error,
    t,
    fmt,
    locale,
    unavailableLabel,
    emptyLabel,
}: {
    indices: MarketIndex[];
    error: unknown;
    t: TranslateFn;
    fmt: Formatters;
    locale: Locale;
    /** Copy de la pantalla que la usa; por defecto, el de Inicio. */
    unavailableLabel?: string;
    emptyLabel?: string;
}) {
    const rows = indices.filter((item) => Number.isFinite(item.price) && item.price > 0);

    if (error) {
        return (
            <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-4 text-sm text-gray-400">
                {unavailableLabel ?? t('home.market.unavailable')}
            </p>
        );
    }
    if (rows.length === 0) {
        return (
            <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-4 text-sm text-gray-400">
                {emptyLabel ?? t('home.market.empty')}
            </p>
        );
    }
    // Instante de cada cifra (ms) o null si el backend no lo declara.
    const asOfMs = (item: MarketIndex): number | null =>
        typeof item.priceAsOf === 'number' && Number.isFinite(item.priceAsOf) && item.priceAsOf > 0
            && Number.isFinite(new Date(item.priceAsOf * 1000).getTime()) ? item.priceAsOf * 1000 : null;
    // Fecha de sesión UNIFICADA: el día de la última actualización de la
    // rejilla (no una por tarjeta, que podían discrepar entre cargas).
    const sessionMs = rows.map(asOfMs).filter((ms): ms is number => ms !== null).sort((a, b) => b - a)[0] ?? null;
    const dayKey = (ms: number) => fmt.formatMarketDate(ms, { year: 'numeric', month: 'numeric', day: 'numeric' });
    const sessionKey = sessionMs === null ? null : dayKey(sessionMs);
    const mixedSessions = sessionKey !== null && rows.some(item => {
        const ms = asOfMs(item);
        return ms !== null && dayKey(ms) !== sessionKey;
    });
    const marketYear = (ms: number) => fmt.formatMarketDate(ms, { year: 'numeric' });
    const sessionYear = sessionMs === null ? null : marketYear(sessionMs);
    const spansYears = sessionYear !== null && rows.some(item => {
        const ms = asOfMs(item);
        return ms !== null && marketYear(ms) !== sessionYear;
    });
    const displayDay = (ms: number) => fmt.formatMarketDate(ms, { day: 'numeric', month: 'short', ...(spansYears ? { year: 'numeric' } : {}) });
    const sessionDay = sessionMs === null ? null : displayDay(sessionMs);
    return (
        <>
        {sessionDay ? (
            <p className={`mb-2 text-xs ${mixedSessions ? 'text-amber-200' : 'text-gray-500'}`} data-testid="market-reference-session">
                {t(mixedSessions ? 'home.market.mixedSessions' : 'home.market.session', { date: sessionDay })}
            </p>
        ) : null}
        {/* max-sm:gap-2 + max-sm:px-2 (abajo): en /discover la tarjeta útil mide
            ~115px a 375px (va dentro de una surface-card con p-5) y ni a 14px cabía
            «24.689,01 ptos.» (121px, medido en prod el 3 dic 2026). Con gap 8px y
            px 8px la tarjeta sube a ~129px y entra; en Inicio queda más holgura. */}
        <ul className="grid grid-cols-2 gap-3 max-sm:gap-2 sm:grid-cols-3 xl:grid-cols-6">
            {rows.map((index) => {
                const change = Number.isFinite(index.changePercent) ? index.changePercent : null;
                // F152: la divisa se deriva de la unidad declarada por el
                // backend (marketIndexCurrency); un índice va como número plano.
                const currency = marketIndexCurrency(index.unit);
                const rawValue = currency
                    ? fmt.formatPrice(index.price, currency)
                    : `${fmt.formatNumber(index.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${t('screener.indexPoints')}`;
// Hora de última actualización de ESTA cifra:
                // sin ella, dos cargas con la misma fecha de
                // sesión y valores distintos parecían un error. Si la vela
                // de la cifra es de otro día que la sesión unificada, se
                // muestra su propia fecha y hora para no mentir sobre el día.
                const ms = asOfMs(index);
                const ownDay = ms === null ? null : displayDay(ms);
                const ownTime = ms === null ? null : fmt.formatMarketDate(ms, { hour: '2-digit', minute: '2-digit' });
                const freshness = ms === null
                    ? t('home.market.dateMissing')
                    : dayKey(ms) === sessionKey
                        ? t('home.market.updatedAt', { time: ownTime as string })
                        : t('home.market.sessionUpdated', { date: ownDay as string, time: ownTime as string });
                // Espacio normal antes de la unidad, siempre: Intl es-ES separa
                // la divisa con un espacio duro («47.054,06 US$») y en la captura
                // real se leía pegado («47.054,06US$»), mientras los puntos ya
                // llevaban espacio normal («7.046,57 ptos.»). La celda es
                // `truncate` (una línea), así que el espacio normal no parte
                // la cifra.
                const value = rawValue.replace(/[\u00a0\u202f]/g, ' ');
                return (
                    <li key={index.symbol} className="surface-card min-w-0 rounded-xl border border-gray-700/60 bg-surface-1 p-3.5 max-sm:px-2 transition-colors hover:border-gray-600/80">
                        <p className="truncate text-xs font-medium text-gray-400" title={marketIndexName(index, locale)}>
                            {marketIndexName(index, locale)}
                        </p>
                        {/* max-sm:text-sm: a 375px la tarjeta útil mide ~136px y
                            «24.689,01 ptos.» a 16px son ~138px — la Nasdaq quedaba
                            «24.689,01 pto…» (medido en prod, 3 dic 2026). A 14px
                            cabe y `truncate` sigue de guarda para valores aún más
                            largos. */}
                        <p className="mt-1 truncate font-mono text-base max-sm:text-sm font-semibold tracking-tight text-gray-100">{value}</p>
                        <p className={`mt-0.5 font-mono text-xs ${changeToneClass(change)}`}>
                            {change === null
                                ? t('home.market.changeMissing')
                                : fmt.formatPercent(change, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                        </p>
                        <p className="mt-1 min-w-0 break-words text-xs leading-4 text-gray-500" data-testid="market-row-freshness">
                            {freshness}
                        </p>
                    </li>
                );
            })}
        </ul>
        </>
    );
}
