import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, Bookmark } from 'lucide-react';

import { CompanyForum } from '@/components/research/CompanyForum';
import { PageHeader } from '@/components/ui/page-header';
import { getCompanyForum, getCompanyForumAtPost } from '@/lib/actions/company-forum.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { validateUsernameForClaim } from '@/lib/auth/username-policy';
import { getT } from '@/lib/i18n/server';
import { watchlistAddTarget } from '@/lib/watchlist/add-target';
import { assertTickerShape } from '@/lib/research/assert-ticker-shape';

export const dynamic = 'force-dynamic';
type Props = {
  params: Promise<{ ticker: string }>;
  searchParams: Promise<{ comentario?: string | string[] }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const t = await getT();
  return {
    title: t('research.forum.title', { ticker: (await params).ticker.toUpperCase() }),
    robots: { index: false, follow: false },
  };
}

export default async function ForumPage({ params, searchParams }: Props) {
  const ticker = (await params).ticker.trim().toUpperCase();
  assertTickerShape(ticker);
  const { username } = await requireAuthenticatedUser();
  const { comentario } = await searchParams;
  const postId = typeof comentario === 'string' && /^[1-9]\d{0,9}$/.test(comentario)
    && Number(comentario) <= 2_147_483_647 ? Number(comentario) : null;
  const [t, feed] = await Promise.all([
    getT(), postId ? getCompanyForumAtPost(ticker, postId) : getCompanyForum(ticker),
  ]);
  const symbol = feed.ok ? feed.data.ticker : ticker;
  const target = feed.ok ? watchlistAddTarget(symbol) : null;
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-2xl flex-col gap-5">
      <PageHeader
        title={t('research.forum.title', { ticker: symbol })}
        description={t('research.forum.spaceDescription', { ticker: symbol })}
        back={(
          <span className="flex flex-wrap items-center gap-x-5 gap-y-1">
            <Link href={`/research/${encodeURIComponent(symbol)}`} prefetch={false}
              className="inline-flex min-h-11 items-center gap-2 text-sm text-teal-300">
              <ArrowLeft aria-hidden className="size-4" />{t('research.forum.back', { ticker: symbol })}
            </Link>
            <Link href={`/research/${encodeURIComponent(symbol)}/tesis`} prefetch={false}
              className="inline-flex min-h-11 items-center gap-2 text-sm text-teal-300">
              {t('research.forum.thesisLink', { ticker: symbol })}
            </Link>
            <Link href="/comunidad" prefetch={false}
              className="inline-flex min-h-11 items-center gap-2 text-sm text-teal-300">
              {t('nav.items.comunidad')}
            </Link>
            {target && (
              <Link href={target.href} prefetch={false}
                aria-label={`${t('nav.items.watchlist')}: ${target.symbol}`}
                className="inline-flex min-h-11 items-center gap-2 text-sm text-teal-300">
                <Bookmark aria-hidden className="size-4" />{t('nav.items.watchlist')}
              </Link>
            )}
          </span>
        )}
      />
      <CompanyForum key={`${symbol}:${postId ?? ''}`} ticker={symbol} initial={feed} selectedId={postId}
        username={username && validateUsernameForClaim(username).ok ? username : null} />
    </main>
  );
}
