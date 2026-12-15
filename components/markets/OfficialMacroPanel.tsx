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

/** Periodo observado en el idioma activo: el backend manda «2026-10»,
 * «2026» o «2026-10-15» en crudo y se pintaba tal cual. */
function observedLabel(item: OfficialMacroRow, fmt: Formatters): string | null {
    if (!item.observed) return null;
    if (item.observedKind === 'year') return item.observed;
    if (item.observedKind === 'month') return fmt.formatUserDate(`${item.observed}-01`, { month: 'long', year: 'numeric' }, item.observed);
    return fmt.formatUserDate(item.observed, undefined, item.observed);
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
                                    <p>{item.value === null ? t(item.status === 'stale' ? 'markets.horizon.officialMacroStale' : 'markets.horizon.officialMacroUnavailable') : fmt.formatMacroRate(item.value, { minDigits: provider === 'ecb' ? 2 : 1 })}</p>
                                    <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-gray-400">
                                        {item.observed ? <span className="min-w-0">{t(OBSERVED_LABEL[item.observedKind])} <time dateTime={item.observed} className="whitespace-nowrap">{observedLabel(item, fmt)}</time></span> : null}
                                        {item.datasetUpdated ? <span className="min-w-0">{t('markets.horizon.officialMacroDatasetUpdate')} <time dateTime={item.datasetUpdated} className="whitespace-nowrap">{fmt.formatUserDate(item.datasetUpdated, undefined, item.datasetUpdated)}</time></span> : null}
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
