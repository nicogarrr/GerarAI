import type { Metadata } from 'next';
import Link from 'next/link';
import { MessageCircle, MessagesSquare } from 'lucide-react';

import { CommunityHubJump } from '@/components/research/CommunityHubJump';
import { EmptyState } from '@/components/ui/empty-state';
import { PageHeader } from '@/components/ui/page-header';
import { getCompanyForum, type ForumPost } from '@/lib/actions/company-forum.actions';
import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { validateUsername } from '@/lib/auth/username-policy';
import { getFormat, getT } from '@/lib/i18n/server';
import { looksLikeTicker } from '@/lib/research/ticker-shape';

export const dynamic = 'force-dynamic';

/**
 * Hub de Comunidad: el foro vive por cotizada (/research/[ticker]/foro),
 * así que aquí no se inventa un feed global que el motor no ofrece.
 * Lo que sí existe y se agrega es la actividad de los foros de tu
 * watchlist (último comentario visible de cada una) y el salto directo
 * a cualquier foro por ticker. Sin sesión no hay hub: los foros son
 * solo para miembros y sus lecturas también exigen sesión.
 */

// Ocho foros en paralelo acotan el coste del hub; el resto de la
// watchlist sigue a un clic en su ficha.
const MAX_WATCHLIST_FORUMS = 8;

type ForumCard = {
  ticker: string;
  latest: ForumPost | null;
  unavailable: boolean;
};

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('nav.items.comunidad'), robots: { index: false, follow: false } };
}

export default async function CommunityHubPage() {
  const { username } = await requireAuthenticatedUser();
  const [t, fmt, watchlist] = await Promise.all([getT(), getFormat(), getWatchlistState()]);
  const tickers = [...new Set(watchlist.items.map((item) => item.symbol.trim().toUpperCase()))]
    .filter((symbol) => looksLikeTicker(symbol))
    .slice(0, MAX_WATCHLIST_FORUMS);
  const cards: ForumCard[] = await Promise.all(tickers.map(async (ticker) => {
    const feed = await getCompanyForum(ticker);
    if (!feed.ok) return { ticker, latest: null, unavailable: true };
    return { ticker: feed.data.ticker, latest: feed.data.posts[0] ?? null, unavailable: false };
  }));
  // Con actividad primero, por comentario más reciente; sin actividad
  // conserva el orden de la watchlist. Nunca se ordena por un dato que
  // no se muestra.
  cards.sort((a, b) => {
    if (a.latest && b.latest) return b.latest.id - a.latest.id;
    if (a.latest) return -1;
    if (b.latest) return 1;
    return 0;
  });
  const alias = username && validateUsername(username).ok ? username : null;

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-4xl flex-col gap-6">
      <PageHeader
        title={t('nav.items.comunidad')}
        description={t('research.forum.hubDescription')}
        descriptionMode="inline"
      />

      <section aria-labelledby="community-jump-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 className="text-base font-semibold text-gray-100" id="community-jump-title">
          {t('research.forum.hubJumpTitle')}
        </h2>
        <div className="mt-3">
          <CommunityHubJump />
        </div>
        <p className="mt-3 text-sm text-gray-400">
          {alias
            ? t('research.forum.identity', { name: alias })
            : t('research.forum.aliasHint')}
        </p>
      </section>

      <section aria-labelledby="community-watchlist-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-gray-100" id="community-watchlist-title">
            {t('research.forum.hubWatchlistTitle')}
          </h2>
          <Link
            className="inline-flex min-h-11 items-center text-sm text-teal-300 hover:text-teal-200"
            href="/watchlist"
            prefetch={false}
          >
            {t('research.forum.hubWatchlistLink')}
          </Link>
        </div>

        {watchlist.unavailable ? (
          <EmptyState
            className="mt-3 px-5 py-6"
            icon={MessagesSquare}
            title={t('research.forum.hubWatchlistUnavailable')}
          />
        ) : cards.length === 0 ? (
          <EmptyState
            action={(
              <Link
                className="inline-flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700"
                href="/screener"
                prefetch={false}
              >
                {t('nav.screener')}
              </Link>
            )}
            className="mt-3 px-5 py-6"
            icon={MessagesSquare}
            title={t('research.forum.hubWatchlistEmpty')}
          />
        ) : (
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {cards.map((card) => (
              <li key={card.ticker}>
                <Link
                  className="flex h-full flex-col rounded-xl border border-gray-800 bg-surface-1 p-4 transition-colors hover:border-teal-500/40 hover:bg-surface-2/60"
                  href={`/research/${encodeURIComponent(card.ticker)}/foro`}
                  prefetch={false}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="text-base font-semibold text-gray-100">{card.ticker}</span>
                    <MessageCircle aria-hidden className="size-4 shrink-0 text-teal-300" />
                  </span>
                  {card.unavailable ? (
                    <span className="mt-2 text-sm text-gray-400">
                      {t('research.forum.hubForumUnavailable')}
                    </span>
                  ) : card.latest ? (
                    <>
                      <span className="mt-2 text-sm text-gray-400">
                        <span className="font-medium text-teal-300">@{card.latest.author}</span>
                        {' · '}
                        <time dateTime={card.latest.created_at}>
                          {fmt.formatUserDateTime(card.latest.created_at)}
                        </time>
                      </span>
                      <span className="mt-1 line-clamp-3 text-base leading-6 text-gray-100 [overflow-wrap:anywhere]">
                        {card.latest.body}
                      </span>
                      {card.latest.replies > 0 && (
                        <span className="mt-2 text-sm text-gray-400">
                          {t('research.forum.showReplies', { count: card.latest.replies })}
                        </span>
                      )}
                    </>
                  ) : (
                    <span className="mt-2 text-sm text-gray-400">
                      {t('research.forum.hubNoPosts')}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="community-rules-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 className="text-base font-semibold text-gray-100" id="community-rules-title">
          {t('research.forum.hubRulesTitle')}
        </h2>
        <p className="mt-2 text-sm leading-6 text-gray-300">{t('research.forum.hubRules')}</p>
      </section>
    </main>
  );
}
