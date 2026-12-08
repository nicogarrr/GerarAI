import type { CotIndicator, CotIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import type { Locale } from '@/lib/i18n/locale';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

const NAME: Record<CotIndicator['id'], { name: TranslationKey; unit: TranslationKey }> = {
    sp500: { name: 'calendar.macro.cotSp500', unit: 'calendar.macro.cotUnit' },
    nasdaq100: { name: 'calendar.macro.cotNasdaq100', unit: 'calendar.macro.cotUnit' },
    bono_usa_10a: { name: 'calendar.macro.cotBonoUsa10a', unit: 'calendar.macro.cotUnit' },
    oro: { name: 'calendar.macro.cotOro', unit: 'calendar.macro.cotUnit' },
    petroleo_wti: { name: 'calendar.macro.cotPetroleoWti', unit: 'calendar.macro.cotUnit' },
    euro_dolar: { name: 'calendar.macro.cotEuroDolar', unit: 'calendar.macro.cotUnit' },
};

/** "2026-12-01" -> fecha larga local (1 de diciembre de 2026). Otro formato: el texto tal cual. */
export function cotDateLabel(iso: string, locale: Locale): string {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
    if (!m) return iso;
    return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
        .format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))));
}

export function CotIndicatorRow({ item, ti = esT, locale = 'es', valueLabel, changeLabel, formatValue }: {
    item: CotIndicator; ti?: TiFn; locale?: Locale; valueLabel: string | null; changeLabel: string | null;
    formatValue: (value: number) => string;
}) {
    const hasValue = item.valor !== null && item.periodo !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    const period = item.periodo ? cotDateLabel(item.periodo, locale) : null;
    const names = NAME[item.id];
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti(names.name)}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">{valueLabel}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('calendar.macro.cotNoValue') : ti('calendar.macro.cotUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && period ? (
                <p className="text-xs text-gray-400">{ti(names.unit)} · {ti('calendar.macro.cotPeriod', { date: period })}</p>
            ) : null}
            {hasValue && item.largos !== null && item.cortos !== null ? (
                <p className="text-xs text-gray-400">
                    {ti('calendar.macro.cotBreakdown', {
                        longs: formatValue(item.largos), shorts: formatValue(item.cortos),
                        oi: item.interes_abierto !== null ? formatValue(item.interes_abierto) : ti('calendar.macro.cotNoOi'),
                    })}
                    {changeLabel !== null ? ` · ${ti('calendar.macro.cotWeeklyChange', { change: changeLabel })}` : null}
                </p>
            ) : null}
            {item.estado === 'desfasado' && period ? (
                <p role="status" className="text-xs text-amber-300">{ti('calendar.macro.cotStale', { date: period })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('calendar.macro.cotSource')}</a>
            </p>
        </li>
    );
}

export function CotSection({ data, ti = esT, locale = 'es', formatValue }: {
    data: CotIndicatorsResult | null; ti?: TiFn; locale?: Locale;
    formatValue: (value: number) => string;
}) {
    const signed = (v: number) => (v > 0 ? `+${formatValue(v)}` : formatValue(v));
    return (
        <section aria-labelledby="cot-title">
            <h2 id="cot-title" className="text-xl font-semibold text-gray-100">{ti('calendar.macro.cotTitle')}</h2>
            <p className="mt-1 text-xs text-gray-400">{ti('calendar.macro.cotNote')}</p>
            {data === null || data.indicators.length === 0 ? (
                <p role="status" className="mt-4 text-sm text-gray-400">{ti('calendar.macro.cotUnavailable')}</p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <CotIndicatorRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            locale={locale}
                            valueLabel={item.valor === null ? null : `${signed(item.valor)} ${ti('calendar.macro.cotContracts')}`}
                            changeLabel={item.variacion_semanal === null ? null : signed(item.variacion_semanal)}
                            formatValue={formatValue}
                        />
                    ))}
                </ul>
            )}
        </section>
    );
}
