import type { BlsIndicator, BlsIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

export function BlsRow({ item, ti = esT, valueLabel }: { item: BlsIndicator; ti?: TiFn; valueLabel: string | null }) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const period = item.periodo_texto ?? item.periodo;
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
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
            {hasValue && item.aviso ? (
                <p role="status" className="text-xs text-amber-300">{item.aviso}</p>
            ) : null}
        </li>
    );
}

export function BlsSection({ data, ti = esT, formatValue }: {
    data: BlsIndicatorsResult | null; ti?: TiFn;
    /** Cada serie con los decimales que publica el BLS (paro 1, empleo 0, CPI 3). */
    formatValue: (id: string, value: number) => string;
}) {
    const empty = data === null || data.indicators.length === 0;
    return (
        <section aria-labelledby="bls-title">
            <h2 id="bls-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.blsTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.blsNote')}</p>
            {empty ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.blsUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <BlsRow key={item.id} item={item} ti={ti} valueLabel={item.valor === null ? null : formatValue(item.id, item.valor)} />
                    ))}
                </ul>
            )}
            {!empty && data.indicators[0] ? (
                <p className="mt-2 text-xs text-gray-400">
                    <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={data.indicators[0].fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.blsSource')}</a>
                </p>
            ) : null}
            {!empty && data.atribucion ? <p className="mt-1 text-xs text-gray-500">{data.atribucion}</p> : null}
        </section>
    );
}
