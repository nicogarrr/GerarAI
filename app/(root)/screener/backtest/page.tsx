import type { Metadata } from 'next';

import ScreenerBacktestPanel from '@/components/screener/ScreenerBacktestPanel';
import ScreenerTabs from '@/components/screener/ScreenerTabs';
import { PageHeader } from '@/components/ui/page-header';
import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('screener.backtest.title'), description: t('screener.backtest.intro') };
}

export default async function ScreenerBacktestPage() {
    const t = await getT();
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-5xl space-y-6">
            <ScreenerTabs active="backtest" />
            <PageHeader title={t('screener.backtest.title')} />
            <ScreenerBacktestPanel />
        </main>
    );
}
