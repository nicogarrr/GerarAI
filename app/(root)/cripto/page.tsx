import type { Metadata } from 'next';

import { getCriptoSentiment, type CriptoSentimentResult } from '@/lib/actions/cripto.actions';
import { FearGreedSection } from '@/components/cripto/FearGreedSection';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.cripto.metaTitle', 'markets.cripto.metaDescription');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

/**
 * /cripto: sentimiento (Fear & Greed, alternative.me) ya conectado; el mercado
 * (precios y capitalización) sigue en estado no_disponible hasta que una
 * fuente con licencia clara lo permita. Cada cifra lleva fuente y fecha; sin
 * fuente, no hay cifra.
 */
export default async function CriptoPage() {
    const [t, f] = await Promise.all([getT(), getFormat()]);
    let sentiment: CriptoSentimentResult | null = null;
    try {
        sentiment = await getCriptoSentiment();
    } catch {
        sentiment = null; // backend caído: la sección declara no_disponible
    }
    return (
        <main className="mx-auto w-full max-w-3xl px-4 py-6">
            <h1 className="text-2xl font-semibold text-gray-100">{t('markets.cripto.title')}</h1>
            <p className="mt-2 text-sm text-gray-400">{t('markets.cripto.intro')}</p>
            <div className="mt-6 flex flex-col gap-8">
                <FearGreedSection
                    data={sentiment}
                    ti={t}
                    formatDate={(iso) => f.formatMarketDate(iso)}
                />
                <section aria-labelledby="cripto-mercado-title">
                    <h2 id="cripto-mercado-title" className="text-xl font-semibold text-gray-100">
                        {t('markets.cripto.marketTitle')}
                    </h2>
                    <div className="mt-4 rounded-xl border border-gray-800 px-4 py-6">
                        <h3 className="text-lg font-semibold text-gray-100">
                            {t('markets.cripto.unavailableTitle')}
                        </h3>
                        <p role="status" className="mt-2 text-sm text-gray-400">{t('markets.cripto.unavailableBody')}</p>
                    </div>
                </section>
            </div>
        </main>
    );
}
