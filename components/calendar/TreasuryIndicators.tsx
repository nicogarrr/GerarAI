import type { TreasuryIndicator, TreasuryIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<TreasuryIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    treasury_3m: { name: 'calendar.macro.treasury3m', unit: 'calendar.macro.treasuryUnit' },
    treasury_2y: { name: 'calendar.macro.treasury2y', unit: 'calendar.macro.treasuryUnit' },
    treasury_10y: { name: 'calendar.macro.treasury10y', unit: 'calendar.macro.treasuryUnit' },
    treasury_30y: { name: 'calendar.macro.treasury30y', unit: 'calendar.macro.treasuryUnit' },
};

export function TreasuryIndicatorRow({ item, ti = esT, valueLabel, updatedLabel }: {
    item: TreasuryIndicator; ti?: TiFn; valueLabel: string | null; updatedLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const names = NAME[item.id];
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.treasuryNoValue') : ti('calendar.macro.treasuryUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.treasuryPeriod', { period: item.periodo })}</p>
            ) : null}
            {item.estado === 'desfasado' && item.periodo ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.treasuryStale', { period: item.periodo })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.treasurySource')}</a>
                {updatedLabel ? <span> · {ti('calendar.macro.treasuryUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function TreasurySection({ data, ti = esT, formatValue, formatDate }: {
    data: TreasuryIndicatorsResult | null; ti?: TiFn;
    formatValue: (value: number) => string; formatDate: (iso: string) => string;
}) {
    return (
        <section aria-labelledby="treasury-title">
            <h2 id="treasury-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.treasuryTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.treasuryNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.treasuryUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <TreasuryIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null ? null : `${formatValue(item.valor)} %`}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
        </section>
    );
}
