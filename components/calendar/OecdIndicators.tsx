import type { OecdIndicator, OecdIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

export function OecdIndicatorRow({ item, ti = esT, valueLabel }: {
    item: OecdIndicator; ti?: TiFn; valueLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti('calendar.macro.oecdTitle')} · {item.territorio ?? item.nombre}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.oecdNoValue') : ti('calendar.macro.oecdUnavailable')}
                    </span>
                )}
            </div>
            <p className="text-xs text-gray-400">
                {ti('calendar.macro.oecdTitle')} · {ti('calendar.macro.oecdUnit')}
                {hasValue && item.periodo ? <> · {ti('calendar.macro.oecdPeriod', { period: item.periodo })}</> : null}
                {' · '}{ti('calendar.macro.oecdSource')}
            </p>
        </li>
    );
}

export function OecdSection({ data, ti = esT, formatValue }: {
    data: OecdIndicatorsResult | null; ti?: TiFn;
    formatValue: (value: number) => string;
}) {
    const indicators = data?.indicators ?? [];
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    if (visible.length === 0) return null;
    return (
        <section aria-labelledby="oecd-title">
            <CalendarSectionHeading
                id="oecd-title"
                title={ti('calendar.macro.oecdTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.oecdNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => (item.territorio ?? item.nombre)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.oecdNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.oecdUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => (item.territorio ?? item.nombre)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <p role="status" className="mt-1 text-sm text-gray-400">{ti('calendar.macro.oecdSource')} · {missing.length > 0 && missing.every((item) => item.estado === 'sin_datos') ? ti('calendar.macro.oecdNoValue') : ti('calendar.macro.oecdUnavailable')}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {visible.map((item) => (
                        <OecdIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null ? null : `${formatValue(item.valor)} %`}
                        />
                    ))}
                </ul>
            )}
            {data !== null && data.indicators.length > 0 && data.indicators[0] ? (
                <p className="mt-2 text-xs text-gray-400">
                    <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={data.indicators[0].fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.oecdSource')}</a>
                </p>
            ) : null}
            {data !== null && data.atribucion ? (
                <p className="mt-1 text-xs text-gray-500" lang="en">{data.atribucion}</p>
            ) : null}
        </section>
    );
}
