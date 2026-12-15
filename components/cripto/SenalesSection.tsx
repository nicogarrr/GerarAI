import type { CriptoSenalItem, CriptoSenalesResult } from '@/lib/actions/cripto.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';

type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

type Fmt = { dateTime: (iso: string) => string };

function SenalRow({ item, ti, fmt }: { item: CriptoSenalItem; ti: TiFn; fmt: Fmt }) {
    const vigente = item.estado === 'vigente' && item.valor !== null;
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">
                    {item.simbolo}: {item.tipo}
                </span>
                {vigente ? (
                    <span className="text-lg font-semibold text-gray-100">{item.valor}</span>
                ) : (
                    <span className="text-sm text-gray-400">{ti('markets.cripto.signalStale')}</span>
                )}
            </div>
            {vigente && item.umbral !== null ? (
                <p className="text-xs text-gray-400">{ti('markets.cripto.signalThreshold', { value: item.umbral })}</p>
            ) : null}
            <p className="text-xs text-gray-400">
                {item.fuente} · {ti('markets.cripto.signalDataAt', { date: fmt.dateTime(item.ts_dato_utc) })}
            </p>
        </li>
    );
}

export function SenalesSection({ data, ti = esT, fmt }: {
    data: CriptoSenalesResult | null; ti?: TiFn; fmt: Fmt;
}) {
    const senales = data?.senales ?? [];
    // Sin señales no hay bloque: una tarjeta vacía no aporta nada.
    if (senales.length === 0 && data?.status !== 'restricted') return null;
    return (
        <section aria-labelledby="cripto-senales-title">
            <h2 id="cripto-senales-title" className="text-xl font-semibold text-gray-100">
                {ti('markets.cripto.signalsTitle')}
            </h2>
            {senales.length > 0 ? (
                <p className="mt-1 text-xs text-gray-400">{ti('markets.cripto.signalsNote')}</p>
            ) : null}
            {data === null || senales.length === 0 ? (
                <p role="status" className="mt-1 text-sm text-gray-400">
                    {data !== null && data.status === 'restricted'
                        ? ti('markets.cripto.signalsRestricted')
                        : ti('markets.cripto.signalsEmpty')}
                </p>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {senales.map((item) => (
                        <SenalRow key={`${item.simbolo}-${item.tipo}-${item.ts_dato_utc}`} item={item} ti={ti} fmt={fmt} />
                    ))}
                </ul>
            )}
        </section>
    );
}
