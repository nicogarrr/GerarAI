import { formatYear, type Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import type { OfficialMacroProvider, OfficialMacroRow } from '@/lib/free-sources/official-macro';
import { InfoTip } from '@/components/ui/info-tip';

export type OfficialMacroSource = { provider: OfficialMacroProvider; attribution: string; url: string; items: OfficialMacroRow[] };

const OBSERVED_LABEL = {
    effective: 'markets.horizon.officialMacroEffective',
    month: 'markets.horizon.officialMacroObserved',
    date: 'markets.horizon.officialMacroObservedDate',
    year: 'markets.horizon.officialMacroObservedYear',
} as const;

/** Nombre corto y legible de la fuente; la atribución completa (en
 * inglés, tal como la exige la licencia) vive tras la (i), no como
 * titular de cada grupo. */
const SOURCE_NAME_KEYS: Record<OfficialMacroProvider, TranslationKey> = {
    ecb: 'markets.horizon.sourceCopy.ecbData.name',
    eurostat: 'markets.horizon.sourceCopy.eurostat.name',
    bis: 'markets.horizon.sourceCopy.bis.name',
    dbnomics: 'markets.horizon.sourceCopy.dbnomics.name',
};

/** Periodo observado en el idioma activo: el backend manda «2026-10»,
 * «2026» o «2026-10-15» en crudo y se pintaba tal cual. El año va sin
 * separador de miles (formatYear), nunca «2.026». */
function observedLabel(item: OfficialMacroRow, fmt: Formatters): string | null {
    if (!item.observed) return null;
    if (item.observedKind === 'year') return formatYear(item.observed, item.observed, fmt.locale);
    if (item.observedKind === 'month') return fmt.formatUserDate(`${item.observed}-01`, { month: 'long', year: 'numeric' }, item.observed);
    return fmt.formatUserDate(item.observed, undefined, item.observed);
}

export function OfficialMacroPanel({ sources, t, fmt }: { sources: OfficialMacroSource[]; t: TranslateFn; fmt: Formatters }) {
    const totalIndicators = sources.reduce((sum, source) => sum + source.items.length, 0);
    return (
        <section aria-label={t('markets.horizon.officialMacroTitle')} className="mb-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
            <h2 className="text-sm font-semibold text-gray-200">{t('markets.horizon.officialMacroTitle')}</h2>
            {/* Conteo y fuentes antes de las cifras: cuántos indicadores
                y de cuántas fuentes oficiales, sin aviso amarillo. */}
            <p className="mt-1 text-sm text-gray-400">
                {t('markets.horizon.officialMacroCounts', { indicators: totalIndicators, sources: sources.length })}
            </p>
            {sources.map(({ provider, attribution, url, items }) => {
                // As-of único por fuente: actualización del conjunto y
                // consulta se declaran una vez tras la (i) del grupo, no
                // como dos fechas más mezcladas en cada fila. La fila
                // conserva solo la fecha del dato (la que decide).
                const datasetUpdated = [...new Set(items.map((item) => item.datasetUpdated).filter((date): date is string => Boolean(date)))];
                const fetchedAt = [...new Set(items.map((item) => item.fetchedAt).filter((date): date is string => Boolean(date)))];
                return (
                <div key={provider} className="mt-2 text-sm text-gray-300">
                    <span className="inline-flex items-center gap-1">
                        <a href={url} className="inline-flex min-h-11 items-center text-teal-300 underline">{t(SOURCE_NAME_KEYS[provider])}</a>
                        <InfoTip label={t(SOURCE_NAME_KEYS[provider])}>
                            <p>{attribution}</p>
                            {datasetUpdated.map((date) => (
                                <p key={date}>{t('markets.horizon.officialMacroDatasetUpdate')} <time dateTime={date}>{fmt.formatUserDate(date, undefined, date)}</time></p>
                            ))}
                            {fetchedAt.map((date) => (
                                <p key={date}>{t('markets.horizon.officialMacroFetched')} <time dateTime={date}>{fmt.formatUserDateTime(date)}</time></p>
                            ))}
                        </InfoTip>
                    </span>
                    <span className="ml-2 text-gray-400">{t('markets.horizon.officialMacroSourceCounts', { count: items.length })}</span>
                    <ul className="space-y-1">
                        {items.map((item) => (
                            <li key={item.id} className="flex flex-wrap justify-between gap-x-3 gap-y-1">
                                <span>{t(item.labelKey)}</span>
                                <div className="min-w-0 max-w-full tabular-nums">
                                    <p>{item.value === null ? t(item.status === 'stale' ? 'markets.horizon.officialMacroStale' : 'markets.horizon.officialMacroUnavailable') : fmt.formatMacroRate(item.value, { minDigits: provider === 'ecb' ? 2 : 1 })}</p>
                                    {item.observed ? (
                                        <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-gray-400">
                                            <span className="min-w-0">{t(OBSERVED_LABEL[item.observedKind])} <time dateTime={item.observed} className="whitespace-nowrap">{observedLabel(item, fmt)}</time></span>
                                        </div>
                                    ) : null}
                                </div>
                            </li>
                        ))}
                    </ul>
                </div>
                );
            })}
        </section>
    );
}
