import type { FngIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

export function FngSection({ data, ti = esT, formatValue }: {
    data: FngIndicatorsResult | null; ti?: TiFn; formatValue: (value: number) => string;
}) {
    const item = data?.indicators[0] ?? null;
    const hasValue = item !== null && item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    return (
        <section aria-labelledby="fng-title">
            <h2 id="fng-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.fngTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.fngNote')}</p>
            {item === null ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.fngUnavailable')}</p>
            ) : (
                <div className="mt-4 flex flex-col gap-1 rounded-xl border border-gray-800 px-4 py-3">
                    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                        <span className="flex-1 text-sm font-medium text-gray-100">
                            {item.nombre} <span className="font-normal text-gray-400">· {item.unidad}</span>
                        </span>
                        {hasValue && item.valor !== null ? (
                            <span className="text-lg font-semibold text-gray-100">
                                {formatValue(item.valor)}
                                {item.clasificacion ? <span className="ml-2 text-sm font-normal text-gray-300">{item.clasificacion}</span> : null}
                            </span>
                        ) : (
                            <span className="text-sm text-gray-400">
                                {item.estado === 'sin_datos' ? ti('calendar.macro.fngNoValue') : ti('calendar.macro.fngUnavailable')}
                            </span>
                        )}
                    </div>
                    {hasValue && (item.periodo_texto ?? item.periodo) ? (
                        <p className="text-xs text-gray-400">{ti('calendar.macro.fngPeriod', { period: (item.periodo_texto ?? item.periodo) as string })}</p>
                    ) : null}
                    {hasValue && item.estado === 'desfasado' && item.aviso ? (
                        <p role="status" className="text-xs text-amber-300">{item.aviso}</p>
                    ) : null}
                    {/* Atribucion pegada al dato, como exige la licencia de Alternative.me. */}
                    {data?.atribucion ? (
                        <p className="text-xs text-gray-500">
                            <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.fngSource')}</a>
                            {' · '}{data.atribucion}
                        </p>
                    ) : null}
                </div>
            )}
        </section>
    );
}
