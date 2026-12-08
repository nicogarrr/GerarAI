import type { OecdIndicator, OecdIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

export function OecdIndicatorRow({ item, ti = esT, valueLabel }: {
    item: OecdIndicator; ti?: TiFn; valueLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{item.territorio ?? item.nombre}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.oecdNoValue') : ti('calendar.macro.oecdUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti('calendar.macro.oecdUnit')} · {ti('calendar.macro.oecdPeriod', { period: item.periodo })}</p>
            ) : null}
            {item.estado === 'desfasado' && item.periodo ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.oecdStale', { period: item.periodo })}</p>
            ) : null}
        </li>
    );
}

export function OecdSection({ data, ti = esT, formatValue }: {
    data: OecdIndicatorsResult | null; ti?: TiFn;
    formatValue: (value: number) => string;
}) {
    return (
        <section aria-labelledby="oecd-title">
            <h2 id="oecd-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.oecdTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.oecdNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.oecdUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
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
