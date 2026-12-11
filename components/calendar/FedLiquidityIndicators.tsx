import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import { macroIndicatorNumber } from '@/lib/macro-indicator-value';
import type { FedLiquidityIndicator, FedLiquidityResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<FedLiquidityIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    fed_activos_totales: { name: 'calendar.macro.fedAssets', unit: 'calendar.macro.fedUnit' },
    fed_tga: { name: 'calendar.macro.fedTga', unit: 'calendar.macro.fedUnit' },
    fed_reverse_repo: { name: 'calendar.macro.fedRrp', unit: 'calendar.macro.fedUnit' },
    fed_liquidez_neta: { name: 'calendar.macro.fedNetLiquidity', unit: 'calendar.macro.fedUnit' },
};

export function FedLiquidityIndicatorRow({ item, ti = esT, valueLabel, updatedLabel, observedLabel }: {
    item: FedLiquidityIndicator; ti?: TiFn; valueLabel: string | null; updatedLabel: string | null; observedLabel: string | null;
}) {
    const href = safeHttpsUrl(item.fuente_url);
    const hasValue = valueLabel !== null && observedLabel !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const names = NAME[item.id];
    if (!Object.hasOwn(NAME, item.id)) return null;
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === ['sin', 'datos'].join('_') ? ti('calendar.macro.fedNoValue') : ti('calendar.macro.fedUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && observedLabel ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.fedPeriod', { period: observedLabel })}</p>
            ) : null}
            {item.estado === 'desfasado' && hasValue ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.fedStale')}</p>
            ) : null}
            {hasValue && item.id === 'fed_liquidez_neta' ? (
                <p className="text-xs text-gray-400">{ti('calendar.macro.fedCalculation')}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                {href ? <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.fedSource')}</a> : null}
                {updatedLabel ? <span className="block">{ti('calendar.macro.fedUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function FedLiquiditySection({ data, ti = esT, formatValue, formatDate }: {
    data: FedLiquidityResult | null; ti?: TiFn;
    /** Millones de USD, sin decimales: asi los publica el H.4.1. */
    formatValue: (value: number) => string; formatDate: (iso: string) => string;
}) {
    return (
        <section aria-labelledby="fed-liquidity-title">
            <h2 id="fed-liquidity-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.fedTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.fedNote')}</p>
            {data === null || data.status === 'unavailable' || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.fedUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => {
                        const value = macroIndicatorNumber(item.valor);
                        return (
                            <FedLiquidityIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={value === null ? null : formatValue(value)}
                            observedLabel={item.periodo ? formatDate(item.periodo) : null}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                            />
                        );
                    })}
                </ul>
            )}
            {data !== null && data.atribucion ? (
                <p lang="es" className="mt-2 text-xs text-gray-400">{data.atribucion}</p>
            ) : null}
        </section>
    );
}
