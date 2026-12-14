import type { SofrIndicator, SofrIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<SofrIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    sofr: { name: 'calendar.macro.sofrRate', unit: 'calendar.macro.sofrUnit' },
    sofr_media_30: { name: 'calendar.macro.sofrAvg30', unit: 'calendar.macro.sofrUnit' },
    sofr_media_90: { name: 'calendar.macro.sofrAvg90', unit: 'calendar.macro.sofrUnit' },
    sofr_media_180: { name: 'calendar.macro.sofrAvg180', unit: 'calendar.macro.sofrUnit' },
};

export function SofrIndicatorRow({ item, ti = esT, valueLabel, updatedLabel }: {
    item: SofrIndicator; ti?: TiFn; valueLabel: string | null; updatedLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const names = NAME[item.id];
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.sofrNoValue') : ti('calendar.macro.sofrUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.sofrPeriod', { period: item.periodo })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.sofrSource')}</a>
                {updatedLabel ? <span> · {ti('calendar.macro.sofrUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function SofrSection({ data, ti = esT, formatValue, formatDailyValue, formatDate }: {
    data: SofrIndicatorsResult | null; ti?: TiFn;
    /** Medias SOFRAI: los 5 decimales que publica el NY Fed. */
    formatValue: (value: number) => string;
    /** SOFR diario: 2 decimales publicados; se admiten hasta 5 si la fuente los diera. */
    formatDailyValue: (value: number) => string;
    formatDate: (iso: string) => string;
}) {
    const indicators = data?.indicators ?? [];
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    return (
        <section aria-labelledby="sofr-title">
            <CalendarSectionHeading
                id="sofr-title"
                title={ti('calendar.macro.sofrTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.sofrNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.sofrNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.sofrUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{missing.length > 0 && missing.every((item) => item.estado === 'sin_datos') ? ti('calendar.macro.sofrNoValue') : ti('calendar.macro.sofrUnavailable')}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {visible.map((item) => (
                        <SofrIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null
                                ? null
                                : `${item.id === 'sofr' ? formatDailyValue(item.valor) : formatValue(item.valor)} %`}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
            {data !== null && data.atribucion ? (
                <p className="mt-2 text-xs text-gray-500" lang="en">{data.atribucion}</p>
            ) : null}
            {data !== null && data.aviso_dtcc ? (
                <p className="mt-1 text-xs text-gray-500" lang="en">{data.aviso_dtcc}</p>
            ) : null}
        </section>
    );
}
