import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { OfficialMacroProvider, OfficialMacroRow } from '@/lib/free-sources/official-macro';

export type OfficialMacroSource = { provider: OfficialMacroProvider; attribution: string; url: string; items: OfficialMacroRow[] };

const OBSERVED_LABEL = {
    effective: 'markets.horizon.officialMacroEffective',
    month: 'markets.horizon.officialMacroObserved',
    date: 'markets.horizon.officialMacroObservedDate',
    year: 'markets.horizon.officialMacroObservedYear',
} as const;

/** Source decimals capped at 2 (minimum 2 for the policy rate, 1 for
 * unemployment): upstream floats arrived as «10,2500000001 %». */
function officialPercentDigits(provider: OfficialMacroProvider, value: number): number {
    const [mantissa, exponent = '0'] = String(value).toLowerCase().split('e');
    const decimals = (mantissa.split('.')[1]?.length ?? 0) - Number(exponent);
    return Math.min(2, Math.max(provider === 'ecb' ? 2 : 1, decimals));
}

export function OfficialMacroPanel({ sources, t, fmt }: { sources: OfficialMacroSource[]; t: TranslateFn; fmt: Formatters }) {
    return (
        <section aria-label={t('markets.horizon.officialMacroTitle')} className="mb-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
            <h2 className="text-sm font-semibold text-gray-200">{t('markets.horizon.officialMacroTitle')}</h2>
            {sources.map(({ provider, attribution, url, items }) => (
                <div key={provider} className="mt-2 text-sm text-gray-300">
                    <a href={url} className="inline-flex min-h-11 items-center text-teal-300 underline">{attribution}</a>
                    <ul className="space-y-1">
                        {items.map((item) => (
                            <li key={item.id} className="flex flex-wrap justify-between gap-x-3 gap-y-1">
                                <span>{t(item.labelKey)}</span>
                                <div className="min-w-0 max-w-full tabular-nums">
                                    <p>{item.value === null ? t(item.status === 'stale' ? 'markets.horizon.officialMacroStale' : 'markets.horizon.officialMacroUnavailable') : fmt.formatPercent(item.value, { fromRatio: false, digits: officialPercentDigits(provider, item.value) })}</p>
                                    <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-gray-400">
                                        {item.observed ? <span className="min-w-0">{t(OBSERVED_LABEL[item.observedKind])} <time dateTime={item.observed} className="whitespace-nowrap">{item.observed}</time></span> : null}
                                        {item.datasetUpdated ? <span className="min-w-0">{t('markets.horizon.officialMacroDatasetUpdate')} <time dateTime={item.datasetUpdated} className="whitespace-nowrap">{item.datasetUpdated}</time></span> : null}
                                        {item.fetchedAt ? <span className="min-w-0">{t('markets.horizon.officialMacroFetched')} <time dateTime={item.fetchedAt} className="whitespace-nowrap">{fmt.formatUserDate(item.fetchedAt)}</time></span> : null}
                                    </div>
                                </div>
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
        </section>
    );
}
