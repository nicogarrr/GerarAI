import type { EurostatIndicator, EurostatIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';
import type { Locale } from '@/lib/i18n/locale';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<EurostatIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    paro_area_euro: { name: 'calendar.macro.eurostatParo', unit: 'calendar.macro.eurostatParoUnit' },
    paro_espana: { name: 'calendar.macro.eurostatParoEs', unit: 'calendar.macro.eurostatParoUnit' },
    pib_area_euro: { name: 'calendar.macro.eurostatPib', unit: 'calendar.macro.eurostatPibUnit' },
    pib_espana: { name: 'calendar.macro.eurostatPibEs', unit: 'calendar.macro.eurostatPibUnit' },
};

/** "2026-10" -> "octubre de 2026"; "2026-Q3" -> "3.º trimestre de 2026". Otro formato: el texto tal cual. */
export function eurostatPeriodLabel(period: string, ti: TiFn, locale: Locale): string {
    const q = /^(\d{4})-Q([1-4])$/.exec(period);
    if (q) return ti('calendar.macro.eurostatQuarter', { quarter: q[2], year: q[1] });
    const m = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(period);
    if (m) {
        return new Intl.DateTimeFormat(locale, { month: 'long', year: 'numeric', timeZone: 'UTC' })
            .format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, 1)));
    }
    return period;
}

export function EurostatIndicatorRow({ item, ti = esT, locale = 'es', valueLabel, updatedLabel }: {
    item: EurostatIndicator; ti?: TiFn; locale?: Locale; valueLabel: string | null; updatedLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const period = item.periodo ? eurostatPeriodLabel(item.periodo, ti, locale) : null;
    const names = NAME[item.id];
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.eurostatNoValue') : ti('calendar.macro.eurostatUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && period ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.eurostatPeriod', { period })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.eurostatSource')}</a>
                {updatedLabel ? <span> · {ti('calendar.macro.eurostatUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function EurostatSection({ data, ti = esT, locale = 'es', formatValue, formatDate }: {
    data: EurostatIndicatorsResult | null; ti?: TiFn; locale?: Locale;
    formatValue: (value: number) => string; formatDate: (iso: string) => string;
}) {
    const indicators = data?.indicators ?? [];
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    return (
        <section aria-labelledby="eurostat-title">
            <CalendarSectionHeading
                id="eurostat-title"
                title={ti('calendar.macro.eurostatTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.eurostatNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.eurostatNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.eurostatUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{missing.length > 0 && missing.every((item) => item.estado === 'sin_datos') ? ti('calendar.macro.eurostatNoValue') : ti('calendar.macro.eurostatUnavailable')}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {visible.map((item) => (
                        <EurostatIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            locale={locale}
                            valueLabel={item.valor === null ? null : `${formatValue(item.valor)} %`}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
        </section>
    );
}
