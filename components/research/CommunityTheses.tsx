import { Suspense } from 'react';
import Link from 'next/link';

import { FileUploadInputLazy } from '@/components/forms/FileUploadInputLazy';
import { CommunityThesisCorrectionsForm } from '@/components/research/CommunityThesisCorrectionsForm';
import { CommunityThesisVisibilityFields } from '@/components/research/CommunityThesisVisibilityFields';
import { CommunityCommentReport } from '@/components/research/CommunityCommentReport';
import { MutationForm } from '@/components/forms/MutationForm';
import {
  adoptCommunityThesis,
  commentCommunityThesis,
  deleteCommunityThesisComment,
  forkCommunityThesis,
  getCommunityNotifications,
  getCommunityThesisComments,
  toggleCommunityAuthorFollow,
  toggleCommunityThesisLike,
  getCommunityTheses,
  getCommunityThesisDetail,
  syncCommunityThesis,
  unadoptCommunityThesis,
  uploadCommunityThesisVersion,
  updateCommunityThesisVisibility,
  uploadCommunityThesis,
  type CommunityNotification,
  type CommunityThesis,
} from '@/lib/actions/community-theses.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { investorProfileHref } from '@/lib/research/investor-profile-href';
import { communityPublicAlias } from '@/lib/research/community-public-alias';
import { isCommunityDemoAuthor, isCommunityDemoTitle } from '@/lib/research/community-demo';

const INPUT = 'h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm';
const BUTTON = 'inline-flex min-h-11 items-center justify-center rounded-lg border border-teal-500/40 px-3 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200';
const QUIET = 'inline-flex min-h-11 items-center justify-center rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:text-gray-100';

/**
 * Notificaciones de tesis en su propio Suspense: si esta lectura tarda o
 * falla, el feed ya esta pintado y aqui no se pinta nada (como antes con
 * notifications null), sin esqueleto que empuje la lista.
 */
