import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft } from 'lucide-react';
import { Button } from '@/components/ui/button';
import BackendOffline from '@/components/system/BackendOffline';
import WhatIfSimulator from '@/components/portfolio/WhatIfSimulator';
import WhatIfScenarioPanel from '@/components/portfolio/WhatIfScenarioPanel';
import { getPortfolioSummary } from '@/lib/actions/portfolio.actions';
import { redirectToSignIn } from '@/lib/auth/sign-in-redirect';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT } from '@/lib/i18n/server';

import { JourneyHelpLink } from '@/components/help/JourneyHelpLink';
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  const ti = await getT();
  return {
    title: ti('portfolio.whatIf.metaTitle'),
    description: ti('portfolio.whatIf.metaDescription'),
  };
}

export default async function PortfolioWhatIfPage() {
  const ti = await getT();
  let userId: string;
  try {
    userId = (await requireAuthenticatedUser()).id;
  } catch {
    return redirectToSignIn();
  }
  let summary: Awaited<ReturnType<typeof getPortfolioSummary>> | null = null;
  try {
    summary = await getPortfolioSummary(userId);
  } catch (error) {
    if (isBackendUnavailableError(error)) {
      return <BackendOffline feature={ti('portfolio.whatIf.title')} retryHref="/portfolio/what-if" />;
    }
    throw error;
  }
  const holdings = summary.holdings.map((h) => ({
    symbol: h.symbol,
    name: h.name ?? null,
    quantity: h.quantity,
    currentPrice: h.currentPrice,
    nativeCurrency: h.nativeCurrency,
  }));
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6">
      <header className="flex min-w-0 flex-col gap-4 border-b border-gray-800 pb-5">
        <div>
          <Button asChild className="mb-4" size="sm" variant="ghost">
            <Link href="/portfolio">
              <ArrowLeft aria-hidden="true" className="h-4 w-4" />
              {ti('portfolio.whatIf.backToPortfolio')}
            </Link>
          </Button>
          <h1 className="mt-1 text-3xl font-bold text-gray-100">{ti('portfolio.whatIf.title')}</h1>
          <JourneyHelpLink journey="whatif" label={ti('portfolio.whatIf.helpJourney')} />
        </div>
      </header>
      <WhatIfSimulator
        holdings={holdings}
        canonicalBase={{
          totalValue: summary.totalValue,
          baseCurrency: summary.baseCurrency,
          cash: summary.cash,
          cashAssets: summary.cashAssets,
          marginDebt: summary.marginDebt,
          cashAsOf: summary.cashAsOf,
          positionsAsOf: summary.positionsAsOf,
        }}
      />
      <WhatIfScenarioPanel holdings={holdings} baseCurrency={summary.baseCurrency} />
    </main>
  );
}
