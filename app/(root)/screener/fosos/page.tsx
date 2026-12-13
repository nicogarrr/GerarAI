import type { Metadata } from 'next';

import { MoatRankingTable } from '@/components/research/MoatRankingTable';
import ScreenerTabs from '@/components/screener/ScreenerTabs';
import { PageHeader } from '@/components/ui/page-header';
import { getResearchMoatRanking } from '@/lib/actions/research.actions';
import { i18nPageTitle } from '@/lib/i18n/metadata';
import { getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageTitle('research.moat.ranking.title');
}

export default async function MoatRankingPage() {
  const t = await getT();
  const ranking = await getResearchMoatRanking();

  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-5xl space-y-6 py-4 sm:py-6">
      <ScreenerTabs />
      <PageHeader title={t('research.moat.ranking.title')} />
      {ranking && (ranking.evaluated.length > 0 || ranking.not_evaluable.length > 0) ? (
        <>
          <a className="inline-flex min-h-11 items-center text-sm text-teal-300 underline" href="/api/moat/ranking?format=csv" download>
            {t('research.moat.ranking.csv')}
          </a>
          <MoatRankingTable ranking={ranking} ti={t} />
        </>
      ) : (
        <p className="text-sm text-muted-foreground">{t('research.moat.ranking.empty')}</p>
      )}
    </main>
  );
}
