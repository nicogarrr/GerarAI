import Link from 'next/link';
import type { CriptoSenalItem, CriptoSenalesResult } from '@/lib/actions/cripto.actions';
import type { TranslationKey, TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;

type Fmt = { dateTime: (iso: string) => string; number: (value: string) => string | null };

function signalTypeLabel(type: string, t: TiFn): string {
    switch (type) {
        case 'rsi_sobreventa': return t('markets.cripto.signalTypes.rsiOversold');
        case 'rsi_sobrecompra': return t('markets.cripto.signalTypes.rsiOverbought');
        case 'volumen_anomalo': return t('markets.cripto.signalTypes.unusualVolume');
        case 'funding_extremo': return t('markets.cripto.signalTypes.extremeFunding');
        case 'oi_salto': return t('markets.cripto.signalTypes.openInterestJump');
        default: return t('markets.cripto.signalTypes.unknown');
    }
}

function SenalRow({ item, value, threshold, ti, fmt }: {
    item: CriptoSenalItem; value: string | null; threshold: string | null; ti: TiFn; fmt: Fmt;
}) {
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">
                    {item.simbolo}: {signalTypeLabel(item.tipo, ti)}
                </span>
                {value !== null ? (
                    <span className="text-lg font-semibold text-gray-100">{value}</span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'desfasado' ? ti('markets.cripto.signalStale') : ti('common.na')}
                    </span>
                )}
            </div>
            {value !== null && threshold !== null ? (
                <p className="text-xs text-gray-400">{ti('markets.cripto.signalThreshold', { value: threshold })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                {item.fuente} · {ti('markets.cripto.signalDataAt', { date: fmt.dateTime(item.ts_dato_utc) })}
            </p>
        </li>
    );
}

export function SenalesSection({ data, ti, fmt, retryAllowed = true }: {
    data: CriptoSenalesResult | null; ti: TiFn; fmt: Fmt; retryAllowed?: boolean;
}) {
    const senales = (data?.senales ?? []).map((item) => ({
        item,
        value: item.estado === 'vigente' && item.valor !== null ? fmt.number(item.valor) : null,
        threshold: item.estado === 'vigente' && item.umbral !== null ? fmt.number(item.umbral) : null,
    }));
    // Sin señales de verdad no hay bloque: una tarjeta vacía no aporta nada.
    // Pero un fallo de carga (data null) no es «sin señales»: antes la
    // sección desaparecía y el vacío parecía un resultado. Se declara con
    // motivo y reintento, como el resto de secciones.
    if (data !== null && senales.length === 0 && data.status !== 'restricted') return null;
    return (
        <section aria-labelledby="cripto-senales-title">
            <h2 id="cripto-senales-title" className="text-xl font-semibold text-gray-100">
                {ti('markets.cripto.signalsTitle')}
            </h2>
            {senales.length > 0 ? (
                <>
                    <p className="mt-1 text-xs text-gray-400">{ti('markets.cripto.signalsNote')}</p>
                    <p className="mt-1 text-sm tabular-nums text-gray-300">
                        {ti('markets.cripto.signalsCounts', {
                            vigentes: senales.filter(({ value }) => value !== null).length,
                            total: senales.length,
                        })}
                    </p>
                </>
            ) : null}
            {data === null || senales.length === 0 ? (
                <div role="status" className="mt-1 text-sm text-gray-400">
                    <p>
                        {data !== null && data.status === 'restricted'
                            ? ti('markets.cripto.signalsRestricted')
                            : ti('markets.cripto.signalsUnavailable')}
                    </p>
                    {retryAllowed && data === null ? (
                        <Link href="/cripto" className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                            {ti('common.actions.retry')}
                        </Link>
                    ) : null}
                </div>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {senales.map(({ item, value, threshold }) => (
                        <SenalRow key={`${item.simbolo}-${item.tipo}-${item.ts_dato_utc}`} item={item} value={value} threshold={threshold} ti={ti} fmt={fmt} />
                    ))}
                </ul>
            )}
        </section>
    );
}
