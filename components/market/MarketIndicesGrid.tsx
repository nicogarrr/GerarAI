import { changeToneClass } from '@/lib/format';
import type { Formatters } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { MarketIndex } from '@/lib/actions/market.actions';
import { marketIndexName } from '@/lib/market/index-name';
import { marketIndexCurrency } from '@/lib/marketIndexUnit';

/**
 * Tira compacta de índices reutilizada por Inicio y Descubrir. Solo pinta lo
 * que devuelve el backend: un índice sin precio se declara, nunca se rellena
 * a cero. El nivel y la variación vienen de la última vela diaria.
 *
 * Frescura, una sola vez: la sesión de referencia (día de vela más reciente)
 * y la última actualización (observación más reciente, fecha y hora en la
 * zona del usuario) van en una línea sobre la tira. Antes cada tarjeta
 * llevaba su «Actualizado HH:MM» con el inicio de la vela en hora de Nueva
 * York (09:30/00:00/19:00), que ni era la actualización ni se entendía.
 * Una serie de otra sesión (BTC en sábado frente a índices del viernes)
 * declara su propio día junto al nombre; no hereda el de referencia.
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
    // Día de sesión de cada serie: sessionDate del backend; respuestas legacy
    // sin él caen al día de priceAsOf en zona de mercado.
    const sessionKeyOf = (item: MarketIndex): string | null => {
        if (typeof item.sessionDate === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item.sessionDate)) {
            return item.sessionDate;
        }
        return typeof item.priceAsOf === 'number' && Number.isFinite(item.priceAsOf) && item.priceAsOf > 0
            ? new Intl.DateTimeFormat('en-CA', {
                timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
            }).format(item.priceAsOf * 1000)
            : null;
    };
    const sessionKeys = rows.map(sessionKeyOf).filter((key): key is string => key !== null).sort();
    const referenceKey = sessionKeys[sessionKeys.length - 1] ?? null;
    const mixedSessions = referenceKey !== null && rows.some((item) => {
        const key = sessionKeyOf(item);
        return key !== null && key !== referenceKey;
    });
    const spansYears = referenceKey !== null && rows.some((item) => {
        const key = sessionKeyOf(item);
        return key !== null && key.slice(0, 4) !== referenceKey.slice(0, 4);
    });
    const displayDay = (key: string) => fmt.formatMarketDate(key, {
        day: 'numeric', month: 'short', ...(spansYears ? { year: 'numeric' } : {}),
    });
    // Última observación de la tira, en hora del usuario y con fecha: una
    // sola línea para toda la sección, no una hora huérfana por tarjeta.
    const updatedMs = rows
        .map((item) => (typeof item.priceAsOf === 'number' && Number.isFinite(item.priceAsOf) && item.priceAsOf > 0
            ? item.priceAsOf * 1000 : null))
        .filter((ms): ms is number => ms !== null)
        .sort((a, b) => b - a)[0] ?? null;
    const freshnessParts: string[] = [];
    if (referenceKey) {
        freshnessParts.push(t(mixedSessions ? 'home.market.mixedSessions' : 'home.market.session', {
            date: displayDay(referenceKey),
        }));
    }
    if (updatedMs !== null) {
        freshnessParts.push(t('home.market.updatedDateTime', {
            date: fmt.formatUserDate(updatedMs, { day: 'numeric', month: 'short' }),
            time: fmt.formatUserDate(updatedMs, { hour: '2-digit', minute: '2-digit' }),
        }));
    }
    return (
        <>
            {freshnessParts.length > 0 ? (
                <p
                    className={`mb-2 text-xs ${mixedSessions ? 'text-amber-200' : 'text-gray-500'}`}
                    data-testid="market-reference-session"
                >
                    {freshnessParts.join(' · ')}
                </p>
            ) : null}
            <ul className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-gray-700/60 bg-gray-700/40 sm:grid-cols-3 xl:grid-cols-5">
                {rows.map((index) => {
                    const change = Number.isFinite(index.changePercent) ? index.changePercent : null;
                    // F152: la divisa se deriva de la unidad declarada por el
                    // backend (marketIndexCurrency); un índice va como número plano.
                    const currency = marketIndexCurrency(index.unit);
                    const rawValue = currency
                        ? fmt.formatPrice(index.price, currency)
                        : `${fmt.formatNumber(index.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${t('screener.indexPoints')}`;
                    // Espacio normal antes de la unidad, siempre: Intl es-ES
                    // separa la divisa con un espacio duro que en captura se
                    // leía pegado («47.054,06US$»).
                    const value = rawValue.replace(/[\u00a0\u202f]/g, ' ');
                    const ownKey = sessionKeyOf(index);
                    const ownSession = ownKey !== null && referenceKey !== null && ownKey !== referenceKey
                        ? displayDay(ownKey)
                        : null;
                    return (
                        <li
                            key={index.symbol}
                            className="min-w-0 bg-surface-1 px-3 py-2.5"
                        >
                            <p className="flex min-w-0 items-baseline gap-1.5 text-xs font-medium text-gray-400">
                                <span className="truncate" title={marketIndexName(index, locale)}>
                                    {marketIndexName(index, locale)}
                                </span>
                                {ownSession ? (
                                    <span className="shrink-0 text-amber-200" data-testid="market-row-freshness">
                                        {ownSession}
                                    </span>
                                ) : ownKey === null ? (
                                    <span className="shrink-0 text-gray-500" data-testid="market-row-freshness">
                                        {t('home.market.dateMissing')}
                                    </span>
                                ) : null}
                            </p>
                            <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
                                <span className="truncate text-[15px] font-semibold tracking-tight text-gray-100 tabular-nums">
                                    {value}
                                </span>
                                <span className={`text-xs font-medium tabular-nums ${changeToneClass(change)}`}>
                                    {change === null
                                        ? t('home.market.changeMissing')
                                        : fmt.formatPercent(change, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                                </span>
                            </p>
                        </li>
                    );
                })}
            </ul>
        </>
    );
}
