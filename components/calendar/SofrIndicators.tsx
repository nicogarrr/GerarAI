import type { SofrIndicator, SofrIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<SofrIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    sofr: { name: 'calendar.macro.sofrRate', unit: 'calendar.macro.sofrUnit' },
    sofr_media_30: { name: 'calendar.macro.sofrAvg30', unit: 'calendar.macro.sofrUnit' },
    sofr_media_90: { name: 'calendar.macro.sofrAvg90', unit: 'calendar.macro.sofrUnit' },
    sofr_media_180: { name: 'calendar.macro.sofrAvg180', unit: 'calendar.macro.sofrUnit' },
};

export function SofrIndicatorRow({ item, ti = esT, valueLabel, updatedLabel }: {
    item: SofrIndicator; ti?: TiFn; valueLabel: string | null; updatedLabel: string | null;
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
                        {item.estado === 'sin_datos' ? ti('calendar.macro.sofrNoValue') : ti('calendar.macro.sofrUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && item.periodo ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.sofrPeriod', { period: item.periodo })}</p>
            ) : null}
            {item.estado === 'desfasado' && item.periodo ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.sofrStale', { period: item.periodo })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.sofrSource')}</a>
                {updatedLabel ? <span> · {ti('calendar.macro.sofrUpdated', { date: updatedLabel })}</span> : null}
            </p>
        </li>
    );
}

export function SofrSection({ data, ti = esT, formatValue, formatDailyValue, formatDate }: {
    data: SofrIndicatorsResult | null; ti?: TiFn;
    /** Medias SOFRAI: los 5 decimales que publica el NY Fed. */
    formatValue: (value: number) => string;
    /** SOFR diario: 2 decimales publicados; se admiten hasta 5 si la fuente los diera. */
    formatDailyValue: (value: number) => string;
    formatDate: (iso: string) => string;
}) {
    return (
        <section aria-labelledby="sofr-title">
            <h2 id="sofr-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.sofrTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.sofrNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.sofrUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <SofrIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            valueLabel={item.valor === null
                                ? null
                                : `${item.id === 'sofr' ? formatDailyValue(item.valor) : formatValue(item.valor)} %`}
                            updatedLabel={item.actualizado ? formatDate(item.actualizado) : null}
                        />
                    ))}
                </ul>
            )}
            {data !== null && data.atribucion ? (
                <p className="mt-2 text-xs text-gray-500" lang="en">{data.atribucion}</p>
            ) : null}
            {data !== null && data.aviso_dtcc ? (
                <p className="mt-1 text-xs text-gray-500" lang="en">{data.aviso_dtcc}</p>
            ) : null}
        </section>
    );
}
