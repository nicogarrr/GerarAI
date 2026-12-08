import type { Metadata } from 'next';

import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.cripto.metaTitle', 'markets.cripto.metaDescription');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

/**
 * /cripto: estado no_disponible hasta que una fuente de cripto con licencia
 * clara permita mostrar datos (sentimiento primero, mercado después). Mientras
 * tanto NO se muestra ninguna cifra: ni precios, ni capitalización, ni un
 * índice de sentimiento inventado.
 */
export default async function CriptoPage() {
    const t = await getT();
    return (
        <main className="mx-auto w-full max-w-3xl px-4 py-6">
            <h1 className="text-2xl font-semibold text-gray-100">{t('markets.cripto.title')}</h1>
            <p className="mt-2 text-sm text-gray-400">{t('markets.cripto.intro')}</p>
            <section aria-labelledby="cripto-nd-title" className="mt-6 rounded-xl border border-gray-800 px-4 py-6">
                <h2 id="cripto-nd-title" className="text-lg font-semibold text-gray-100">
                    {t('markets.cripto.unavailableTitle')}
                </h2>
                <p role="status" className="mt-2 text-sm text-gray-400">{t('markets.cripto.unavailableBody')}</p>
            </section>
        </main>
    );
}
