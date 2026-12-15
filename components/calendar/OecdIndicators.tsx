import type { OecdIndicator, OecdIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarEmptyState, CalendarSectionHeading, dedupeSeriesByLabel, indicatorHasValue } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

// El backend manda DOS datasets (oecd_macro_service.DATASETS): paro e IPC,
// con id "oecd_<dataset>_<iso3>". Cada fila se etiqueta con SU dataset:
// antes todas salían como «OCDE: tasa de paro armonizada · España», así que
// el paro (10,3 %) y la inflación (2,9 %) del mismo país aparecían como dos
// cifras incompatibles bajo la misma etiqueta. Un dataset nuevo sin grupo
// aquí se etiqueta con el nombre y la unidad del backend, nunca como paro.
export type Dataset = 'paro' | 'ipc';
const DATASETS: Dataset[] = ['paro', 'ipc'];
const NAME: Record<Dataset, TranslationKey> = {
    paro: 'calendar.macro.oecdParo',
    ipc: 'calendar.macro.oecdIpc',
};
const UNIT: Record<Dataset, TranslationKey> = {
    paro: 'calendar.macro.oecdUnit',
    ipc: 'calendar.macro.oecdUnitIpc',
};

export function datasetOf(id: string): Dataset | null {
    return DATASETS.find((x) => id.startsWith(`oecd_${x}_`)) ?? null;
}

function seriesName(item: OecdIndicator, ti: TiFn): string {
    const dataset = datasetOf(item.id);
    return dataset ? `${ti(NAME[dataset])} · ${item.territorio ?? item.nombre}` : item.nombre;
}

function seriesUnit(item: OecdIndicator, ti: TiFn): string {
    const dataset = datasetOf(item.id);
    return dataset ? ti(UNIT[dataset]) : item.unidad;
}

export function OecdIndicatorRow({ item, ti = esT, valueLabel }: {
    item: OecdIndicator; ti?: TiFn; valueLabel: string | null;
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
                        {item.estado === 'sin_datos' ? ti('calendar.macro.oecdNoValue') : ti('calendar.macro.oecdUnavailable')}
                    </span>
                )}
            </div>
            <p className="text-xs text-gray-400">
                {seriesUnit(item, ti)}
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
    // Una fila por etiqueta visible: duplicadas/incompatibles se deduplican.
    const indicators = dedupeSeriesByLabel(data?.indicators ?? [], (item) => seriesName(item, ti));
    const visible = indicators.filter(indicatorHasValue);
    const missing = indicators.filter((item) => !indicatorHasValue(item));
    const stale = visible.filter((item) => item.estado === 'desfasado');
    const ungrouped = visible.filter((item) => datasetOf(item.id) === null);
    const row = (item: OecdIndicator) => (
        <OecdIndicatorRow
            key={item.id}
            item={item}
            ti={ti}
            valueLabel={item.valor === null ? null : `${formatValue(item.valor)} %`}
        />
    );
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
                        <p role="status">{ti('calendar.notices.missingSeries', { names: missing.map((item) => seriesName(item, ti)).join(', ') })}</p>
                        {missing.some((item) => item.estado === 'sin_datos') ? <p>{ti('calendar.macro.oecdNoValue')}</p> : null}
                        {missing.some((item) => item.estado !== 'sin_datos') ? <p>{ti('calendar.macro.oecdUnavailable')}</p> : null}
                    </>
                ) : null}
                {stale.length > 0 ? (
                    <p role="status">{ti('calendar.notices.staleSeries', { names: stale.map((item) => seriesName(item, ti)).join(', ') })}</p>
                ) : null}
            </CalendarSectionHeading>
            {visible.length === 0 ? (
                <CalendarEmptyState
                    message={missing.length > 0 && missing.every((item) => item.estado === 'sin_datos')
                        ? ti('calendar.macro.oecdNoValue')
                        : ti('calendar.macro.oecdUnavailable')}
                    retryLabel={ti('common.actions.retry')}
                />
            ) : null}
            {DATASETS.map((dataset) => {
                const items = visible.filter((i) => datasetOf(i.id) === dataset);
                if (items.length === 0) return null;
                return (
                    <div key={dataset} className="mt-4">
                        <h3 className="text-sm font-semibold text-gray-200">
                            {ti(NAME[dataset])} <span className="font-normal text-gray-400">· {ti(UNIT[dataset])}</span>
                        </h3>
                        <ul className="mt-2 divide-y divide-gray-800 rounded-xl border border-gray-800">
                            {items.map(row)}
                        </ul>
                    </div>
                );
            })}
            {ungrouped.length > 0 ? (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {ungrouped.map(row)}
                </ul>
            ) : null}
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
