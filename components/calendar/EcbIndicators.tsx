import type { EcbIndicator, EcbIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import type { Locale } from '@/lib/i18n/locale';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<EcbIndicator['id'], TranslationKey> = {
    tipo_bce_mro: 'calendar.macro.ecbMro',
    euribor_3m: 'calendar.macro.ecbEuribor',
    bono_aaa_10a: 'calendar.macro.ecbYield',
};

/** "2026-11" -> "noviembre de 2026"; otro formato, tal cual. */
export function ecbMonthLabel(period: string, locale: Locale): string {
    const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(period);
    if (!m) return period;
    return new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric', timeZone: 'UTC' })
        .format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, 1)));
}

function periodLine(item: EcbIndicator, ti: TiFn, locale: Locale, formatDate: (iso: string) => string): string | null {
    if (item.periodo === null) return null;
    const isDay = /^\d{4}-\d{2}-\d{2}$/.test(item.periodo);
    if (item.tipo === 'cambio') return isDay ? ti('calendar.macro.ecbSince', { date: formatDate(item.periodo) }) : item.periodo;
    if (item.tipo === 'mensual') return ti('calendar.macro.ecbPeriodMonth', { period: ecbMonthLabel(item.periodo, locale) });
    return isDay ? ti('calendar.macro.ecbPeriodDay', { date: formatDate(item.periodo) }) : item.periodo;
}

export function EcbIndicatorRow({ item, ti = esT, locale = 'es', valueLabel, formatDate }: {
    item: EcbIndicator; ti?: TiFn; locale?: Locale; valueLabel: string | null; formatDate: (iso: string) => string;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const line = hasValue ? periodLine(item, ti, locale, formatDate) : null;
    const stalePeriod = item.periodo === null ? '' : item.tipo === 'mensual' ? ecbMonthLabel(item.periodo, locale) : /^\d{4}-\d{2}-\d{2}$/.test(item.periodo) ? formatDate(item.periodo) : item.periodo;
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(NAME[item.id])}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.ecbNoValue') : ti('calendar.macro.ecbUnavailable')}
                    </span>
                )}
            </div>
            {line ? <p className="text-xs text-gray-400">{line}</p> : null}
            {item.estado === 'desfasado' && item.periodo !== null ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.ecbStale', { period: stalePeriod })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.ecbSource')}</a>
            </p>
        </li>
    );
}

export function EcbSection({ data, ti = esT, locale = 'es', formatValue, formatDate }: {
    data: EcbIndicatorsResult | null; ti?: TiFn; locale?: Locale;
    formatValue: (value: number) => string; formatDate: (iso: string) => string;
}) {
    return (
        <section aria-labelledby="ecb-title">
            <h2 id="ecb-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.ecbTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.ecbNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.ecbUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <EcbIndicatorRow key={item.id} item={item} ti={ti} locale={locale} formatDate={formatDate}
                            valueLabel={item.valor === null ? null : `${formatValue(item.valor)} %`} />
                    ))}
                </ul>
            )}
        </section>
    );
}
