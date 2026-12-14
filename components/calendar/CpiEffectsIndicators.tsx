import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import { macroIndicatorNumber } from '@/lib/macro-indicator-value';
import type { CpiEffectsResult, CpiEffectsTable } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

/** Categorias de las tablas 6 y 7 del BLS, en el orden en que las publica. */
const CATEGORIES: Array<{ key: string; label: TranslationKey }> = [
    { key: 'food', label: 'calendar.macro.cpiEffectsFood' },
    { key: 'energy', label: 'calendar.macro.cpiEffectsEnergy' },
    { key: 'core', label: 'calendar.macro.cpiEffectsCore' },
    { key: 'shelter', label: 'calendar.macro.cpiEffectsShelter' },
];


function CpiEffectsTableBlock({ table, ti = esT, formatValue }: {
    table: CpiEffectsTable; ti?: TiFn; formatValue: (value: number) => string;
}) {
    const href = safeHttpsUrl(table.fuente_url);
    const titleKey: TranslationKey = table.tabla === 6 ? 'calendar.macro.cpiEffectsTable6' : 'calendar.macro.cpiEffectsTable7';
    return (
        <div className="mt-4">
            <h3 className="text-base font-semibold text-gray-100">{ti(titleKey)}</h3>
            {table.status === 'unavailable' ? (
                <p className="mt-1 text-xs text-amber-300">{ti('calendar.macro.cpiEffectsTableUnavailable')}</p>
            ) : (
            <ul className="mt-2 divide-y divide-gray-800 rounded-xl border border-gray-800">
                {CATEGORIES.map((category) => {
                    const value = macroIndicatorNumber(table.efectos_pp[category.key]);
                    return (
                        <li key={category.key} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-3 py-2.5">
                            <span className="flex-1 text-sm font-medium text-gray-100">{ti(category.label)}</span>
                            {value === null ? (
                                <span className="text-sm text-gray-400">{ti('calendar.macro.cpiEffectsNoValue')}</span>
                            ) : (
                                <span className="text-lg font-semibold text-gray-100">{formatValue(value)} pp</span>
                            )}
                        </li>
                    );
                })}
            </ul>)}
            {href ? <p className="mt-2 text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={href} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.cpiEffectsSource')}</a>
            </p> : null}
        </div>
    );
}

export function CpiEffectsSection({ data, ti = esT, formatValue, formatMonth }: {
    data: CpiEffectsResult | null; ti?: TiFn;
    /** Efectos en puntos porcentuales, con los decimales que publica el BLS. */
    formatValue: (value: number) => string;
    formatMonth: (period: string) => string;
}) {
    const period = data?.periodo && /^\d{4}-(0[1-9]|1[0-2])$/.test(data.periodo) ? formatMonth(data.periodo) : null;
    const empty = data === null || data.status === 'unavailable' || !period || data.tables.length === 0;
    return (
        <section aria-labelledby="cpi-effects-title">
            <CalendarSectionHeading
                id="cpi-effects-title"
                title={ti('calendar.macro.cpiEffectsTitle')}
                alert={empty || data?.status === 'partial' || data?.stale === true || data?.status === 'desfasado' || Boolean(data?.tables.some((table) => table.status === 'unavailable'))}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.cpiEffectsNote')}</p>
                {data?.tables.some((table) => table.status === 'unavailable') ? (
                    <p role="status">{ti('calendar.macro.cpiEffectsTableUnavailable')}</p>
                ) : null}
                {data?.status === 'partial' ? <p role="status">{ti('calendar.macro.cpiEffectsPartial')}</p> : null}
                {period && (data?.stale === true || data?.status === 'desfasado') ? <p role="status">{ti('calendar.macro.cpiEffectsStale')}</p> : null}
            </CalendarSectionHeading>
            {empty ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{ti('calendar.macro.cpiEffectsUnavailable')}</p>
            ) : (
                <>
                    {period ? (
                        <p className="mt-2 text-xs text-gray-400">{ti('calendar.macro.cpiEffectsPeriod', { period })}</p>
                    ) : null}
                    {data.tables.filter((table) => table.status !== 'unavailable').map((table) => (
                        <CpiEffectsTableBlock key={table.tabla} table={table} ti={ti} formatValue={formatValue} />
                    ))}
                </>
            )}
            {data !== null && data.atribucion ? (
                <p lang="es" className="mt-2 text-xs text-gray-400">{data.atribucion}</p>
            ) : null}
        </section>
    );
}
