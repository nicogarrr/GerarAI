import type { BeaIndicator, BeaIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<BeaIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    pib_usa_var: { name: 'calendar.macro.beaPibVar', unit: 'calendar.macro.beaPibVarUnit' },
    pib_usa_nivel: { name: 'calendar.macro.beaPibNivel', unit: 'calendar.macro.beaPibNivelUnit' },
};

/** "2026-Q3" -> "3.º trimestre de 2026"; "2024" -> "2024". Otro formato: el texto tal cual. */
export function beaPeriodLabel(period: string, ti: TiFn): string {
    const q = /^(\d{4})-Q([1-4])$/.exec(period);
    if (q) return ti('calendar.macro.beaQuarter', { quarter: q[2], year: q[1] });
    return period;
}

export function BeaIndicatorRow({ item, ti = esT, valueLabel, revisedLabel }: {
    item: BeaIndicator; ti?: TiFn; valueLabel: string | null; revisedLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const period = item.periodo ? beaPeriodLabel(item.periodo, ti) : null;
    const names = NAME[item.id];
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.beaNoValue') : ti('calendar.macro.beaUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && period ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.beaPeriod', { period })}</p>
            ) : null}
            {item.estado === 'desfasado' && period ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.beaStale', { period })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.beaSource')}</a>
                {revisedLabel ? <span> · {ti('calendar.macro.beaRevised', { date: revisedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function BeaSection({ data, ti = esT, formatValue, formatLevel, formatDate }: {
    data: BeaIndicatorsResult | null; ti?: TiFn;
    formatValue: (value: number) => string; formatLevel: (value: number) => string; formatDate: (iso: string) => string;
}) {
    return (
        <section aria-labelledby="bea-title">
            <h2 id="bea-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.beaTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.beaNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.beaUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <BeaIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null ? null
                                : item.id === 'pib_usa_var' ? `${formatValue(item.valor)} %` : formatLevel(item.valor)}
                            revisedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
        </section>
    );
}
