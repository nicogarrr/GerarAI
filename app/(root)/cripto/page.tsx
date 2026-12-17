import type { Metadata } from 'next';
import { InfoTip } from '@/components/ui/info-tip';

import {
    getCriptoInforme,
    getCriptoMarket,
    getCriptoSenales,
    getCriptoSentiment,
    type CriptoInformeResult,
    type CriptoMarketResult,
    type CriptoSenalesResult,
    type CriptoSentimentResult,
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

/**
 * /cripto: sentimiento (Fear & Greed, alternative.me) y mercado (ranking por
 * volumen de Kraken, precio de contraste de Coinbase). Cada cifra lleva fuente
 * y hora de lectura; sin dato o desfasado, no hay cifra.
 */
export default async function CriptoPage() {
    const [t, f] = await Promise.all([getT(), getFormat()]);
    let sentiment: CriptoSentimentResult | null = null;
    let market: CriptoMarketResult | null = null;
    let senales: CriptoSenalesResult | null = null;
    let informe: CriptoInformeResult | null = null;
    const [sentimentRes, marketRes, senalesRes, informeRes] = await Promise.allSettled([
        getCriptoSentiment(), getCriptoMarket(), getCriptoSenales(), getCriptoInforme(),
    ]);
    // backend caído: cada sección declara no_disponible por separado
    if (sentimentRes.status === 'fulfilled') sentiment = sentimentRes.value;
    if (marketRes.status === 'fulfilled') market = marketRes.value;
    if (senalesRes.status === 'fulfilled') senales = senalesRes.value;
    if (informeRes.status === 'fulfilled') informe = informeRes.value;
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
                <FearGreedSection
                    data={sentiment}
                    ti={t}
                    formatDate={(iso) => f.formatMarketDate(iso)}
                />
                <MarketSection
                    data={market}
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
                />
                <SenalesSection
                    data={senales}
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
                />
                <InformeSection
                    data={informe}
                    ti={t}
                    fmt={{
                        percent: (pct) => f.formatPercent(decimalText(pct), { fromRatio: false, digits: 2 }, t('markets.cripto.paperNoData')),
                    }}
                />
            </div>
        </main>
    );
}
