import type { BlsIndicator, BlsIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

export function BlsRow({ item, ti = esT, valueLabel }: { item: BlsIndicator; ti?: TiFn; valueLabel: string | null }) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const period = item.periodo_texto ?? item.periodo;
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">
                    {item.nombre} <span className="font-normal text-gray-400">· {item.unidad}</span>
                </span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.blsNoValue') : ti('calendar.macro.blsUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && period ? <p className="text-xs text-gray-400">{ti('calendar.macro.blsPeriod', { period })}</p> : null}
        </li>
    );
}

export function BlsSection({ data, ti = esT, formatValue }: {
    data: BlsIndicatorsResult | null; ti?: TiFn;
    /** Precisión de pantalla: paro 1, empleo 0, CPI 2. El dato de origen no cambia. */
    formatValue: (id: string, value: number) => string;
}) {
    const indicators = data?.indicators ?? [];
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    const empty = visible.length === 0;
    return (
        <section aria-labelledby="bls-title">
            <CalendarSectionHeading
                id="bls-title"
                title={ti('calendar.macro.blsTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0 || visible.some((item) => item.aviso)}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.blsNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => item.nombre).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.blsNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.blsUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => item.nombre).join(', ') })}</p>
                ) : null}
                {[...new Set(visible.map((item) => item.aviso).filter((aviso): aviso is string => Boolean(aviso)))].map((aviso) => (
                    <p key={aviso} role="status">{aviso}</p>
                ))}
            </CalendarSectionHeading>
            {empty ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{missing.length > 0 && missing.every((item) => item.estado === 'sin_datos') ? ti('calendar.macro.blsNoValue') : ti('calendar.macro.blsUnavailable')}</p>
            ) : (
                <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {visible.map((item) => (
                        <BlsRow key={item.id} item={item} ti={ti} valueLabel={item.valor === null ? null : formatValue(item.id, item.valor)} />
                    ))}
                </ul>
            )}
            {!empty && visible[0] ? (
                <p className="mt-2 text-xs text-gray-400">
                    <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={visible[0].fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.blsSource')}</a>
                </p>
            ) : null}
            {!empty && data?.atribucion ? <p className="mt-1 text-xs text-gray-500">{data.atribucion}</p> : null}
        </section>
    );
}