async function CommunityThesisNotifications({ query }: { query: string }) {
  const [t, notifications] = await Promise.all([getT(), getCommunityNotifications()]);
  if (!notifications || notifications.items.length === 0) return null;
  const notificationText = (item: CommunityNotification) => {
    const actor = communityPublicAlias(item.actor);
    const title = item.publication_title;
    switch (item.kind) {
      case 'comment': return actor
        ? t('research.communityTheses.notificationComment', { actor, title })
        : t('research.communityTheses.notificationCommentWithoutActor', { title });
      case 'fork': return actor
        ? t('research.communityTheses.notificationFork', { actor, title })
        : t('research.communityTheses.notificationForkWithoutActor', { title });
      case 'correction': return t('research.communityTheses.notificationCorrection', { title });
      default: return actor
        ? t('research.communityTheses.notificationLike', { actor, title })
        : t('research.communityTheses.notificationLikeWithoutActor', { title });
    }
  };
  return (
    <div className="mt-4 rounded-xl border border-gray-800 bg-surface-2/40 p-4">
      <h3 className="flex items-center gap-1 text-sm font-semibold text-gray-100">
        {t('research.communityTheses.notificationsTitle')}
        {/* Canales de aviso en la (i): en línea era un párrafo
            explicativo bajo cada bandeja con actividad. */}
        <InfoTip label={t('research.communityTheses.notificationsTitle')}>
          <p>{t('research.communityTheses.notificationsChannels')}</p>
        </InfoTip>
      </h3>
      {/* Diez a la vista y el resto a un toque, declarado: antes
          el aviso 11 en adelante desaparecía sin decirlo. */}
      <ul className="mt-2 grid gap-1 text-sm text-gray-300">
        {notifications.items.slice(0, 10).map((item, index) => (
          <li className="min-w-0 [overflow-wrap:anywhere]" key={`${item.kind}-${item.publication_id}-${item.created_at ?? index}`}>
            {/* El aviso lleva a su destino: un comentario, a la
                conversación; un me gusta o una copia, a la tarjeta de
                la tesis. Sin enlace era un callejón sin salida: había
                que buscar la tesis a mano en el listado. */}
            <Link
              className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200 [overflow-wrap:anywhere]"
              data-testid="community-thesis-notification-link"
              href={`/comunidad?${query ? `tesis=${encodeURIComponent(query)}&` : ''}leer=${item.publication_id}#${item.kind === 'comment' ? `community-thesis-comments-${item.publication_id}` : `community-thesis-${item.publication_id}`}`}
            >
              <span>
                {notificationText(item)}
                {item.excerpt ? <span className="text-gray-400"> — {item.excerpt}</span> : null}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {notifications.items.length > 10 ? (
        <details className="mt-1">
          <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
            {t('research.communityTheses.notificationsMore', { count: notifications.items.length - 10 })}
          </summary>
          <ul className="grid gap-1 text-sm text-gray-300">
            {notifications.items.slice(10).map((item, index) => (
          <li className="min-w-0 [overflow-wrap:anywhere]" key={`${item.kind}-${item.publication_id}-${item.created_at ?? index}`}>
            {/* El aviso lleva a su destino: un comentario, a la
                conversación; un me gusta o una copia, a la tarjeta de
                la tesis. Sin enlace era un callejón sin salida: había
                que buscar la tesis a mano en el listado. */}
            <Link
              className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200 [overflow-wrap:anywhere]"
              data-testid="community-thesis-notification-link"
              href={`/comunidad?${query ? `tesis=${encodeURIComponent(query)}&` : ''}leer=${item.publication_id}#${item.kind === 'comment' ? `community-thesis-comments-${item.publication_id}` : `community-thesis-${item.publication_id}`}`}
            >
              <span>
                {notificationText(item)}
                {item.excerpt ? <span className="text-gray-400"> — {item.excerpt}</span> : null}
              </span>
            </Link>
          </li>
        ))}
          </ul>
        </details>
      ) : null}
      {notifications.hasMore ? (
        <p className="mt-1 text-sm text-gray-400" role="status">
          {t('research.communityTheses.notificationsTruncated', { shown: notifications.items.length })}
        </p>
      ) : null}
    </div>
  );
}

/**
 * Tesis de la comunidad: sube la tuya en cualquier formato de la biblioteca,
 * elige privada/pública/de pago (preparado, sin cobrar) y adopta tesis
 * ajenas en tu Cerebro personal, con sus actualizaciones y correcciones
 * citadas al sincronizar.
 */
export async function CommunityTheses(
  { query = '', selectedId, offset = 0, commentOffset = 0 }: {
    query?: string; selectedId?: number; offset?: number; commentOffset?: number;
  },
) {
  // Las notificaciones no bloquean el feed: son un complemento y entran
  // en su propio Suspense (CommunityThesisNotifications). Antes el
  // esqueleto de tesis esperaba a la mas lenta de las cuatro lecturas.
  const [t, fmt, feedPage, detail, commentPage] = await Promise.all([
    getT(), getFormat(), getCommunityTheses(query, offset),
    selectedId ? getCommunityThesisDetail(selectedId) : null,
    // Una sola conversación, nunca una petición por cada tarjeta del listado.
    selectedId ? getCommunityThesisComments(selectedId, commentOffset) : null,
  ]);
  const theses = feedPage?.items ?? null;
  const comments = commentPage?.items ?? null;
  const feedHref = (nextOffset: number) => {
    const params = new URLSearchParams();
    if (query) params.set('tesis', query);
    if (nextOffset > 0) params.set('tesisOffset', String(nextOffset));
    const suffix = params.size ? `?${params}` : '';
    return `/comunidad${suffix}#community-theses-title`;
  };
  const commentsHref = (nextOffset: number) => {
    const params = new URLSearchParams();
    if (query) params.set('tesis', query);
    if (offset > 0) params.set('tesisOffset', String(offset));
    if (selectedId) params.set('leer', String(selectedId));
    if (nextOffset > 0) params.set('comentariosOffset', String(nextOffset));
    return `/comunidad?${params}#community-thesis-comments-${selectedId}`;
  };

  // «leer» puede venir de un enlace directo, de otra página o de una
  // búsqueda anterior. El detalle manda también en versión y permisos.
  const selected = detail?.id === selectedId ? detail : null;
  const rows = [...(theses ?? [])];
  if (selected) {
    const index = rows.findIndex((thesis) => thesis.id === selected.id);
    if (index < 0) rows.unshift(selected);
    else rows[index] = selected;
  }
  const price = (thesis: CommunityThesis) =>
    thesis.price_cents != null
      ? fmt.formatMoney(thesis.price_cents / 100, thesis.currency || 'EUR', {
        minimumFractionDigits: 2, maximumFractionDigits: 2,
      })
      : null;
  const per = (value: number) => fmt.formatNumber(value, {
    minimumFractionDigits: 1, maximumFractionDigits: 4,
  });
  // Seed demo y contenido E2E etiquetados con el mismo predicado del
  // motor: se ven para probar la comunidad, nunca como actividad real.
  const isDemoThesis = (thesis: CommunityThesis) =>
    isCommunityDemoAuthor(thesis.author) || isCommunityDemoTitle(thesis.title);
  const hasDemo = rows.some(isDemoThesis);
  const demoBadge = (
    <span
      className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300"
      data-testid="community-demo-badge"
    >
      {t('research.communityTheses.demoBadge')}
    </span>
  );

  const readingView = selected && selected.can_read_full ? (
    <article className="mt-3 rounded-lg border border-gray-800 bg-surface-1/60 p-4">
      {selected.corrections.length > 0 ? (
        <div className="mb-4 rounded-lg border border-gray-700/60 p-3">
          <h4 className="text-sm font-semibold text-gray-200">
            {t('research.communityTheses.corrections', { count: selected.corrections.length })}
          </h4>
          <ul className="mt-2 grid gap-3 text-sm text-gray-300">
            {selected.corrections.map((correction) => {
              const url = correction.citation.news_url;
              const safeUrl = url && /^https?:\/\//i.test(url) ? url : null;
              return (
                <li key={correction.id}>
                  <p className="[overflow-wrap:anywhere]">{correction.correction}</p>
                  {correction.claim_excerpt ? (
                    <blockquote className="mt-1 border-l-2 border-gray-700 pl-3 text-gray-400 [overflow-wrap:anywhere]">
                      {correction.claim_excerpt}
                    </blockquote>
                  ) : null}
                  <p className="mt-1 text-gray-400 [overflow-wrap:anywhere]">
                    {correction.citation.news_title ? (
                      safeUrl ? (
                        <a className="inline-flex min-h-11 items-center text-teal-300 underline [overflow-wrap:anywhere]" href={safeUrl} rel="noreferrer" target="_blank">
                          {correction.citation.news_title}
                        </a>
                      ) : correction.citation.news_title
                    ) : null}
                    {correction.citation.news_source ? ` · ${correction.citation.news_source}` : ''}
                    {correction.citation.news_date ? ` · ${fmt.formatMarketDate(correction.citation.news_date)}` : ''}
                    {correction.citation.actual_per != null
                      ? ` · PER ${correction.citation.claimed_per != null ? `${per(correction.citation.claimed_per)} → ` : ''}${per(correction.citation.actual_per)}`
                      : ''}
                    {correction.citation.updated_at ? ` · ${fmt.formatUserDate(correction.citation.updated_at)}` : ''}
                    {correction.citation.page_number ? ` · p. ${correction.citation.page_number}` : ''}
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
      <div className="grid gap-3 text-sm leading-6 text-gray-200">
        {selected.chunks.map((chunk) => (
          <div key={chunk.chunk_index}>
            {chunk.section_title ? (
              <h4 className="font-semibold text-gray-100 [overflow-wrap:anywhere]">{chunk.section_title}</h4>
            ) : null}
            <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{chunk.content}</p>
            {chunk.page_number ? (
              <p className="text-sm text-gray-400">p. {chunk.page_number}</p>
            ) : null}
          </div>
        ))}
      </div>
    </article>
  ) : null;

  return (
    <section aria-labelledby="community-theses-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
      <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100" id="community-theses-title">
        {t('research.communityTheses.title')}
        <InfoTip label={t('research.communityTheses.title')}><p>{t('research.communityTheses.description')}</p></InfoTip>
      </h2>

      {hasDemo ? (
        <p
          className="mt-3 rounded-lg border border-teal-500/30 bg-teal-500/5 px-3 py-2 text-sm text-gray-300"
          data-testid="community-demo-notice"
          role="status"
        >
          {t('research.communityTheses.demoNotice')}
        </p>
      ) : null}

      {/* Sin tesis (o sin lectura) no hay nada que buscar: el buscador
          era una fila de ruido sobre el vacío en la primera pantalla
          móvil. Con búsqueda activa se queda, para poder limpiarla. */}
      {(query.trim() || (theses !== null && theses.length > 0)) ? (
      <form action="/comunidad#community-theses-title" className="mt-3 flex flex-wrap gap-2" method="get">
        <label className="sr-only" htmlFor="community-theses-search">
          {t('research.documentsList.searchAria')}
        </label>
        <input
          className="h-11 min-w-0 flex-1 rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none md:text-sm"
          defaultValue={query}
          id="community-theses-search"
          maxLength={120}
          name="tesis"
          placeholder={t('research.documentsList.searchPlaceholder')}
          type="search"
        />
        <button className={QUIET} type="submit">{t('common.actions.search')}</button>
      </form>
      ) : null}

      <Suspense fallback={null}>
        <CommunityThesisNotifications query={query} />
      </Suspense>

      {/* Alta plegada (mismo patron que SharedListsPanel): abierta era
          media pantalla movil antes de ver una sola tesis, y en Simple
          siete campos con jerga (visibilidad, precio) tapaban la lista. */}
      <details className="mt-4 scroll-mt-32 rounded-xl border border-gray-800 bg-surface-2/40 px-4 py-2" data-testid="community-theses-upload-details" id="community-theses-upload">
        <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
          {t('research.communityTheses.upload')}
        </summary>
      <MutationForm
        action={uploadCommunityThesis}
        className="grid grid-cols-1 gap-3 pb-2 pt-1 sm:grid-cols-2"
        resetOnSuccess
        successMessage={t('research.communityTheses.uploaded')}
      >
        <div className="grid min-w-0 gap-1 text-sm text-gray-300 sm:col-span-2">
          <label htmlFor="community-thesis-create-file">{t('research.communityTheses.fileLabel')}</label>
          <FileUploadInputLazy
            id="community-thesis-create-file"
            accept=".pdf,.docx,.epub,.txt,.md,.markdown,.html,.htm,.xlsx,.csv,.tsv,.png,.jpg,.jpeg,.webp"
            className="w-full"
            name="file"
            required
          />
        </div>
        <label className="grid gap-1 text-sm text-gray-300">
          {t('research.communityTheses.titleLabel')}
          <input autoComplete="off" className={INPUT} maxLength={400} minLength={2} name="title" required />
        </label>
        <label className="grid gap-1 text-sm text-gray-300">
          {t('research.communityTheses.tickerLabel')}
          <input autoCapitalize="characters" autoComplete="off" className={`${INPUT} uppercase`} maxLength={16} name="ticker" pattern="\^?[A-Za-z0-9]{1,6}([.\-][A-Za-z0-9]{1,4}){0,2}(=[A-Za-z])?" placeholder="AAPL" spellCheck={false} title="AAPL, SAN.MC" />
        </label>
        <label className="grid gap-1 text-sm text-gray-300 sm:col-span-2">
          {t('research.communityTheses.summaryLabel')}
          <textarea className="min-h-[72px] w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 py-2 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none md:text-sm" maxLength={2000} name="summary" />
        </label>
        {/* Precio solo en «de pago» y confirmación solo al compartir:
            en privada no se pide ninguno de los dos. */}
        <CommunityThesisVisibilityFields />
        <button className={`${BUTTON} sm:col-span-2 sm:w-fit`} type="submit">
          {t('research.communityTheses.upload')}
        </button>
      </MutationForm>
      </details>

      {theses === null ? (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <p className="min-w-0 text-sm text-gray-400" role="status">
            {t('research.communityTheses.unavailable')}
          </p>
          <ResearchRetryButton className={QUIET} label={t('common.actions.retry')} />
        </div>
      ) : selectedId && !selected ? (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <p className="min-w-0 text-sm text-gray-400" role="status">
            {t('ui.sectionError.generic')}
          </p>
          <Link className={QUIET} href="/comunidad#community-theses-title">
            {t('common.actions.back')}
          </Link>
        </div>
      ) : !theses.length && offset === 0 && query.trim() ? (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <p className="min-w-0 text-sm text-gray-400 [overflow-wrap:anywhere]" role="status">
            {t('common.states.noResults')}: «{query.trim()}»
          </p>
          <Link className={QUIET} href="/comunidad#community-theses-title">
            {t('common.actions.back')}
          </Link>
        </div>
      ) : !rows.length && offset === 0 ? (
        /* Vacio en una linea: el alta ya va plegada justo encima y
           Screener tiene su salida en la seccion tranquila; el hint y
           los dos botones repetian ambas acciones. */
        <p className="mt-4 text-sm text-gray-400" data-testid="community-theses-empty" role="status">
          {t('research.communityTheses.empty')}
        </p>
      ) : null}

      {rows.length ? (
        <ul className="mt-4 grid grid-cols-1 gap-3">
          {rows.map((thesis) => (
            <li
              className="min-w-0 scroll-mt-32 rounded-xl border border-gray-800 bg-surface-2/40 p-4 [overflow-wrap:anywhere]"
              id={`community-thesis-${thesis.id}`}
              key={thesis.id}
              tabIndex={-1}
            >
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <h3 className="min-w-0 text-base font-semibold text-gray-100 [overflow-wrap:anywhere]">{thesis.title}</h3>
                {isDemoThesis(thesis) ? demoBadge : null}
                {thesis.ticker ? (
                  <Link
                    aria-label={t('research.communityTheses.debateTicker', { ticker: thesis.ticker })}
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                    href={`/research/${encodeURIComponent(thesis.ticker)}/foro`}
                    prefetch={false}
                  >
                    {thesis.ticker}
                  </Link>
                ) : null}
                <span className="text-sm text-gray-400 [overflow-wrap:anywhere]">
                  {thesis.mine
                    ? t('research.communityTheses.mine')
                    : thesis.author
                      ? thesis.author_profile_public
                        ? (
                          <Link
                            aria-label={t('research.communityTheses.viewAuthorProfile', { author: thesis.author })}
                            className="inline-flex min-h-11 items-center font-medium text-teal-300 hover:text-teal-200"
                            href={investorProfileHref(thesis.author)}
                            prefetch={false}
                          >
                            @{thesis.author}
                          </Link>
                        )
                        : <span className="font-medium text-gray-300">@{thesis.author}</span>
                      : ''}
                  {' · '}
                  {thesis.visibility === 'paid'
                    ? `${t('research.communityTheses.paid')} ${price(thesis) ?? ''}`
                    : thesis.visibility === 'public'
                      ? t('research.communityTheses.public')
                      : t('research.communityTheses.private')}
                  {' · v'}{thesis.version}
                </span>
              </div>
              {thesis.summary ? <p className="mt-1 text-sm text-gray-400 [overflow-wrap:anywhere]">{thesis.summary}</p> : null}
              {thesis.forked_from_author ? (
                <p className="mt-1 text-sm text-gray-400">
                  {t('research.communityTheses.forkedFrom', { author: thesis.forked_from_author })}
                </p>
              ) : null}
              {/* Sin contadores a cero: «0 me gusta · 0 comentario(s) ·
                  0 copia(s)» en cada tarjeta era ruido, sobre todo con
                  la comunidad aún vacía. */}
              {((thesis.like_count ?? 0) > 0 || (thesis.comment_count ?? 0) > 0 || (thesis.fork_count ?? 0) > 0) ? (
                <p className="mt-1 text-sm text-gray-400">
                  {[
                    (thesis.like_count ?? 0) > 0 ? t('research.communityTheses.likes', { count: thesis.like_count ?? 0 }) : null,
                    (thesis.comment_count ?? 0) > 0 ? t('research.communityTheses.commentsCount', { count: thesis.comment_count ?? 0 }) : null,
                    (thesis.fork_count ?? 0) > 0 ? t('research.communityTheses.forks', { count: thesis.fork_count ?? 0 }) : null,
                  ].filter(Boolean).join(' · ')}
                </p>
              ) : null}
              {thesis.corrections_count > 0 ? (
                <p className="mt-1 text-sm text-gray-300">
                  {t('research.communityTheses.corrections', { count: thesis.corrections_count })}
                </p>
              ) : null}
              {thesis.update_available ? (
                <p className="mt-1 text-sm text-teal-300">{t('research.communityTheses.updateAvailable')}</p>
              ) : null}

              <div className="mt-3 flex flex-wrap gap-2">
                {!thesis.mine && thesis.author
                  && (thesis.author_profile_public || thesis.author_following) ? (
                  <MutationForm
                    action={toggleCommunityAuthorFollow.bind(
                      null, thesis.author, Boolean(thesis.author_following))}
                  >
                    <button
                      aria-label={t(
                        thesis.author_following
                          ? 'research.communityTheses.unfollowAuthor'
                          : 'research.communityTheses.followAuthor',
                        { author: thesis.author })}
                      aria-pressed={Boolean(thesis.author_following)}
                      className={thesis.author_following ? BUTTON : QUIET}
                      data-testid="community-author-follow"
                      type="submit"
                    >
                      {thesis.author_following
                        ? t('research.investorProfile.unfollow')
                        : t('research.investorProfile.follow')}
                    </button>
                  </MutationForm>
                ) : null}
                {!thesis.mine ? (
                  <MutationForm action={toggleCommunityThesisLike.bind(null, thesis.id)}>
                    <button aria-pressed={thesis.my_like} className={thesis.my_like ? BUTTON : QUIET} type="submit">
                      {thesis.my_like ? t('research.communityTheses.liked') : t('research.communityTheses.like')}
                    </button>
                  </MutationForm>
                ) : null}
                {!thesis.mine && thesis.can_read_full ? (
                  <MutationForm action={forkCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.forked')}>
                    <button className={QUIET} type="submit">{t('research.communityTheses.fork')}</button>
                  </MutationForm>
                ) : null}
                {!thesis.mine && !thesis.adopted && thesis.can_read_full ? (
                  <MutationForm action={adoptCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.adopted')}>
                    <button className={BUTTON} type="submit">{t('research.communityTheses.adopt')}</button>
                  </MutationForm>
                ) : null}
                {!thesis.mine && thesis.adopted ? (
                  <>
                    <MutationForm action={syncCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.synced')}>
                      <button className={BUTTON} type="submit">{t('research.communityTheses.sync')}</button>
                    </MutationForm>
                    <MutationForm action={unadoptCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.unadopted')}>
                      <button className={QUIET} type="submit">{t('research.communityTheses.unadopt')}</button>
                    </MutationForm>
                  </>
                ) : null}
                {/* De pago sin lectura: sin botón de compra que no compra
                    («Comprar (preparado)» solo devolvía «aún no se cobra»)
                    ni párrafo de aviso en cada tarjeta. El precio va en la
                    meta y el porqué, en la (i). */}
                {!thesis.mine && thesis.visibility === 'paid' && !thesis.can_read_full ? (
                  <InfoTip label={t('research.communityTheses.paid')}>
                    <p>{t('research.communityTheses.paidPrepared')}</p>
                  </InfoTip>
                ) : null}
                {thesis.can_read_full ? (
                  <CommunityThesisCorrectionsForm id={thesis.id} buttonClassName={QUIET} />
                ) : null}
                {!thesis.mine && thesis.can_read_full ? (
                  <InfoTip label={t('research.communityTheses.adopt')}>
                    <p>{t('research.communityTheses.adoptForkHelp')}</p>
                  </InfoTip>
                ) : null}
              </div>

              <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1">
                {thesis.can_read_full ? (
                  <Link
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                    href={`/comunidad?${query ? `tesis=${encodeURIComponent(query)}&` : ''}leer=${thesis.id}#community-thesis-${thesis.id}`}
                  >
                    {t('research.fichaReadFullThesis')}
                  </Link>
                ) : null}
                {selectedId !== thesis.id ? (
                  <Link
                    className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
                    data-testid="community-thesis-comment-link"
                    href={`/comunidad?${query ? `tesis=${encodeURIComponent(query)}&` : ''}leer=${thesis.id}#community-thesis-comments-${thesis.id}`}
                  >
                    {t('research.communityTheses.comment')}
                    {thesis.comment_count ? ` (${thesis.comment_count})` : ''}
                  </Link>
                ) : null}
              </p>

              {selected && selected.id === thesis.id ? readingView : null}

              {selected?.id === thesis.id ? (
              <div className="mt-4 scroll-mt-32 border-t border-gray-800 pt-3" id={`community-thesis-comments-${thesis.id}`}>
                <h4 className="text-sm font-semibold text-gray-200">
                  {t('research.communityTheses.comments')}
                </h4>
                {comments === null ? (
                  <p className="mt-2 text-sm text-gray-400" role="status">{t('ui.sectionError.generic')}</p>
                ) : comments.length ? (
                  <ul className="mt-2 grid gap-2">
                    {comments.map((comment) => (
                      <li className="flex min-w-0 flex-wrap items-baseline gap-x-2 text-sm" key={comment.id}>
                        {comment.author && (comment.author_profile_public ? (
                          <Link
                          aria-label={t('research.communityTheses.viewAuthorProfile', { author: comment.author })}
                          className="inline-flex min-h-11 min-w-0 items-center font-medium text-teal-300 hover:text-teal-200 [overflow-wrap:anywhere]"
                          href={investorProfileHref(comment.author)}
                          prefetch={false}
                        >
                          @{comment.author}
                        </Link>
                        ) : (
                          <span className="inline-flex min-h-11 min-w-0 items-center font-medium text-gray-300 [overflow-wrap:anywhere]">
                            @{comment.author}
                          </span>
                        ))}
                        {!comment.mine && comment.author
                          && (comment.author_profile_public || comment.author_following) ? (
                          <MutationForm
                            action={toggleCommunityAuthorFollow.bind(
                              null, comment.author, Boolean(comment.author_following))}
                          >
                            <button
                              aria-label={t(
                                comment.author_following
                                  ? 'research.communityTheses.unfollowAuthor'
                                  : 'research.communityTheses.followAuthor',
                                { author: comment.author })}
                              aria-pressed={Boolean(comment.author_following)}
                              className={comment.author_following ? BUTTON : QUIET}
                              data-testid="community-comment-author-follow"
                              type="submit"
                            >
                              {comment.author_following
                                ? t('research.investorProfile.unfollow')
                                : t('research.investorProfile.follow')}
                            </button>
                          </MutationForm>
                        ) : null}
                        <span className="min-w-0 text-gray-300 [overflow-wrap:anywhere]">{comment.body}</span>
                        {isCommunityDemoAuthor(comment.author) ? demoBadge : null}
                        {comment.mine === false && (
                          <CommunityCommentReport publicationId={thesis.id} commentId={comment.id} author={comment.author} />
                        )}
                        {comment.can_delete ? (
                          <MutationForm action={deleteCommunityThesisComment.bind(null, thesis.id, comment.id)}>
                            <button className="inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-100" type="submit">
                              {t('research.communityTheses.deleteComment')}
                            </button>
                          </MutationForm>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : null}
                {commentPage && (commentOffset > 0 || commentPage.hasMore) ? (
                  <nav aria-label={t('research.communityTheses.comments')} className="mt-2 flex flex-wrap items-center gap-2 text-sm text-gray-400">
                    <span>{comments?.length
                      ? t('knowledge.pagerRange', {
                        start: commentOffset + 1,
                        end: commentOffset + comments.length,
                        total: commentPage.total,
                      })
                      : t('knowledge.pagerRangeZero', { total: commentPage.total })}</span>
                    {commentOffset > 0 ? (
                      <Link className={QUIET} href={commentsHref(Math.max(0, commentOffset - 100))}>
                        {t('knowledge.pagerPrevious')}
                      </Link>
                    ) : null}
                    {commentPage.hasMore && commentPage.nextOffset !== null ? (
                      <Link className={QUIET} href={commentsHref(commentPage.nextOffset)}>
                        {t('knowledge.pagerNext')}
                      </Link>
                    ) : null}
                  </nav>
                ) : null}
                <MutationForm
                  action={commentCommunityThesis.bind(null, thesis.id)}
                  className="mt-2 flex flex-wrap items-start gap-2"
                  resetOnSuccess
                  successMessage={t('research.communityTheses.commented')}
                >
                  <label className="sr-only" htmlFor={`community-comment-${thesis.id}`}>
                    {t('research.communityTheses.comments')}
                  </label>
                  <textarea
                    className="min-h-11 min-w-0 flex-1 basis-64 rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 py-2 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none md:text-sm"
                    id={`community-comment-${thesis.id}`}
                    maxLength={2000}
                    name="body"
                    placeholder={t('research.communityTheses.commentPlaceholder')}
                    required
                    rows={2}
                  />
                  <button className={QUIET} type="submit">{t('research.communityTheses.comment')}</button>
                </MutationForm>
              </div>
              ) : null}

              {/* Gestión plegada: desplegada, cada tesis propia ocupaba
                  dos formularios enteros antes de la siguiente tarjeta. */}
              {thesis.mine ? (
                <details className="mt-3" data-testid="community-thesis-manage">
                  <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                    {t('research.communityTheses.manageThesis')}
                  </summary>
                <MutationForm
                  action={updateCommunityThesisVisibility.bind(null, thesis.id)}
                  className="mt-1 flex flex-wrap items-end gap-2"
                  successMessage={t('research.communityTheses.visibilitySaved')}
                >
                  <CommunityThesisVisibilityFields
                    compact
                    initialPrice={thesis.price_cents != null ? String(thesis.price_cents / 100).replace('.', ',') : ''}
                    initialVisibility={thesis.visibility === 'public' || thesis.visibility === 'paid' ? thesis.visibility : 'private'}
                  />
                  <button className={QUIET} type="submit">{t('research.communityTheses.save')}</button>
                </MutationForm>

                <MutationForm
                  action={uploadCommunityThesisVersion.bind(null, thesis.id)}
                  className="mt-3 flex flex-wrap items-end gap-2"
                  resetOnSuccess
                  successMessage={t('research.communityTheses.uploaded')}
                >
                  <div className="grid min-w-0 flex-1 basis-40 gap-1 text-sm text-gray-300">
                    <label htmlFor={`community-thesis-version-file-${thesis.id}`}>
                      {t('knowledge.newVersion')}<span className="sr-only">: {thesis.title}</span>
                    </label>
                    <FileUploadInputLazy
                      id={`community-thesis-version-file-${thesis.id}`}
                      accept=".pdf,.docx,.epub,.txt,.md,.markdown,.html,.htm,.xlsx,.csv,.tsv,.png,.jpg,.jpeg,.webp"
                      name="file"
                      required
                    />
                  </div>
                  <button className={QUIET} type="submit">{t('research.communityTheses.upload')}</button>
                </MutationForm>
                </details>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {feedPage && (offset > 0 || feedPage.hasMore) ? (
        <nav aria-label={t('research.communityTheses.title')} className="mt-4 flex flex-wrap items-center gap-2 text-sm text-gray-400">
          <span>{theses?.length
            ? t('knowledge.pagerRange', {
              start: offset + 1,
              end: offset + theses.length,
              total: feedPage.total,
            })
            : t('knowledge.pagerRangeZero', { total: feedPage.total })}</span>
          {offset > 0 ? (
            <Link className={QUIET} href={feedHref(Math.max(0, offset - 50))}>
              {t('knowledge.pagerPrevious')}
            </Link>
          ) : null}
          {feedPage.hasMore && feedPage.nextOffset !== null ? (
            <Link className={QUIET} href={feedHref(feedPage.nextOffset)}>
              {t('knowledge.pagerNext')}
            </Link>
          ) : null}
        </nav>
      ) : null}
    </section>
  );
}
