import type { WorldBankIndicator, WorldBankIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarEmptyState, CalendarSectionHeading, dedupeSeriesByLabel, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

// El id del backend es "<indicador>_<iso3>"; el grupo decide nombre y unidad.
// Debe cubrir TODAS las series de worldbank_macro_service.SPECS: si el
// backend añade una (wb_crecimiento, 2026-12-14) y aquí no está, la serie
// NO se disfraza de otro grupo (antes caía en wb_pib y el crecimiento en %
// se pintaba como «PIB · España» en USD junto al PIB de verdad): se
// etiqueta con el nombre y la unidad que manda el backend.
export type Group = 'wb_pib' | 'wb_crecimiento' | 'wb_comercio' | 'wb_precios' | 'wb_poblacion';
const GROUPS: Group[] = ['wb_pib', 'wb_crecimiento', 'wb_comercio', 'wb_precios', 'wb_poblacion'];
const NAME: Record<Group, TranslationKey> = {
    wb_pib: 'calendar.macro.wbPib',
    wb_crecimiento: 'calendar.macro.wbCrecimiento',
    wb_comercio: 'calendar.macro.wbComercio',
    wb_precios: 'calendar.macro.wbPrecios',
    wb_poblacion: 'calendar.macro.wbPoblacion',
};
const UNIT: Record<Group, TranslationKey> = {
    wb_pib: 'calendar.macro.wbUnitUsd',
    wb_crecimiento: 'calendar.macro.wbUnitPct',
    wb_comercio: 'calendar.macro.wbUnitPctPib',
    wb_precios: 'calendar.macro.wbUnitPct',
    wb_poblacion: 'calendar.macro.wbUnitHab',
};

export function groupOf(id: string): Group | null {
    return GROUPS.find((x) => id.startsWith(`${x}_`)) ?? null;
}

/** Nombre visible de la serie: grupo conocido traducido; si no, el del backend. */
function seriesName(item: WorldBankIndicator, ti: TiFn): string {
    const group = groupOf(item.id);
    return group ? `${ti(NAME[group])} · ${item.territorio ?? item.nombre}` : item.nombre;
}

function seriesUnit(item: WorldBankIndicator, ti: TiFn): string {
    const group = groupOf(item.id);
    return group ? ti(UNIT[group]) : item.unidad;
}

export function WorldBankIndicatorRow({ item, ti = esT, valueLabel }: {
    item: WorldBankIndicator; ti?: TiFn; valueLabel: string | null;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    return (
        <li className="flex flex-col gap-1 px-3 py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{seriesName(item, ti)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.wbNoValue') : ti('calendar.macro.wbUnavailable')}
                    </span>
                )}
            </div>
            <p className="text-xs text-gray-400">
                {seriesUnit(item, ti)}
                {hasValue && item.periodo ? <> · {ti('calendar.macro.wbPeriod', { period: item.periodo })}</> : null}
                {' · '}{ti('calendar.macro.wbSource')}
            </p>
        </li>
    );
}

export function WorldBankSection({ data, ti = esT, formatValue }: {
    data: WorldBankIndicatorsResult | null; ti?: TiFn;
    /** Formatea según el grupo del indicador (USD, % o habitantes); null = serie aún sin grupo. */
    formatValue: (group: Group | null, value: number) => string;
}) {
    // Una fila por etiqueta visible: duplicadas/incompatibles se deduplican.
    const indicators = dedupeSeriesByLabel(data?.indicators ?? [], (item) => seriesName(item, ti));
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    const ungrouped = visible.filter((item) => groupOf(item.id) === null);
    return (
        <section aria-labelledby="worldbank-title">
            <CalendarSectionHeading
                id="worldbank-title"
                title={ti('calendar.macro.wbTitle')}
                alert={missing.length > 0 || stale.length > 0 || visible.length === 0}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.wbNote')}</p>
                {missing.length > 0 ? (
                    <>
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => seriesName(item, ti)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.wbNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.wbUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => seriesName(item, ti)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <CalendarEmptyState
                    message={missing.length > 0 && missing.every((item) => item.estado === 'sin_datos')
                        ? ti('calendar.macro.wbNoValue')
                        : ti('calendar.macro.wbUnavailable')}
                    retryLabel={ti('common.actions.retry')}
                />
            ) : null}
            {GROUPS.map((group) => {
                const items = visible.filter((i) => groupOf(i.id) === group);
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
            })}
            {ungrouped.length > 0 ? (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {ungrouped.map((item) => (
                        <WorldBankIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null ? null : formatValue(null, item.valor)}
                        />
                    ))}
                </ul>
            ) : null}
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
