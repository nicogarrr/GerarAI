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
 * Frescura sin ruido (Nicolás 2026-12-13): nada de frases explicativas
 * («última vela diaria», «sesión de referencia… actualizado…»). Cada
 * índice lleva su fecha de sesión y la hora del corte (Madrid, como en
 * /mercados) junto al nombre: misma métrica y misma foto que Mercados,
 * y si las cachés difieren en minutos la hora lo declara en vez de
 * parecer una contradicción. Sin fecha/hora conocida no se pinta nada:
 * ni «Fecha N/D» ni fecha heredada de otra serie.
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
    const spansYears = referenceKey !== null && rows.some((item) => {
        const key = sessionKeyOf(item);
        return key !== null && key.slice(0, 4) !== referenceKey.slice(0, 4);
    });
    const displayDay = (key: string) => fmt.formatMarketDate(key, {
        day: 'numeric', month: 'short', ...(spansYears ? { year: 'numeric' } : {}),
    });
    // Fuente y corte visibles en la propia rejilla (Inicio, Explorar y
    // Descubrir comparten foto): contrastarla con Mercados no debe exigir
    // abrir la (i). Corte = observacion mas reciente, Madrid como en
    // /mercados; sin hora conocida, solo la fuente, nunca una heredada.
    const cutEpoch = rows.reduce<number | null>((latest, item) => (
        typeof item.priceAsOf === 'number' && Number.isFinite(item.priceAsOf) && item.priceAsOf > 0
            ? Math.max(latest ?? 0, item.priceAsOf)
            : latest
    ), null);
    const cutLabel = cutEpoch !== null
        ? t('home.market.sourceCut', {
            date: new Intl.DateTimeFormat('en-GB', {
                timeZone: 'Europe/Madrid', day: '2-digit', month: '2-digit', year: 'numeric',
            }).format(cutEpoch * 1000),
            time: new Intl.DateTimeFormat('en-GB', {
                timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
            }).format(cutEpoch * 1000),
        })
        : t('home.market.source');
    return (
        <>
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
                const ownSession = ownKey !== null ? displayDay(ownKey) : null;
                const cutTime = typeof index.priceAsOf === 'number' && Number.isFinite(index.priceAsOf) && index.priceAsOf > 0
                    ? new Intl.DateTimeFormat('en-GB', {
                        timeZone: 'Europe/Madrid', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
                    }).format(index.priceAsOf * 1000)
                    : null;
                const otherSession = ownKey !== null && referenceKey !== null && ownKey !== referenceKey;
                return (
                    <li
                        key={index.symbol}
                        className="min-w-0 bg-surface-1 px-3 py-2.5"
                    >
                        <p className="flex min-w-0 items-baseline gap-1.5 text-xs font-medium text-gray-400">
                            <span className="truncate" title={marketIndexName(index, locale)}>
                                {marketIndexName(index, locale)}
                            </span>
                            {/* Sin fecha propia (p. ej. DXY/ASX) se declara: nunca
                                heredada de otra serie ni en blanco. */}
                            <span className={`shrink-0 tabular-nums ${otherSession ? 'text-gray-300' : 'text-gray-500'}`} data-testid="market-row-freshness">
                                {ownSession ? <>{ownSession}{cutTime ? ` · ${cutTime}` : ''}</> : t('home.market.dateUnavailable')}
                            </span>
                        </p>
                        <p className="mt-0.5 flex flex-wrap items-baseline gap-x-2">
                            <span className="truncate text-[15px] font-semibold tracking-tight text-gray-100 tabular-nums">
                                {value}
                            </span>
                            <span className={`text-xs font-medium tabular-nums ${changeToneClass(change, /VIX/i.test(index.symbol))}`}>
                                {change === null
                                    ? t('home.market.changeMissing')
                                    : fmt.formatPercent(change, { fromRatio: false, digits: 2, signDisplay: 'always' })}
                            </span>
                        </p>
                    </li>
                );
            })}
        </ul>
        <p data-testid="market-source-cut" className="mt-1.5 text-xs tabular-nums text-gray-500">{cutLabel}</p>
        </>
    );
}
