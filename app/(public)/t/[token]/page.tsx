import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { headers } from 'next/headers';
import { cache } from 'react';

import { PublicShareRetry } from '@/components/research/PublicShareRetry';
import ThesisMarkdown from '@/components/research/ThesisMarkdown';
import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import { isPublicShareLimited } from '@/lib/research/public-share-fetch';
import { getPublicThesis } from '@/lib/research/public-thesis';
import { cn } from '@/lib/utils';

export const dynamic = 'force-dynamic';

type PageProps = { params: Promise<{ token: string }> };

const cachedPublicThesis = cache(getPublicThesis);

async function readPublicThesis(token: string) {
  const forwardedFor = ((await headers()).get('x-forwarded-for') ?? '')
    .split(',')
    .pop()
    ?.trim();
  return cachedPublicThesis(token, forwardedFor || null);
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { token } = await params;
  const [thesis, t] = await Promise.all([readPublicThesis(token), getT()]);
  if (!thesis || thesis === 'offline' || isPublicShareLimited(thesis)) {
    return { title: t('researchShared.publicThesis.unavailableTitle'), robots: { index: false, follow: false }, referrer: 'no-referrer' };
  }
  return {
    title: `${thesis.company.name} (${thesis.company.ticker}) · ${t('researchShared.publicThesis.metaTitle')}`,
    description: t('researchShared.publicThesis.metaDescription', { company: thesis.company.name }),
    robots: { index: false, follow: false },
    referrer: 'no-referrer',
  };
}

export default async function PublicThesisPage({ params }: PageProps) {
  const { token } = await params;
  const [thesis, t, f, locale] = await Promise.all([readPublicThesis(token), getT(), getFormat(), getLocale()]);
  if (thesis === null) notFound();
  if (thesis === 'offline') return <PublicShareRetry limited={false} />;
  if (isPublicShareLimited(thesis)) return <PublicShareRetry limited retryAfterSeconds={thesis.retryAfterSeconds} />;

  const published = thesis.published_at
    ? f.formatUserDate(thesis.published_at, { dateStyle: 'long' }, '')
    : null;
  const ratingKey = RATING_KEYS[thesis.rating];
  const rating = ratingKey ? t(ratingKey) : thesis.rating.replaceAll('_', ' ');

  return (
    <main className="container max-w-4xl py-8 sm:py-12" id="content">
      <article className="min-w-0">
        <header className="border-b border-gray-800 pb-6">
          <div className="flex flex-wrap items-center gap-2">
            <Badge className="border-teal-700/60 text-teal-200" variant="outline">{t('researchShared.publicThesis.badge')}</Badge>
            <Badge variant="outline">{rating}</Badge>
            <span className="text-xs text-gray-500">
              v{thesis.version}
              {published ? ` · ${t('researchShared.publicThesis.publishedOn', { date: published })}` : ''}
            </span>
          </div>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight text-gray-50 sm:text-4xl">
            {thesis.company.name}
          </h1>
          <p className="mt-1 font-mono text-sm text-gray-400">{thesis.company.ticker}</p>
          <p className="mt-4 max-w-2xl text-sm leading-6 text-gray-400">{t('researchShared.publicThesis.disclaimer')}</p>
        </header>

        <section aria-label={t('researchShared.publicThesis.expectedValue')} className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-gray-500">{t('researchShared.publicThesis.expectedValue')}</p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
              {f.formatMoney(thesis.expected_value, thesis.company.currency ?? undefined, undefined, f.na)}
            </p>
          </div>
          <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-gray-500">{t('researchShared.publicThesis.priceInThesis')}</p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
              {f.formatMoney(thesis.current_price, thesis.company.currency ?? undefined, undefined, f.na)}
            </p>
          </div>
          <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-gray-500">{t('researchShared.publicThesis.margin')}</p>
            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
              {f.marginOfSafety(thesis.margin_of_safety, thesis.expected_value)}
            </p>
          </div>
        </section>

        {thesis.hypothesis ? (
          <section className="mt-8">
            <h2 className="text-lg font-semibold text-gray-100">{t('researchShared.publicThesis.hypothesis')}</h2>
            <p className="mt-2 text-base leading-7 text-gray-300">{thesis.hypothesis}</p>
          </section>
        ) : null}

        <section className="mt-8">
          <h2 className="text-lg font-semibold text-gray-100">{t('researchShared.publicThesis.analysis')}</h2>
          <div className="mt-3">
            <ThesisMarkdown content={thesis.thesis_markdown || thesis.executive_summary} locale={locale} />
          </div>
        </section>

        {thesis.catalysts && thesis.catalysts.length > 0 ? (
          <section className="mt-8">
            <h2 className="text-lg font-semibold text-gray-100">{t('researchShared.publicThesis.catalysts')}</h2>
            <ul className="mt-2 list-disc space-y-2 pl-5 text-sm leading-6 text-gray-300">
              {thesis.catalysts.map((item, index) => (
                <li key={`${item.label ?? 'catalyst'}-${index}`}>
                  {item.label ?? t('researchShared.publicThesis.catalystFallback')}
                  {item.date ? (
                    <span className="text-gray-500">
                      {' · '}
                      {f.formatUserDate(item.date, { dateStyle: 'long' }, item.date)}
                      {item.estimated ? ` · ${t('researchShared.publicThesis.estimated')}` : ''}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {thesis.invalidation_criteria && thesis.invalidation_criteria.length > 0 ? (
          <section className="mt-8">
            <h2 className="text-lg font-semibold text-gray-100">{t('researchShared.publicThesis.invalidation')}</h2>
            <ul className="mt-2 list-disc space-y-2 pl-5 text-sm leading-6 text-gray-300">
              {thesis.invalidation_criteria.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </section>
        ) : null}

        <footer className="mt-10 border-t border-gray-800 pt-6">
          <p className="text-xs text-gray-500">{t('researchShared.publicThesis.footerNote')}</p>
          <div className="mt-4 flex flex-wrap gap-3">
            <Link
              className={cn(buttonVariants({ size: 'sm' }), 'font-medium')}
              href={`/research/${encodeURIComponent(thesis.company.ticker)}`}
            >
              {t('researchShared.publicThesis.analyzeCta', { ticker: thesis.company.ticker })}
            </Link>
            <Link
              className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'font-medium')}
              href="/metodologia"
            >
              {t('researchShared.publicThesis.methodologyCta')}
            </Link>
          </div>
        </footer>
      </article>
    </main>
  );
}


