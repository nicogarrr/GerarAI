import type { Metadata } from 'next';
import Link from 'next/link';

import { InvestorProfileActions } from '@/components/research/InvestorProfilePanel';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { PageHeader } from '@/components/ui/page-header';
import { InfoTip } from '@/components/ui/info-tip';
import { getInvestorProfile } from '@/lib/actions/investor-profile.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getFormat, getT } from '@/lib/i18n/server';
import { isCommunityDemoAuthor, isCommunityDemoTitle } from '@/lib/research/community-demo';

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
  const portfolioEmpty = profile.portfolio === null || profile.portfolio.items.length === 0;
  const portfolioEmptyText = profile.portfolio === null
    ? t('research.investorProfile.portfolioPrivate')
    : profile.portfolio.weights_unavailable_reason === 'mixed_valuation_bases'
      ? t('research.investorProfile.portfolioMixedBases')
      : t('research.investorProfile.portfolioEmpty');
  const thesesEmpty = profile.theses.length === 0;
  // Cartera y tesis vacías a la vez: una fila compacta con el siguiente
  // paso, no dos tarjetas grandes diciendo «nada» (en tu propio perfil,
  // además, sin forma de llegar a compartir o subir desde aquí).
  const bothEmpty = portfolioEmpty && thesesEmpty && profile.lists.length === 0;
  const emptyCta = 'inline-flex min-h-11 shrink-0 items-center justify-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200';
  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-4 sm:gap-6">
      <PageHeader
        title={`@${profile.username}`}
        description={profile.bio || undefined}
      />
      {isCommunityDemoAuthor(profile.username) ? (
        <p
          className="rounded-lg border border-teal-500/30 bg-teal-500/5 px-3 py-2 text-sm text-gray-300"
          data-testid="community-demo-notice"
          role="status"
        >
          {t('research.communityTheses.demoNotice')}
        </p>
      ) : null}
      {/* Sin contadores a cero («0 seguidores · Sigue a 0» en cada
          perfil nuevo era ruido, como en las tarjetas de tesis). */}
      <p className="text-sm text-gray-400 [overflow-wrap:anywhere]">
        {[
          profile.followers > 0 ? t('research.investorProfile.followers', {
            count: fmt.formatNumber(profile.followers),
          }) : null,
          profile.following_count > 0 ? t('research.investorProfile.followingCount', {
            count: fmt.formatNumber(profile.following_count),
          }) : null,
          t('research.investorProfile.updated', {
            date: fmt.formatUserDateTime(profile.updated_at),
          }),
        ].filter(Boolean).join(' · ')}
      </p>

      {!profile.mine && (
        <InvestorProfileActions
          username={profile.username}
          initialFollowing={profile.following}
          canCopy={Boolean(profile.portfolio?.items.length)}
        />
      )}

      {bothEmpty ? (
        <section
          aria-label={t('research.investorProfile.portfolioTitle')}
          className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-gray-800 bg-surface-1 px-4 py-3"
          data-testid="investor-profile-both-empty"
        >
          <p className="min-w-0 flex-1 text-sm text-gray-400 [overflow-wrap:anywhere]">
            <span>{portfolioEmptyText}</span>{' '}
            <span>{t('research.investorProfile.thesesEmpty')}</span>
          </p>
          {profile.mine ? (
            <Link className={emptyCta} href="/settings/perfil#perfil-inversor" prefetch={false}>
              {t('research.investorProfile.shareCta')}
            </Link>
          ) : (
            <Link className={emptyCta} href="/comunidad" prefetch={false}>
              {t('nav.items.comunidad')}
            </Link>
          )}
        </section>
      ) : (
      <>
      <section aria-labelledby="investor-portfolio-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 id="investor-portfolio-title" className="flex items-center gap-1 text-base font-semibold text-gray-100">
          {t('research.investorProfile.portfolioTitle')}
          {profile.portfolio && profile.portfolio.items.length > 0 ? (
            <InfoTip label={t('research.investorProfile.portfolioTitle')}>
              <p>{t('research.investorProfile.portfolioNote')}</p>
            </InfoTip>
          ) : null}
        </h2>
        {!profile.portfolio || profile.portfolio.items.length === 0 ? (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <p className="min-w-0 flex-1 text-sm text-gray-400">
              {portfolioEmptyText}
            </p>
            {profile.mine ? (
              <Link className={emptyCta} href="/settings/perfil#perfil-inversor" prefetch={false}>
                {t('research.investorProfile.shareCta')}
              </Link>
            ) : null}
          </div>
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
            {profile.portfolio.truncated ? (
              <p className="mt-3 text-sm text-gray-400 [overflow-wrap:anywhere]" role="status">
                {t('research.investorProfile.portfolioTruncated', {
                  shown: fmt.formatNumber(profile.portfolio.items.length),
                  total: fmt.formatNumber(profile.portfolio.items_total ?? profile.portfolio.items.length),
                })}
              </p>
            ) : null}
          </>
        )}
      </section>

      <section aria-labelledby="investor-theses-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 id="investor-theses-title" className="text-base font-semibold text-gray-100">
          {t('research.investorProfile.thesesTitle')}
        </h2>
        {thesesEmpty ? (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <p className="min-w-0 flex-1 text-sm text-gray-400">
              {t('research.investorProfile.thesesEmpty')}
            </p>
            {profile.mine ? (
              <Link className={emptyCta} href="/comunidad#community-theses-upload" prefetch={false}>
                {t('research.communityTheses.upload')}
              </Link>
            ) : null}
          </div>
        ) : (
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">
            {profile.theses.map((thesis) => (
              <li key={thesis.publication_id ?? thesis.ticker} className="flex flex-wrap items-center justify-between gap-x-3 rounded-lg border border-gray-800 px-4 py-2">
                {/* Subida a Comunidad: título y lectura en el feed.
                    Generada: metadatos de la edición y ficha. */}
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-gray-100 [overflow-wrap:anywhere]">
                    {thesis.title ?? (thesis.ticker ? t('research.investorProfile.thesisVersion', {
                      ticker: thesis.ticker, version: thesis.version,
                    }) : '')}
                    {thesis.title && thesis.ticker ? ` · ${thesis.ticker}` : ''}
                    {thesis.company ? ` · ${thesis.company}` : ''}
                    {isCommunityDemoTitle(thesis.title) ? <> {' '}<span className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300" data-testid="community-demo-badge">{t('research.communityTheses.demoBadge')}</span></> : null}
                  </p>
                  <time className="text-sm text-gray-400" dateTime={thesis.updated_at}>
                    {fmt.formatUserDateTime(thesis.updated_at)}
                  </time>
                </div>
                {thesis.publication_id ? (
                  <Link
                    href={`/comunidad?leer=${thesis.publication_id}#community-thesis-${thesis.publication_id}`}
                    prefetch={false}
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                  >
                    {t('research.fichaReadFullThesis')}
                    <span className="sr-only"> {thesis.title}</span>
                  </Link>
                ) : thesis.ticker ? (
                  <Link
                    href={`/research/${encodeURIComponent(thesis.ticker)}`}
                    prefetch={false}
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                  >
                    {t('research.forum.hubOpenCompany')}<span className="sr-only"> {thesis.ticker}</span>
                  </Link>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
      </>
      )}

      {profile.lists.length > 0 && (
        <section aria-labelledby="investor-lists-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
          <h2 id="investor-lists-title" className="text-base font-semibold text-gray-100">
            {t('research.investorProfile.listsTitle')}
          </h2>
          <ul className="mt-3 grid gap-3">
            {profile.lists.map((list) => (
              <li key={list.id} className="rounded-lg border border-gray-800 px-4 py-3">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-base font-semibold text-gray-100 [overflow-wrap:anywhere]">{list.title}</span>
                  {isCommunityDemoTitle(list.title) || isCommunityDemoTitle(list.description) ? <span className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300" data-testid="community-demo-badge">{t('research.communityTheses.demoBadge')}</span> : null}
                </span>
                {list.description && (
                  <p className="mt-1 text-sm text-gray-400 [overflow-wrap:anywhere]">{list.description}</p>
                )}
                <p className="mt-2 text-sm text-gray-300 [overflow-wrap:anywhere]">
                  {/* Ocho a la vista, pero con el total declarado: sin
                      él una lista de 40 parecía de 8 (el backend ya
                      manda items_total y aquí se descartaba). */}
                  {list.items.slice(0, 8).map((item) => item.weight_pct !== null
                    && item.weight_pct !== undefined
                    ? `${item.symbol} ${t('research.investorProfile.weight', {
                      weight: fmt.formatNumber(item.weight_pct, {
                        maximumFractionDigits: 1,
                      }),
                    })}`
                    : item.symbol).join(' · ')}
                  {Math.max(list.items_total ?? list.items.length, list.items.length) > 8 ? (
                    <span className="text-gray-400">
                      {' · '}{t('research.investorProfile.listItemsShown', {
                        shown: fmt.formatNumber(Math.min(8, list.items.length)),
                        total: fmt.formatNumber(Math.max(list.items_total ?? list.items.length, list.items.length)),
                      })}
                    </span>
                  ) : null}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}
