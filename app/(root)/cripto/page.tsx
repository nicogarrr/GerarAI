import type { Metadata } from 'next';
import { randomUUID } from 'node:crypto';
import { InfoTip } from '@/components/ui/info-tip';
import ResearchRateLimited from '@/components/research/ResearchRateLimited';
import { RATE_LIMIT_DEFAULT_WAIT_SECONDS } from '@/lib/research/rate-limit';
import { AppError } from '@/lib/types/errors';

import {
    getCriptoInforme,
    getCriptoMarket,
    getCriptoSenales,
    getCriptoSentiment,
} from '@/lib/actions/cripto.actions';
import { FearGreedSection } from '@/components/cripto/FearGreedSection';
import { InformeSection } from '@/components/cripto/InformeSection';
import { MarketSection } from '@/components/cripto/MarketSection';
import { SenalesSection } from '@/components/cripto/SenalesSection';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.cripto.metaTitle', 'markets.cripto.metaDescription');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

// Este caller no reintenta: muestra el plazo declarado por el motor. Si no
// hay plazo válido, se mantiene la espera de resguardo del límite compartido.
function retryWait(result: PromiseSettledResult<unknown>, now: number): number {
    if (result.status !== 'rejected' || !(result.reason instanceof AppError) || result.reason.statusCode !== 429) return 0;
    const header = (result.reason.cause as { retryAfter?: unknown } | null)?.retryAfter;
    const raw = typeof header === 'string' ? header.trim() : '';
    const seconds = /^\d+$/.test(raw) ? Number(raw) : (Date.parse(raw) - now) / 1_000;
    return Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds) : RATE_LIMIT_DEFAULT_WAIT_SECONDS;
}

/**
 * /cripto: sentimiento (Fear & Greed, alternative.me) y mercado (ranking por
 * volumen de Kraken, precio de contraste de Coinbase). Cada cifra lleva fuente
 * y hora de lectura; sin dato o desfasado, no hay cifra.
 */
export default async function CriptoPage() {
    const [t, f] = await Promise.all([getT(), getFormat()]);
    const reads = await Promise.allSettled([
        getCriptoSentiment(), getCriptoMarket(), getCriptoSenales(), getCriptoInforme(),
    ] as const);
    const now = Date.now();
    const [sentimentWait, marketWait, signalsWait, paperWait] = [
        retryWait(reads[0], now), retryWait(reads[1], now), retryWait(reads[2], now), retryWait(reads[3], now),
    ];
    const waitSeconds = Math.max(sentimentWait, marketWait, signalsWait, paperWait);
    // No ocultar resultados válidos por un 429 parcial ni ofrecer otros
    // enlaces a la misma URL mientras el reintento global está bloqueado.
    // null indica un fallo de lectura; el vacío de la fuente viaja en la respuesta del motor.
    const ready = <T,>(result: PromiseSettledResult<T>): T | null => result.status === 'fulfilled' ? result.value : null;
    const [sentiment, market, senales, informe] = [ready(reads[0]), ready(reads[1]), ready(reads[2]), ready(reads[3])] as const;
    // El backend manda instantes UTC, a veces sin offset («…T14:00:00» en
    // señales): sin la Z, JS los lee en la zona del proceso y la hora
    // pintada depende de dónde corra el servidor. Se declara UTC y se
    // pinta en la hora del usuario, como el resto de la app.
    const asUtc = (iso: string) => (/(?:Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : `${iso}Z`);
    // El motor emite Decimal como texto de punto fijo. El locale solo se
    // aplica al mostrarlo: ni el texto vacío es cero ni se reinterpretan separadores.
    const decimalText = (value: string): number | null => {
        if (typeof value !== 'string' || !/^-?\d+(?:\.\d+)?$/.test(value.trim())) return null;
        const parsed = Number(value);
        return Number.isFinite(parsed) ? parsed : null;
    };
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <h1 className="flex items-center gap-1 text-2xl font-semibold text-gray-100">{t('markets.cripto.title')}<InfoTip label={t('markets.cripto.title')}><p>{t('markets.cripto.intro')}</p></InfoTip></h1>
            <div className="mt-6 flex flex-col gap-8">
                {waitSeconds > 0 ? <ResearchRateLimited key={randomUUID()} waitSeconds={waitSeconds} inline /> : null}
                {!sentimentWait ? <FearGreedSection
                    data={sentiment}
                    retryAllowed={waitSeconds === 0}
                    ti={t}
                    formatDate={(iso) => f.formatMarketDate(iso)}
                /> : null}
                {!marketWait ? <MarketSection
                    data={market}
                    retryAllowed={waitSeconds === 0}
                    ti={t}
                    fmt={{
                        price: (usd) => f.formatPrice(usd, 'USD'),
                        percent: (pct) => f.formatPercent(pct, { fromRatio: false, digits: 2, signDisplay: 'always' }),
                        volume: (usd) => f.formatMoneyCompact(usd, 'USD'),
                        // Hora del usuario, como el resto de la app: antes
                        // Cripto forzaba UTC y la misma lectura se leía
                        // 1-2 h antes que en Mercados/Hoy.
                        dateTime: (iso) => f.formatUserDateTime(asUtc(iso), {
                            day: 'numeric', month: 'short', year: 'numeric',
                            hour: '2-digit', minute: '2-digit', second: '2-digit',
                        }),
                    }}
                /> : null}
                {!signalsWait ? <SenalesSection
                    data={senales}
                    retryAllowed={waitSeconds === 0}
                    ti={t}
                    fmt={{
                        dateTime: (iso) => f.formatUserDateTime(asUtc(iso), {
                            day: 'numeric', month: 'short', year: 'numeric',
                            hour: '2-digit', minute: '2-digit',
                        }),
                        number: (value) => {
                            const parsed = decimalText(value);
                            return parsed === null ? null : f.formatNumber(parsed, { maximumFractionDigits: 3 });
                        },
                    }}
                /> : null}
                {!paperWait ? <InformeSection
                    data={informe}
                    retryAllowed={waitSeconds === 0}
                    ti={t}
                    fmt={{
                        percent: (pct) => f.formatPercent(decimalText(pct), { fromRatio: false, digits: 2 }, t('markets.cripto.paperNoData')),
                    }}
                /> : null}
            </div>
        </main>
    );
}
