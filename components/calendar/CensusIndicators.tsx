import type { CensusIndicator, CensusIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<CensusIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    poblacion_usa: { name: 'calendar.macro.censusPoblacion', unit: 'calendar.macro.censusPoblacionUnit' },
    ingreso_mediano_hogar_usa: { name: 'calendar.macro.censusIngreso', unit: 'calendar.macro.censusIngresoUnit' },
    valor_mediano_vivienda_usa: { name: 'calendar.macro.censusVivienda', unit: 'calendar.macro.censusViviendaUnit' },
};

const MONEY: ReadonlySet<CensusIndicator['id']> = new Set(['ingreso_mediano_hogar_usa', 'valor_mediano_vivienda_usa']);

export function CensusIndicatorRow({ item, ti = esT, valueLabel, updatedLabel }: {
    item: CensusIndicator; ti?: TiFn; valueLabel: string | null; updatedLabel: string | null;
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
                        {item.estado === 'sin_datos' ? ti('calendar.macro.censusNoValue') : ti('calendar.macro.censusUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.censusPeriod', { period: item.periodo })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.censusSource')}</a>
                {updatedLabel ? <span> · {ti('calendar.macro.censusUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function CensusSection({ data, ti = esT, formatNumber, formatMoneyUsd, formatDate }: {
    data: CensusIndicatorsResult | null; ti?: TiFn;
    formatNumber: (value: number) => string;
    /** Importes en USD con formato y símbolo del locale (nunca «$» a mano). */
    formatMoneyUsd: (value: number) => string;
    formatDate: (iso: string) => string;
}) {
    const indicators = data?.indicators ?? [];
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    // Solo códigos conocidos: no mostrar avisos del conector ni deducir el motivo.
    const notConfigured = data?.status === 'unavailable' && data.reason_code === 'source_not_configured';
    const unavailableMessage = notConfigured
        ? ti('calendar.macro.sourceNotConfigured')
        : ti('calendar.macro.censusUnavailable');
    return (
        <section aria-labelledby="census-title">
            <CalendarSectionHeading
                id="census-title"
                title={ti('calendar.macro.censusTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.censusNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.censusNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{unavailableMessage}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => ti(NAME[item.id].name)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{missing.length > 0 && missing.every((item) => item.estado === 'sin_datos') ? ti('calendar.macro.censusNoValue') : unavailableMessage}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {visible.map((item) => (
                        <CensusIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null ? null
                                : MONEY.has(item.id) ? formatMoneyUsd(item.valor) : formatNumber(item.valor)}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
            {data !== null && data.disclaimer ? (
                <p className="mt-2 text-xs text-gray-500" lang="en">{data.disclaimer}</p>
            ) : null}
        </section>
    );
}
