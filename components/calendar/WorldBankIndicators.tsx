import type { WorldBankIndicator, WorldBankIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

// El id del backend es "<indicador>_<iso3>"; el grupo decide nombre y unidad.
type Group = 'wb_pib' | 'wb_comercio' | 'wb_precios' | 'wb_poblacion';
const GROUPS: Group[] = ['wb_pib', 'wb_comercio', 'wb_precios', 'wb_poblacion'];
const NAME: Record<Group, TranslationKey> = {
    wb_pib: 'calendar.macro.wbPib',
    wb_comercio: 'calendar.macro.wbComercio',
    wb_precios: 'calendar.macro.wbPrecios',
    wb_poblacion: 'calendar.macro.wbPoblacion',
};
const UNIT: Record<Group, TranslationKey> = {
    wb_pib: 'calendar.macro.wbUnitUsd',
    wb_comercio: 'calendar.macro.wbUnitPctPib',
    wb_precios: 'calendar.macro.wbUnitPct',
    wb_poblacion: 'calendar.macro.wbUnitHab',
};

export function groupOf(id: string): Group {
    const g = GROUPS.find((x) => id.startsWith(`${x}_`));
    return g ?? 'wb_pib';
}

export function WorldBankIndicatorRow({ item, ti = esT, valueLabel }: {
    item: WorldBankIndicator; ti?: TiFn; valueLabel: string | null;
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
                        {item.estado === 'sin_datos' ? ti('calendar.macro.wbNoValue') : ti('calendar.macro.wbUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti('calendar.macro.wbPeriod', { period: item.periodo })}</p>
            ) : null}
            {item.estado === 'desfasado' && item.periodo ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.wbStale', { period: item.periodo })}</p>
            ) : null}
        </li>
    );
}

export function WorldBankSection({ data, ti = esT, formatValue }: {
    data: WorldBankIndicatorsResult | null; ti?: TiFn;
    /** Formatea segun el grupo del indicador (USD, % o habitantes). */
    formatValue: (group: Group, value: number) => string;
}) {
    return (
        <section aria-labelledby="worldbank-title">
            <h2 id="worldbank-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.wbTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.wbNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.wbUnavailable')}</p>
            ) : (
                GROUPS.map((group) => {
                    const items = data.indicators.filter((i) => groupOf(i.id) === group);
                    if (items.length === 0) return null;
                    return (
                        <div key={group} className="mt-4">
                            <h3 className="text-sm font-semibold text-gray-200">
                                {ti(NAME[group])} <span className="font-normal text-gray-400">· {ti(UNIT[group])}</span>
                            </h3>
                            <ul className="mt-2 divide-y divide-gray-800 rounded-xl border border-gray-800">
                                {items.map((item) => (
                                    <WorldBankIndicatorRow
                                        key={item.id}
                                        item={item}
                                        ti={ti}
                                        valueLabel={item.valor === null ? null : formatValue(group, item.valor)}
                                    />
                                ))}
                            </ul>
                        </div>
                    );
                })
            )}
            {data !== null && data.indicators.length > 0 && data.indicators[0] ? (
                <p className="mt-2 text-xs text-gray-400">
                    <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={data.indicators[0].fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.wbSource')}</a>
                </p>
            ) : null}
            {data !== null && data.atribucion ? (
                <p className="mt-1 text-xs text-gray-500">{data.atribucion}</p>
            ) : null}
        </section>
    );
}
