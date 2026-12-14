import { safeHttpsUrl } from '@/lib/research/thesis-arguments';
import { macroIndicatorNumber } from '@/lib/macro-indicator-value';
import type { SofrIorbResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { CalendarSectionHeading } from '@/components/calendar/CalendarSectionHeading';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;


export function SofrIorbSection({ data, ti = esT, formatPct, formatSpread, formatDate }: {
    data: SofrIorbResult | null; ti?: TiFn;
    /** Porcentajes con los decimales que publican NY Fed y Fed. */
    formatPct: (value: number) => string;
    /** Diferencial en puntos basicos. */
    formatSpread: (value: number) => string;
    formatDate: (iso: string) => string;
}) {
    const sofr = data === null ? null : macroIndicatorNumber(data.sofr_pct);
    const iorb = data === null ? null : macroIndicatorNumber(data.iorb_pct);
    const spread = data === null ? null : macroIndicatorNumber(data.diferencial_pb);
    const hasPair = data !== null && (data.status === 'ok' || data.status === 'desfasado') && Boolean(data.periodo) && sofr !== null && iorb !== null && spread !== null;
    const sofrUrl = safeHttpsUrl(data?.fuente_sofr_url);
    const iorbUrl = safeHttpsUrl(data?.fuente_iorb_url);
    const rows: Array<{ key: string; label: TranslationKey; value: string }> = hasPair ? [
        { key: 'sofr', label: 'calendar.macro.sofrIorbSofr', value: `${formatPct(sofr)} %` },
        { key: 'iorb', label: 'calendar.macro.sofrIorbIorb', value: `${formatPct(iorb)} %` },
        { key: 'spread', label: 'calendar.macro.sofrIorbSpread', value: ti('calendar.macro.sofrIorbBp', { value: formatSpread(spread) }) },
    ] : [];
    return (
        <section aria-labelledby="sofr-iorb-title">
            <CalendarSectionHeading
                id="sofr-iorb-title"
                title={ti('calendar.macro.sofrIorbTitle')}
                alert={!hasPair || data?.status === 'desfasado'}
                alertLabel={ti('calendar.notices.alertLabel')}
            >
                <p>{ti('calendar.macro.sofrIorbNote')}</p>
                {hasPair && data.status === 'desfasado' ? <p role="status">{ti('calendar.macro.sofrIorbStale')}</p> : null}
            </CalendarSectionHeading>
            {!hasPair ? (
                <p role="status" className="mt-3 text-sm text-gray-400">{ti('calendar.macro.sofrIorbUnavailable')}</p>
            ) : (
                <>
                    <ul className="mt-3 divide-y divide-gray-800 rounded-xl border border-gray-800">
                        {rows.map((row) => (
                            <li key={row.key} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-3 py-2.5">
                                <span className="flex-1 text-sm font-medium text-gray-100">{ti(row.label)}</span>
                                <span className="text-lg font-semibold text-gray-100">{row.value}</span>
                            </li>
                        ))}
                    </ul>
                    {data.periodo ? (
                        <p className="mt-2 text-xs text-gray-400">{ti('calendar.macro.sofrIorbPeriod', { period: formatDate(data.periodo) })}</p>
                    ) : null}
                </>
            )}
            {data !== null ? (
                <p className="mt-2 text-xs text-gray-400">
                    {sofrUrl ? <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={sofrUrl} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.sofrIorbSourceSofr')}</a> : null}
                    {sofrUrl && iorbUrl ? ' · ' : null}
                    {iorbUrl ? <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={iorbUrl} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.sofrIorbSourceIorb')}</a> : null}
                </p>
            ) : null}
            {data !== null && data.atribucion ? (
                <p className="mt-1 text-xs text-gray-400" lang="en">{data.atribucion}</p>
            ) : null}
            {data !== null && data.aviso_dtcc ? (
                <p className="mt-1 text-xs text-gray-400" lang="en">{data.aviso_dtcc}</p>
            ) : null}
        </section>
    );
}
