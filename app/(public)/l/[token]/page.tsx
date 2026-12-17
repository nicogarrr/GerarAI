import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { headers } from 'next/headers';
import { cache } from 'react';

import { PublicShareRetry } from '@/components/research/PublicShareRetry';
import { SharedListCopyButton } from '@/components/research/SharedListCopyButton';
import { Badge } from '@/components/ui/badge';
import { getFormat, getT } from '@/lib/i18n/server';
import { isPublicShareLimited } from '@/lib/research/public-share-fetch';
import { getPublicSharedList } from '@/lib/research/public-shared-list';
import { communityPublicAlias } from '@/lib/research/community-public-alias';

export const dynamic = 'force-dynamic';

type PageProps = { params: Promise<{ token: string }> };

const cachedList = cache(getPublicSharedList);

async function readList(token: string) {
  const forwardedFor = ((await headers()).get('x-forwarded-for') ?? '')
    .split(',').pop()?.trim();
  return cachedList(token, forwardedFor || null);
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { token } = await params;
  const [list, t] = await Promise.all([readList(token), getT()]);
  return {
    title: list && list !== 'offline' && !isPublicShareLimited(list) ? list.title : t('research.sharedLists.publicTitle'),
    robots: { index: false, follow: false },
    referrer: 'no-referrer',
  };
}

export default async function PublicSharedListPage({ params }: PageProps) {
  const { token } = await params;
  const [list, t, f] = await Promise.all([readList(token), getT(), getFormat()]);
  if (list === null) notFound();
  if (list === 'offline') return <PublicShareRetry limited={false} />;
  if (isPublicShareLimited(list)) return <PublicShareRetry limited retryAfterSeconds={list.retryAfterSeconds} />;
  const author = communityPublicAlias(list.author);
  return (
    <main className="container max-w-3xl py-8 sm:py-12" id="content">
      <div className="flex flex-wrap items-center gap-2">
        <Badge className="border-teal-700/60 text-teal-200" variant="outline">
          {list.kind === 'model'
            ? t('research.sharedLists.kindModelBadge')
            : t('research.sharedLists.kindWatchlistBadge')}
        </Badge>
        <span className="text-sm text-gray-400">
          {t('research.sharedLists.snapshotAt', {
            date: f.formatUserDate(list.created_at, { dateStyle: 'long' }, ''),
          })}
        </span>
      </div>
      <h1 className="mt-3 text-3xl font-bold text-gray-100">{list.title}</h1>
      {list.description && (
        <p className="mt-2 text-base leading-6 text-gray-300">{list.description}</p>
      )}
      <p className="mt-2 text-sm text-gray-400">
        {author
          ? t('research.sharedLists.publicNote', { author })
          : t('research.sharedLists.publicNoteWithoutAuthor')}
      </p>
      <ul className="mt-6 divide-y divide-gray-800 rounded-xl border border-gray-800 bg-surface-1 px-4">
        {list.items.map((item) => (
          <li key={item.symbol} className="flex min-h-11 flex-wrap items-center justify-between gap-2 py-2">
            <span className="text-sm">
              <Link
                href={`/research/${encodeURIComponent(item.symbol)}`}
                prefetch={false}
                className="font-semibold text-teal-300 hover:text-teal-200"
              >
                {item.symbol}
              </Link>
              {item.company && <span className="ml-2 text-gray-400">{item.company}</span>}
            </span>
            {item.weight_pct !== null && item.weight_pct !== undefined && (
              <span className="text-sm tabular-nums text-gray-200">
                {t('research.sharedLists.weight', {
                  weight: f.formatNumber(item.weight_pct, { maximumFractionDigits: 2 }),
                })}
              </span>
            )}
          </li>
        ))}
      </ul>
      <div className="mt-6">
        <SharedListCopyButton token={token} />
      </div>
    </main>
  );
}
