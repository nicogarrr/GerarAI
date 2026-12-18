import Link from 'next/link';
import type { CriptoSentimentIndicator, CriptoSentimentResult } from '@/lib/actions/cripto.actions';
import { t, type TranslationKey, type TranslationVars } from '@/lib/i18n/t';
import { InfoTip } from '@/components/ui/info-tip';


type TiFn = (key: TranslationKey, vars?: TranslationVars) => string;
const esT: TiFn = t;

/** Clasificacion de la API (ingles) -> clave i18n. Desconocida: texto tal cual. */
const CLASS_KEY: Record<string, TranslationKey> = {
    'Extreme Fear': 'markets.cripto.fngClassExtremeFear',
    Fear: 'markets.cripto.fngClassFear',
    Neutral: 'markets.cripto.fngClassNeutral',
    Greed: 'markets.cripto.fngClassGreed',
    'Extreme Greed': 'markets.cripto.fngClassExtremeGreed',
};

export function fngClassificationLabel(classification: string, ti: TiFn): string {
    const key = CLASS_KEY[classification];
    return key ? ti(key) : classification;
}

export function FearGreedRow({ item, ti = esT, dateLabel }: {
    item: CriptoSentimentIndicator; ti?: TiFn; dateLabel: string | null;
}) {
    const hasValue = item.valor !== null && (item.estado === 'ok' || item.estado === 'desfasado');
    return (
        <li className="flex flex-col gap-1 px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                <span className="flex-1 text-sm font-medium text-gray-100">{ti('markets.cripto.fngName')}</span>
                {hasValue ? (
                    <span className="text-lg font-semibold text-gray-100">
                        {item.valor}
                        {item.clasificacion ? (
                            <span className="ml-2 text-sm font-normal text-gray-300">
                                {fngClassificationLabel(item.clasificacion, ti)}
                            </span>
                        ) : null}
                    </span>
                ) : (
                    <span className="text-sm text-gray-400">
                        {item.estado === 'sin_datos' ? ti('markets.cripto.fngNoValue') : ti('markets.cripto.fngUnavailable')}
                    </span>
                )}
            </div>
            {hasValue && dateLabel ? (
                <p className="text-sm text-gray-200">{ti('markets.cripto.fngUnit')} · {ti('markets.cripto.fngPeriod', { date: dateLabel })}</p>
            ) : null}
            {item.estado === 'desfasado' && dateLabel ? (
                <p role="status" className="text-xs text-gray-400">{ti('markets.cripto.fngStale', { date: dateLabel })}</p>
            ) : null}
            <p className="text-sm text-gray-200">
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:underline" href={item.fuente_url} target="_blank" rel="noopener noreferrer">{ti('markets.cripto.fngSource')}</a>
                {' · '}{ti('markets.cripto.fngDisclaimer')}
            </p>
        </li>
    );
}

export function FearGreedSection({ data, ti = esT, formatDate, retryAllowed = true }: {
    data: CriptoSentimentResult | null; ti?: TiFn; formatDate: (iso: string) => string; retryAllowed?: boolean;
}) {
    return (
        <section aria-labelledby="fng-title">
            <div className="flex items-center gap-1">
                <h2 id="fng-title" className="text-xl font-semibold text-gray-100">{ti('markets.cripto.fngTitle')}</h2>
                <InfoTip label={ti('markets.cripto.fngTitle')}><p>{ti('markets.cripto.fngNote')}</p></InfoTip>
            </div>
            {data === null || data.indicators.length === 0 ? (
                <div role="status" className="mt-4 text-sm text-gray-400">
                    <p>{ti(data === null ? 'markets.cripto.fngLoadError' : 'markets.cripto.fngUnavailable')}</p>
                    {retryAllowed ? <Link href="/cripto" className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-teal-400/10 px-3 font-medium text-teal-300 hover:bg-teal-400/20">
                        {ti('common.actions.retry')}
                    </Link> : null}
                </div>
            ) : (
                <ul className="mt-4 divide-y divide-gray-800 rounded-xl border border-gray-800">
                    {data.indicators.map((item) => (
                        <FearGreedRow
                            key={item.id}
                            item={item}
                            ti={ti}
                            dateLabel={item.periodo ? formatDate(item.periodo) : null}
                        />
                    ))}
                </ul>
            )}
        </section>
    );
}
