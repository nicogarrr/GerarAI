import type { Metadata } from 'next';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { getLiveMarkets } from '@/lib/actions/live-quotes.actions';
import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { PageHeader } from '@/components/ui/page-header';

import MarketsHubTabs from '@/components/market/MarketsHubTabs';
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.metaTitle', 'markets.metaDescription');
}

export default async function MercadosPage() {
    const t = await getT();
    // Si Yahoo falla ahora, el panel arranca vacio y reintenta solo al minuto:
    // el error inicial nunca deja la pagina en blanco.
    const initial = await getLiveMarkets().catch(() => null);
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
      <MarketsHubTabs />
            <PageHeader
                title={t('markets.metaTitle')}
                description={t('markets.pageDescription')}
            />
            <LiveMarketsPanel initial={initial} />
        </main>
    );
}
