import type { Metadata } from 'next';
import Link from 'next/link';

import { InvestorProfileActions } from '@/components/research/InvestorProfilePanel';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { PageHeader } from '@/components/ui/page-header';
import { getInvestorProfile } from '@/lib/actions/investor-profile.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getFormat, getT } from '@/lib/i18n/server';

export const dynamic = 'force-dynamic';

/**
 * Perfil inversor opt-in: tesis publicadas y cartera pública (solo
 * símbolos y pesos) enlazados, con seguir y copiar sin órdenes. Sin
 * opt-in del titular el backend responde 404 y aquí se muestra como no
 * disponible, igual que un perfil inexistente.
 */

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return {
    title: t('research.investorProfile.title'),
    robots: { index: false, follow: false },
  };
}

export default async function InvestorProfilePage({
  params,
}: {
  params: Promise<{ username: string }>;
}) {
  await requireAuthenticatedUser();
  const { username } = await params;
  const [t, fmt, result] = await Promise.all([
    getT(), getFormat(), getInvestorProfile(username),
  ]);

  if (!result.ok) {
    const unavailable = result.status !== 404;
    const message = result.status === 401
      ? t('ui.thesisCommunity.signIn')
      : unavailable ? t('research.investorProfile.unavailable') : t('research.investorProfile.notFound');
    return (
      <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-4">
        <PageHeader title={t('research.investorProfile.title')} />
        <p className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-3 text-sm text-gray-400" role="status">
          {message}
        </p>
        {unavailable && (
          <ResearchRetryButton
            label={t('common.actions.retry')}
            className="min-h-11 self-start rounded-lg border border-gray-700 px-4 text-sm font-medium text-gray-100 hover:border-teal-500/40 disabled:opacity-50"
          />
        )}
        <Link
          href="/comunidad" prefetch={false}
          className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
        >
          {t('nav.items.comunidad')}
        </Link>
      </main>
    );
  }

  const profile = result.data;
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-4 sm:gap-6">
      <PageHeader
        title={`@${profile.username}`}
        description={profile.bio || undefined}
      />
      <p className="text-sm text-gray-400 [overflow-wrap:anywhere]">
        {t('research.investorProfile.followers', {
          count: fmt.formatNumber(profile.followers),
        })}
        {' · '}
        {t('research.investorProfile.followingCount', {
          count: fmt.formatNumber(profile.following_count),
        })}
        {' · '}
        {t('research.investorProfile.updated', {
          date: fmt.formatUserDateTime(profile.updated_at),
        })}
      </p>

      {!profile.mine && (
        <InvestorProfileActions
          username={profile.username}
          initialFollowing={profile.following}
          canCopy={Boolean(profile.portfolio?.items.length)}
        />
      )}

      <section aria-labelledby="investor-portfolio-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 id="investor-portfolio-title" className="text-base font-semibold text-gray-100">
          {t('research.investorProfile.portfolioTitle')}
        </h2>
        {profile.portfolio === null ? (
          <p className="mt-2 text-sm text-gray-400">
            {t('research.investorProfile.portfolioPrivate')}
          </p>
        ) : profile.portfolio.items.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {profile.portfolio.weights_unavailable_reason === 'mixed_valuation_bases'
              ? t('research.investorProfile.portfolioMixedBases')
              : t('research.investorProfile.portfolioEmpty')}
          </p>
        ) : (
          <>
            <ul className="mt-3 grid gap-2 sm:grid-cols-2">
              {profile.portfolio.items.map((item) => (
                <li key={item.symbol}>
                  <Link
                    href={`/research/${encodeURIComponent(item.symbol)}`}
                    prefetch={false}
                    className="flex min-h-11 items-center justify-between gap-2 rounded-lg border border-gray-800 px-4 py-2 hover:border-teal-500/40"
                  >
                    <span className="min-w-0 text-sm text-gray-300 [overflow-wrap:anywhere]">
                      <span className="font-semibold text-gray-100">{item.symbol}</span>
                      {item.company ? ` · ${item.company}` : ''}
                    </span>
                    <span className="shrink-0 text-sm font-medium text-teal-300">
                      {item.weight_pct !== null && item.weight_pct !== undefined
                        ? t('research.investorProfile.weight', {
                          weight: fmt.formatNumber(item.weight_pct, {
                            maximumFractionDigits: 1,
                          }),
                        })
                        : ''}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-sm text-gray-400">
              {t('research.investorProfile.portfolioNote')}
            </p>
          </>
        )}
      </section>

      <section aria-labelledby="investor-theses-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 id="investor-theses-title" className="text-base font-semibold text-gray-100">
          {t('research.investorProfile.thesesTitle')}
        </h2>
        {profile.theses.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {t('research.investorProfile.thesesEmpty')}
          </p>
        ) : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {profile.theses.map((thesis) => (
              <li key={thesis.ticker} className="flex flex-wrap items-center justify-between gap-x-3 rounded-lg border border-gray-800 px-4 py-2">
                {/* El perfil expone metadatos de la edición, no una URL para leerla. */}
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-gray-100 [overflow-wrap:anywhere]">
                    {t('research.investorProfile.thesisVersion', {
                      ticker: thesis.ticker, version: thesis.version,
                    })}
                    {thesis.company ? ` · ${thesis.company}` : ''}
                  </p>
                  <time className="text-sm text-gray-400" dateTime={thesis.updated_at}>
                    {fmt.formatUserDateTime(thesis.updated_at)}
                  </time>
                </div>
                <Link
                  href={`/research/${encodeURIComponent(thesis.ticker)}`}
                  prefetch={false}
                  className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                >
                  {t('research.forum.hubOpenCompany')}<span className="sr-only"> {thesis.ticker}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {profile.lists.length > 0 && (
        <section aria-labelledby="investor-lists-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
          <h2 id="investor-lists-title" className="text-base font-semibold text-gray-100">
            {t('research.investorProfile.listsTitle')}
          </h2>
          <ul className="mt-3 grid gap-3">
            {profile.lists.map((list) => (
              <li key={list.id} className="rounded-lg border border-gray-800 px-4 py-3">
                <span className="text-base font-semibold text-gray-100 [overflow-wrap:anywhere]">{list.title}</span>
                {list.description && (
                  <p className="mt-1 text-sm text-gray-400 [overflow-wrap:anywhere]">{list.description}</p>
                )}
                <p className="mt-2 text-sm text-gray-300 [overflow-wrap:anywhere]">
                  {list.items.slice(0, 8).map((item) => item.weight_pct !== null
                    && item.weight_pct !== undefined
                    ? `${item.symbol} ${t('research.investorProfile.weight', {
                      weight: fmt.formatNumber(item.weight_pct, {
                        maximumFractionDigits: 1,
                      }),
                    })}`
                    : item.symbol).join(' · ')}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
