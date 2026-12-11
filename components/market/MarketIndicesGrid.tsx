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
    return (
        // max-sm:gap-2 + max-sm:px-2 (abajo): en /discover la tarjeta útil mide
        // ~115px a 375px (va dentro de una surface-card con p-5) y ni a 14px cabía
        // «24.689,01 ptos.» (121px, medido en prod el 3 dic 2026). Con gap 8px y
        // px 8px la tarjeta sube a ~129px y entra; en Inicio queda más holgura.
        <ul className="grid grid-cols-2 gap-3 max-sm:gap-2 sm:grid-cols-3 xl:grid-cols-6">
            {rows.map((index) => {
                const change = Number.isFinite(index.changePercent) ? index.changePercent : null;
                // F152: la divisa se deriva de la unidad declarada por el
                // backend (marketIndexCurrency); un índice va como número plano.
                const currency = marketIndexCurrency(index.unit);
                const rawValue = currency
                    ? fmt.formatPrice(index.price, currency)
                    : `${fmt.formatNumber(index.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${t('screener.indexPoints')}`;
                // Espacio normal antes de la unidad, siempre: Intl es-ES separa
                // la divisa con un espacio duro («47.054,06 US$») y en la captura
                // de la auditoría 6 se leía pegado («47.054,06US$»), mientras los
                // puntos ya llevaban espacio normal («7.046,57 ptos.»). La celda
                // es `truncate` (una línea), así que el espacio normal no parte
                // la cifra.
                const value = rawValue.replace(/[\u00a0\u202f]/g, ' ');
                const session = typeof index.priceAsOf === 'number' && index.priceAsOf > 0
                    ? fmt.formatMarketDate(index.priceAsOf * 1000, { day: 'numeric', month: 'short' })
                    : null;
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
                        <p className="mt-1 truncate text-xs text-gray-500">
                            {session
                                ? t('home.market.session', { date: session })
                                : t('home.market.dateMissing')}
                        </p>
                    </li>
                );
            })}
        </ul>
    );
}
