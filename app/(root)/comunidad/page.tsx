import type { Metadata } from 'next';
import { Suspense, cache } from 'react';
import Link from 'next/link';
import { Bell, BellOff, Compass, MessageCircle, ThumbsUp } from 'lucide-react';

import { CommunityHubJump } from '@/components/research/CommunityHubJump';
import { CommunityTheses } from '@/components/research/CommunityTheses';
import { InvestorDiscoverPanel } from '@/components/research/InvestorProfilePanel';
import { investorProfileHref } from '@/lib/research/investor-profile-href';
import { communityPublicAlias } from '@/lib/research/community-public-alias';
import { isCommunityDemoAuthor, isCommunityDemoBody, isCommunityDemoTitle } from '@/lib/research/community-demo';
import { SharedListsPanel } from '@/components/research/SharedListsPanel';
import { ThesisSocialInbox } from '@/components/research/ThesisSocialInbox';
import UsernameForm from '@/components/settings/UsernameForm';
import { PageHeader } from '@/components/ui/page-header';
import { PlainSummary } from '@/components/ui/experience-mode';
import { InfoTip } from '@/components/ui/info-tip';
import { Skeleton } from '@/components/ui/skeleton';
import { TimedFallback } from '@/components/ui/degraded-state';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { getUserAlertsResult } from '@/lib/actions/alerts.actions';
import { getCommunityHub, type ForumHubFollowed, type ForumHubPost } from '@/lib/actions/company-forum.actions';
import { getThesisSocialOverview } from '@/lib/actions/thesis-social.actions';
import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import { adoptCommunityThesis, getCommunityTheses } from '@/lib/actions/research-tools.actions';
import { MutationForm } from '@/components/forms/MutationForm';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import { getPortfolioSummary } from '@/lib/actions/portfolio.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { validateUsernameForClaim } from '@/lib/auth/username-policy';
import { getFormat, getT } from '@/lib/i18n/server';
import { looksLikeTicker } from '@/lib/research/ticker-shape';

export const dynamic = 'force-dynamic';

/**
 * Hub de Comunidad (P6): seguimiento, alertas y descubrimiento sobre el
 * foro por cotizada. Una sola llamada agregada al motor trae la
 * actividad de tus seguidas (hasta 50, no solo las 8 primeras), los
 * foros más activos de los últimos 30 días y los comentarios recientes
 * de la comunidad; tus alertas activas se cruzan por ticker para ver de
 * un vistazo qué seguida debate sin que la vigiles. Nada se inventa:
 * si el agregado no responde se declara y quedan los enlaces directos,
 * y un foro sin comentarios se muestra como tal.
 */

const MAX_FOLLOWED = 50;
const MAX_FOLLOWED_RECENT = 10; // Mismo límite que HUB_FOLLOWED_RECENT en el motor.

// Vacio o no disponible en Comunidad: una fila compacta, no una tarjeta
// grande. Lo vacio no puede empujar lo util (descubrir, alertas) fuera de
// pantalla; el aviso queda visible en una linea.
const COLLAPSED_ROW = 'mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2';

// Siguiente accion de un estado vacio: chip con borde, a todo el ancho en
// movil cuando va en rejilla; nunca un enlace de texto flotando junto al aviso.
const ACTION_CHIP = 'inline-flex min-h-11 items-center justify-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200';

const levelKey = (level: string) => level === 'referente'
  ? 'research.community.levelReferente' as const
  : level === 'activo'
    ? 'research.community.levelActivo' as const
    : 'research.community.levelMiembro' as const;

export async function generateMetadata(): Promise<Metadata> {
  const t = await getT();
  return { title: t('nav.items.comunidad'), robots: { index: false, follow: false } };
}


/**
 * Carga por fases: el hub era el unico de los siete sin <Suspense>: la
 * cabecera, el indice y el buscador de foros esperaban a la llamada mas
 * lenta (tesis, bandeja social, agregado del foro) y en movil parecia que
 * el toque en Comunidad no habia hecho nada hasta que llegaba todo. Ahora
 * la carcasa pinta al instante y cada seccion entra cuando su dato llega;
 * el agregado del foro se lee una sola vez por peticion (cache) y lo
 * comparten actividad, alertas y reputacion, sin duplicar la llamada.
 */
const loadCommunityHubData = cache(async (userId: string) => {
  // Alertas y watchlist arrancan a la vez, pero el agregado del foro solo
  // necesita los tickers de la watchlist: esperar tambien a alertas (30 s
  // en frio) antes de pedir el hub apilaba las dos esperas en serie y el
  // esqueleto de actividad/reputacion duraba la suma. Alertas se recoge
  // despues del hub, solapada con el.
  const alertsPromise = getUserAlertsResult();
  // Si una fase anterior lanza, esta promesa no debe quedar sin gestionar;
  // el await de abajo sigue viendo el rechazo original.
  alertsPromise.catch(() => {});
  const watchlist = await getWatchlistState();
  // Si el motor no responde, items puede ser la última copia conocida.
  // No usarla para afirmar que una empresa se sigue hoy (o que no se sigue).
  const followedSymbols = new Set(watchlist.unavailable ? [] : watchlist.items
    .map(item => item.symbol.trim().toUpperCase())
    .filter(symbol => looksLikeTicker(symbol)));
  const followedTickers = [...followedSymbols];
  const tickers = followedTickers.slice(0, MAX_FOLLOWED);
  const hub = await getCommunityHub(tickers);
  const alerts = await alertsPromise;
  const followedByTicker = new Map<string, ForumHubFollowed>(
    hub.ok ? hub.data.followed.map((row) => [row.ticker, row]) : [],
  );
  // Con debate reciente primero; el resto conserva el orden de tu
  // watchlist. Nunca se ordena por un dato que no se muestra.
  const followed = tickers
    .map((ticker, index) => ({ ticker, index, activity: followedByTicker.get(ticker) ?? null }))
    .sort((a, b) => {
      const aAt = a.activity?.last_at ?? '';
      const bAt = b.activity?.last_at ?? '';
      if (aAt && bAt) return bAt.localeCompare(aAt);
      if (aAt) return -1;
      if (bAt) return 1;
      return a.index - b.index;
    });
  const alertedTickers = new Set(
    alerts.ok ? alerts.alerts.filter((alert) => alert.isActive).map((alert) => alert.symbol.trim().toUpperCase()) : [],
  );
  const activeAlerts = alerts.ok ? alerts.alerts.filter((alert) => alert.isActive).length : null;
  // Sin lectura de alertas no hay hueco que contar: con el conjunto vacio
  // por fallo, todas las seguidas con debate parecian sin alerta.
  const followedWithoutAlert = alerts.ok ? followed.filter(({ ticker, activity }) =>
    activity !== null && activity.posts_30d > 0 && !alertedTickers.has(ticker)).length : 0;
  const recent = hub.ok ? hub.data.recent : [];
  const active = hub.ok ? hub.data.active : [];
  const discoverRecent = recent.filter(post => !followedSymbols.has(post.ticker)).slice(0, 6);
  // Solo el agregado tiene tope de 50 símbolos. Si un comentario de la
  // empresa 51 aparece en el listado global, sigue siendo de una seguida.
  // Ambas listas vienen por id descendente y pueden solaparse.
  const relevant = [...recent, ...(hub.ok ? hub.data.followed_recent ?? [] : [])]
    .filter(post => followedSymbols.has(post.ticker));
  const followedRecent = [...new Map(relevant.map(post => [post.id, post])).values()]
    .sort((a, b) => b.id - a.id)
    .slice(0, MAX_FOLLOWED_RECENT);

  // Con 50 seguidas, 50 tarjetas casi idénticas («Sin comentarios
  // todavía») enterraban el resto del hub: a la vista van las que tienen
  // debate (y las primeras sin él hasta 8) y el resto se pliega.
  const withDebate = followed.filter(({ activity }) => activity !== null && activity.posts_30d > 0);
  const withoutDebate = followed.filter(({ activity }) => !(activity !== null && activity.posts_30d > 0));
  // A la vista solo foros con debate: ocho tarjetas «Sin comentarios
  // todavía» eran el pueblo fantasma. Sin debate, tus foros quedan a un
  // toque, plegados, sin fingir actividad.
  const followedVisible = withDebate;
  const followedRest = withoutDebate;
  const noActivityAnywhere = hub.ok && active.length === 0 && recent.length === 0
    && followedRecent.length === 0 && withDebate.length === 0;
  return {
    watchlist, alerts, hub, tickers, followedTickers, followed, followedByTicker, alertedTickers,
    activeAlerts, followedWithoutAlert, active, discoverRecent, followedRecent,
    followedVisible, followedRest, noActivityAnywhere,
  };
});

type Translator = Awaited<ReturnType<typeof getT>>;

/**
 * Esqueleto de seccion con el mismo plazo que el de ruta (loading.tsx):
 * sin el, una lectura colgada dejaba el esqueleto en pantalla sin error
 * ni reintento mucho mas alla de los 15 s declarados. Pasado el plazo se
 * declara el fallo con reintento; si el dato llega despues, el contenido
 * sustituye al aviso.
 */
function SectionSkeleton({ t, className = 'h-40' }: { t: Translator; className?: string }) {
  return (
    <TimedFallback
      description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={t('common.actions.retry')}
      skeleton={(
        <div aria-hidden="true" className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="community-section-skeleton">
          <Skeleton className="h-5 w-48 max-w-full" />
          <Skeleton className={`mt-3 w-full ${className}`} />
        </div>
      )}
      title={t('ui.system.timedOutTitle')}
    />
  );
}

/**
 * Foros de las empresas que ya tienes en cartera, solo en el estado
 * tranquilo. Era la tercera fase en serie del hub (watchlist/alertas ->
 * agregado -> cartera): justo con la comunidad vacia, el esqueleto
 * esperaba tambien a la cartera para pintar la seccion tranquila. Ahora
 * entra en su propio Suspense sin esqueleto (sin cartera o con fallo no
 * pinta nada, como antes) y la seccion tranquila no la espera. La salida
 * a Screener va dentro: solo sale si tampoco hay empresas en cartera.
 */
async function QuietOwnedForums({ userId, tickers }: { userId: string; tickers: string[] }) {
  const t = await getT();
  const ownedTickers = await getPortfolioSummary(userId)
    .then((summary) => [...new Set(summary.holdings
      .map((holding) => holding.symbol.trim().toUpperCase())
      .filter((symbol) => looksLikeTicker(symbol) && !tickers.includes(symbol)))].slice(0, 8))
    .catch(() => [] as string[]);
  if (ownedTickers.length === 0) {
    return tickers.length === 0 ? (
      <div className="mt-3 grid gap-2 sm:flex sm:flex-wrap" data-testid="community-quiet-actions">
        <Link className={ACTION_CHIP} href="/screener" prefetch={false}>
          {t('nav.screener')}
        </Link>
      </div>
    ) : null;
  }
  return (
    <>
      <h3 className="mt-4 text-sm font-semibold text-gray-100">
        {t('research.forum.hubQuietOwnedTitle')}
      </h3>
      <ul className="mt-2 flex flex-wrap gap-2">
        {ownedTickers.map((ticker) => (
          <li key={ticker}>
            <Link
              className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 transition-colors hover:border-teal-500/40 hover:text-teal-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400"
              data-testid="community-quiet-owned-forum-link"
              href={`/research/${encodeURIComponent(ticker)}/foro`}
              prefetch={false}
            >
              <MessageCircle aria-hidden className="size-4 shrink-0 text-teal-300" />
              {ticker}
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}

async function LibraryThesesSection() {
  const [t, fmt, communityThesesPage] = await Promise.all([getT(), getFormat(), getCommunityTheses()]);
  const communityTheses = communityThesesPage?.items ?? null;
  return (
    <>
      {/* Una sola zona de tesis: las compartidas desde Biblioteca (sin
          publicacion en Comunidad todavia; el motor ya excluye las que
          salen en el feed de arriba) van justo tras el feed, no tras
          alertas y reputacion, donde parecian una lista duplicada al
          final de la pagina. Vacia no se pinta (el alta ya va en Tesis
          de la comunidad, arriba); con error o con tesis, entera. */}
      {communityTheses?.length === 0 ? null : (
      <section aria-labelledby="library-community-theses-title" className={communityTheses?.length ? 'rounded-xl border border-gray-800 bg-surface-1 p-4' : 'flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2'}>
        <h2 className="flex items-center gap-1 text-base font-semibold text-gray-100" id="library-community-theses-title">
          {t('knowledge.communityTheses')}
          {/* Explicacion en la (i), como en el resto del hub: en linea
              era un parrafo bajo el titulo de la segunda lista. */}
          <InfoTip label={t('knowledge.communityTheses')}><p>{t('knowledge.communityThesesHint')}</p></InfoTip>
        </h2>
        {communityTheses?.length ? (
          <ul className="mt-3 grid gap-2">
            {communityTheses.map((thesis) => (
              <li className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-700/60 bg-surface-2/40 p-3" key={thesis.id}>
                <div className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <Link className="inline-flex min-h-11 min-w-0 items-center font-medium text-gray-100 hover:text-teal-200 [overflow-wrap:anywhere]" href={`/knowledge?document=${thesis.id}`}>{thesis.title}</Link>
                    {isCommunityDemoAuthor(thesis.author) || isCommunityDemoTitle(thesis.title) ? <span className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300" data-testid="community-demo-badge">{t('research.communityTheses.demoBadge')}</span> : null}
                  </span>
                  <div className="text-sm text-gray-400 [overflow-wrap:anywhere]">{thesis.author ?? ''}{thesis.ticker ? ` · ${thesis.ticker}` : ''}{thesis.version ? ` · ${t('knowledge.versionBadge', { version: thesis.version })}` : ''}{thesis.monetization?.price_cents ? ` · ${t('knowledge.paidPrepared', { price: fmt.formatNumber(thesis.monetization.price_cents / 100, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) })}` : ''}</div>
                </div>
                {!thesis.mine && !thesis.monetization?.price_cents ? (<>
                <MutationForm action={adoptCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.adopted')}>
                  <button className="inline-flex min-h-11 items-center rounded-md border border-teal-700 px-3 text-sm font-medium text-teal-200 hover:border-teal-500" type="submit">{t('knowledge.adoptThesis')}</button>
                </MutationForm>
                <MutationForm action={adoptCommunityThesis.bind(null, thesis.id)} successMessage={t('research.communityTheses.forked')}>
                  <input name="fork" type="hidden" value="1" />
                  <button className="inline-flex min-h-11 items-center rounded-md border border-gray-700 px-3 text-sm text-gray-200 hover:border-gray-500" type="submit">{t('knowledge.forkThesis')}</button>
                </MutationForm>
                </>) : null}
                {!thesis.monetization?.price_cents ? (
                  <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200" href={`/knowledge?document=${thesis.id}#fragmentos`}>
                    {t('research.fichaReadFullThesis')}
                  </Link>
                ) : null}
                {/* El precio ya va en la meta de la fila: repetir aquí el
                    aviso de pago preparado era la segunda copia del mismo
                    «aún no se cobra» en la misma pantalla. */}
                {thesis.review?.findings?.length ? (
                  <p className="basis-full text-sm text-gray-300">
                    {t('knowledge.reviewFindings', { count: thesis.review.findings.length })}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="min-w-0 basis-full text-sm text-gray-400 [overflow-wrap:anywhere] sm:flex-1" role="status">
            {communityTheses === null ? t('ui.sectionError.generic') : t('knowledge.communityThesesEmpty')}
          </p>
        )}
        {communityThesesPage && communityThesesPage.total !== null && communityThesesPage.total > communityThesesPage.items.length ? (
          <p className="mt-3 text-sm text-gray-400 [overflow-wrap:anywhere]" role="status">
            {t('knowledge.communityThesesTruncated', {
              shown: fmt.formatNumber(communityThesesPage.items.length),
              total: fmt.formatNumber(communityThesesPage.total),
            })}
          </p>
        ) : null}
        {communityTheses === null ? (
          <ResearchRetryButton className={`${ACTION_CHIP} shrink-0`} label={t('common.actions.retry')} />
        ) : null}
        <Link className={`${ACTION_CHIP} shrink-0`} href="/knowledge?tab=subir&type=own_thesis">{t('knowledge.uploadOwnThesis')}</Link>
      </section>
      )}
    </>
  );
}

async function SocialInboxSection() {
  const socialOverview = await getThesisSocialOverview();
  return <ThesisSocialInbox overview={socialOverview} />;
}

async function HubActivitySections({ userId }: { userId: string }) {
  const [t, fmt, data] = await Promise.all([getT(), getFormat(), loadCommunityHubData(userId)]);
  const { watchlist, alerts, hub, tickers, followedTickers, followed, followedByTicker, alertedTickers,
    active, discoverRecent, followedRecent, followedVisible, followedRest,
    noActivityAnywhere } = data;
  const followedCard = ({ ticker, activity }: (typeof followed)[number]) => {
    const hasAlert = alerts.ok ? alertedTickers.has(ticker) : null;
    return (
      <li key={ticker} className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <Link
          className="block rounded-lg hover:text-teal-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400"
          data-testid="community-watchlist-forum-link"
          href={`/research/${encodeURIComponent(ticker)}/foro`}
          prefetch={false}
        >
          <span className="flex min-h-11 items-center justify-between gap-2">
            <span className="text-base font-semibold text-gray-100">{ticker}</span>
            <MessageCircle aria-hidden className="size-5 shrink-0 text-teal-300" />
          </span>
          {activity === null ? (
            <span className="mt-1 block text-sm text-gray-400">
              {hub.ok ? t('research.forum.hubNoPosts') : t('research.forum.hubForumUnavailable')}
            </span>
          ) : (
            <span className="mt-1 block text-sm text-gray-400">
              {t('research.forum.hubPosts30d', { count: fmt.formatNumber(activity.posts_30d) })}
              {activity.last_at && (
                <>
                  {' · '}
                  <time dateTime={activity.last_at}>
                    {fmt.formatUserDateTime(activity.last_at)}
                  </time>
                </>
              )}
            </span>
          )}
        </Link>
        <span className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
          {hasAlert !== null && (
            <Link
              className="inline-flex min-h-11 items-center gap-1.5 text-teal-300 hover:text-teal-200"
              href="/alerts"
              prefetch={false}
            >
              {hasAlert
                ? <Bell aria-hidden className="size-4 shrink-0" />
                : <BellOff aria-hidden className="size-4 shrink-0" />}
              {hasAlert
                ? t('research.forum.hubHasAlert')
                : t('research.forum.hubNoAlert')}
            </Link>
          )}
          <Link
            className="inline-flex min-h-11 items-center text-gray-300 hover:text-teal-200"
            href={`/research/${encodeURIComponent(ticker)}`}
            prefetch={false}
          >
            {t('research.forum.hubOpenCompany')}
          </Link>
        </span>
      </li>
    );
  };

  // Debate demo del seed: se ve etiquetado como las tesis demo, nunca
  // como actividad real (el hub ya lo excluye de activos/seguidas/
  // referentes; aquí no suma puntos ni reputación a la vista).
  const isDemoPost = (post: ForumHubPost) =>
    isCommunityDemoAuthor(post.author) || isCommunityDemoBody(post.body);
  const demoBadge = (
    <span
      className="ml-2 inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 align-middle text-sm font-semibold uppercase tracking-wide text-teal-300"
      data-testid="community-forum-demo-badge"
    >
      {t('research.communityTheses.demoBadge')}
    </span>
  );
  const demoNotice = (posts: ForumHubPost[]) => posts.some(isDemoPost) ? (
    <p
      className="mt-3 rounded-lg border border-teal-500/30 bg-teal-500/5 px-3 py-2 text-sm text-gray-300"
      data-testid="community-forum-demo-notice"
      role="status"
    >
      {t('research.communityTheses.demoNotice')}
    </p>
  ) : null;

  const postAuthor = (value: ForumHubPost['author']) => {
    const author = communityPublicAlias(value);
    return author ? <> · <span className="font-medium text-teal-300">@{author}</span></> : null;
  };

  // Una sola tarjeta de comentario para Descubrir y para tus seguidas:
  // eran dos copias identicas del mismo JSX (autor, puntos, util, tesis
  // vinculada, evidencia) que podian divergir en silencio.
  const postCard = (post: ForumHubPost) => (
    <li key={post.id}>
      <Link
        className="block rounded-xl border border-gray-800 bg-surface-1 p-4 transition-colors hover:border-teal-500/40 hover:bg-surface-2/60"
        href={`/research/${encodeURIComponent(post.ticker)}/foro?comentario=${post.id}`}
        prefetch={false}
      >
        <span className="text-sm text-gray-400 [overflow-wrap:anywhere]">
          <span className="font-semibold text-gray-100">{post.ticker}</span>
          {postAuthor(post.author)}
          {isDemoPost(post) ? demoBadge : null}
          {' · '}
          <time dateTime={post.created_at}>
            {fmt.formatUserDateTime(post.created_at)}
          </time>
          {post.is_reply && <> · {t('research.forum.hubIsReply')}</>}
          {!isDemoPost(post) && post.author_points > 0 && (
            <> · {t('research.community.myPoints', {
              points: fmt.formatNumber(post.author_points),
              level: t(levelKey(post.author_level)),
            })}</>
          )}
          {post.helpful > 0 && (
            <> · <ThumbsUp aria-hidden className="inline size-4" /> {fmt.formatNumber(post.helpful)}</>
          )}
          {post.thesis_version != null && (
            <> · {t('research.forum.linkedThesis', { ticker: post.ticker, version: post.thesis_version })}</>
          )}
          {post.evidence_url && <> · {t('research.forum.evidence')}</>}
        </span>
        <span className="mt-1 line-clamp-3 block text-base leading-6 text-gray-100 [overflow-wrap:anywhere]">
          {post.body}
        </span>
      </Link>
    </li>
  );

  return (
    <>
      {(!hub.ok || active.length > 0 || discoverRecent.length > 0) && (
      <section aria-labelledby="community-discover-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-gray-100" id="community-discover-title">
            {t('research.forum.hubDiscoverTitle')}
          </h2>
          <Link
            className="inline-flex min-h-11 items-center gap-1.5 text-sm text-teal-300 hover:text-teal-200"
            href="/discover"
            prefetch={false}
          >
            <Compass aria-hidden className="size-4 shrink-0" />
            {t('nav.items.discover')}
          </Link>
        </div>
        {!hub.ok ? (
          <div className={COLLAPSED_ROW} data-testid="community-discover-unavailable-collapsed">
            <p className="min-w-0 flex-1 text-sm text-gray-400" role="status">
              {t('research.forum.hubActivityUnavailable')}
            </p>
          </div>
        ) : (
          <>
            {active.length > 0 && (
              <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                {active.map((row) => (
                  <li key={row.ticker}>
                    <Link
                      className="flex h-full flex-col rounded-xl border border-gray-800 bg-surface-1 p-4 transition-colors hover:border-teal-500/40 hover:bg-surface-2/60"
                      href={`/research/${encodeURIComponent(row.ticker)}/foro`}
                      prefetch={false}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span className="text-base font-semibold text-gray-100">{row.ticker}</span>
                        <MessageCircle aria-hidden className="size-4 shrink-0 text-teal-300" />
                      </span>
                      <span className="mt-1 text-sm text-gray-400">
                        {t('research.forum.hubActiveSummary', { posts: fmt.formatNumber(row.posts_30d), authors: fmt.formatNumber(row.authors_30d) })}
                        {row.last_at && (
                          <>
                            {' · '}
                            <time dateTime={row.last_at}>
                              {fmt.formatUserDateTime(row.last_at)}
                            </time>
                          </>
                        )}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            {discoverRecent.length > 0 && (
              <>
                <h3 className="mt-5 text-base font-semibold text-gray-100">
                  {t(watchlist.unavailable ? 'research.forum.latest' : 'research.forum.hubRecentTitle')}
                </h3>
                {demoNotice(discoverRecent)}
                <ul className="mt-3 flex flex-col gap-3">
                  {discoverRecent.map(postCard)}
                </ul>
              </>
            )}
          </>
        )}
      </section>

      )}

      {noActivityAnywhere && (
        <section aria-labelledby="community-quiet-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="community-quiet">
          <h2 className="text-base font-semibold text-gray-100" id="community-quiet-title">
            {t('research.forum.hubQuietTitle')}
          </h2>
          {/* Una sola instrucción: el hint y los pasos decían lo mismo
              («busca/abre una seguida y escribe el primer comentario»)
              en dos párrafos seguidos sobre los chips. */}
          <p className="mt-1 text-sm leading-6 text-gray-300" data-testid="community-quiet-steps">
            {t('research.forum.hubQuietSteps')}
          </p>
          {/* Coherencia con el seed visible arriba: tesis demo no es
              debate real, y este vacío lo dice en vez de contradecirlo. */}
          <p className="mt-1 text-sm leading-6 text-gray-400" data-testid="community-quiet-demo-note">
            {t('research.forum.hubQuietDemoNote')}
          </p>
          {/* Foros reales de tus seguidas a un toque: abrir el primer
              debate sin pasar por la watchlist ni por la ficha. Sin
              contenido inventado: son tus empresas seguidas. */}
          {followed.length > 0 && (
            <>
              <h3 className="mt-4 text-sm font-semibold text-gray-100">
                {t('research.forum.hubQuietFollowedTitle')}
              </h3>
              <ul className="mt-2 flex flex-wrap gap-2">
                {followed.slice(0, 8).map(({ ticker }) => (
                  <li key={ticker}>
                    <Link
                      className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 transition-colors hover:border-teal-500/40 hover:text-teal-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400"
                      data-testid="community-quiet-forum-link"
                      href={`/research/${encodeURIComponent(ticker)}/foro`}
                      prefetch={false}
                    >
                      <MessageCircle aria-hidden className="size-4 shrink-0 text-teal-300" />
                      {ticker}
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          )}
          {/* Siguiente accion concreta, no solo el aviso de pueblo vacio:
              sin username no se puede publicar; con el, abrir el primer
              debate desde una seguida o descubrir una empresa. */}
          {/* Una sola CTA: con seguidas, los chips de foro de arriba son la
              acción; Watchlist y Descubrir ya tienen su enlace en las
              secciones de abajo y el nombre de usuario se elige en el bloque
              de identidad de arriba. Repetirlos aquí era la CTA duplicada
              (auditoría 2026-12-15). Solo sin seguidas hace falta salida. */}
          {/* Sin chips de lectura aquí: Cartas, Aprender e Inversores ya
              van en el acordeón de Comunidad del lateral; repetirlos
              en la sección tranquila era navegación duplicada. Los foros
              de cartera (y la salida a Screener si no hay) entran en su
              propio Suspense: la cartera no bloquea la seccion. */}
          <Suspense fallback={null}>
            <QuietOwnedForums tickers={tickers} userId={userId} />
          </Suspense>
        </section>
      )}

      {/* Sin actividad en ningun sitio, la tranquila ya lleva los foros
          de tus seguidas (y la salida a Screener si no sigues ninguna):
          esta seccion repetia las mismas empresas plegadas. Solo se
          omite con lectura buena; si la watchlist falla, su aviso queda. */}
      {noActivityAnywhere && !watchlist.unavailable ? null : (
      <section aria-labelledby="community-watchlist-title">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-semibold text-gray-100" id="community-watchlist-title">
            {t('research.forum.hubWatchlistTitle')}{tickers.length > 0 ? ` (${fmt.formatNumber(tickers.length)})` : ''}
          </h2>
          <Link
            className="inline-flex min-h-11 items-center text-sm text-teal-300 hover:text-teal-200"
            href="/watchlist"
            prefetch={false}
          >
            {t('research.forum.hubWatchlistLink')}
          </Link>
        </div>

        {followedTickers.length > tickers.length && (
          <p className="mt-1 text-sm text-gray-400" data-testid="community-watchlist-truncated">
            {t('research.forum.hubWatchlistTruncated', { shown: fmt.formatNumber(tickers.length), total: fmt.formatNumber(followedTickers.length) })}
          </p>
        )}
        {watchlist.unavailable ? (
          <div className={COLLAPSED_ROW} data-testid="community-watchlist-unavailable-collapsed">
            <p className="min-w-0 flex-1 text-sm text-gray-400" role="status">
              {t('research.forum.hubWatchlistUnavailable')}
            </p>
          </div>
        ) : followed.length === 0 ? (
          // Watchlist vacía colapsada a una fila compacta: sin empresas
          // seguidas no hay actividad que enseñar y la tarjeta grande de
          // estado vacío empujaba el descubrimiento (lo útil aquí) fuera
          // de pantalla. El aviso y la acción quedan visibles en una línea.
          <div
            className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2"
            data-testid="community-watchlist-empty-collapsed"
          >
            <p className="min-w-0 flex-1 text-sm text-gray-400">
              {t('research.forum.hubWatchlistEmpty')}
            </p>
            {/* Sin actividad en ningún sitio, la sección tranquila de arriba
                ya lleva la única CTA a Screener: repetirla aquí era la
                duplicada que vio la auditoría con la comunidad vacía. */}
            {!noActivityAnywhere && (
              <Link className={`${ACTION_CHIP} shrink-0`} href="/screener" prefetch={false}>
                {t('nav.screener')}
              </Link>
            )}
          </div>
        ) : (
          <>
            {!hub.ok && (
              <p className="mt-3 text-sm text-gray-400" role="status">
                {t('research.forum.hubActivityUnavailable')}
              </p>
            )}
            {followedVisible.length > 0 && (
              <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                {followedVisible.map(followedCard)}
              </ul>
            )}
            {followedRest.length > 0 && (
              <details className="mt-3">
                <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
                  {hub.ok && followedRest.every(({ activity }) => activity === null)
                    ? t('research.forum.hubShowRest', { count: fmt.formatNumber(followedRest.length) })
                    : t('research.forum.hubQuietFollowedTitle') + ' (' + fmt.formatNumber(followedRest.length) + ')'}
                </summary>
                <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                  {followedRest.map(followedCard)}
                </ul>
              </details>
            )}
          </>
        )}
      </section>
      )}

      {tickers.length > 0 && hub.ok && !noActivityAnywhere &&
        (followedRecent.length > 0 || (followedTickers.length === tickers.length && followedByTicker.size === 0)) && (
        <section aria-labelledby="community-followed-recent-title">
          <h2 className="text-base font-semibold text-gray-100" id="community-followed-recent-title">
            {t('research.forum.hubFollowedRecentTitle')}
          </h2>
          {followedRecent.length === 0 ? (
            <div className={COLLAPSED_ROW} data-testid="community-followed-recent-empty-collapsed">
              <p className="min-w-0 flex-1 text-sm text-gray-400">
                {t('research.forum.hubFollowedRecentEmpty')}
              </p>
            </div>
          ) : (
            <>
              {demoNotice(followedRecent)}
              <ul className="mt-3 flex flex-col gap-3">
                {followedRecent.map(postCard)}
              </ul>
            </>
          )}
        </section>
      )}
    </>
  );
}

async function HubAlertsSection({ userId }: { userId: string }) {
  const [t, fmt, data] = await Promise.all([getT(), getFormat(), loadCommunityHubData(userId)]);
  const { activeAlerts, followedWithoutAlert, noActivityAnywhere } = data;
  return (
    <>
      {/* Sin actividad en ningun sitio, la fila de alertas a cero era el
          tercer vacio seguido (tranquila + seguidas + alertas): se omite
          y Alertas sigue a un toque desde el lateral. Con actividad o con
          alertas, la seccion se muestra como siempre. */}
      {noActivityAnywhere && activeAlerts === 0 && followedWithoutAlert === 0 ? null : activeAlerts === 0 && followedWithoutAlert === 0 ? (
        <section
          aria-labelledby="community-alerts-title"
          className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-gray-800 bg-surface-1 px-4 py-2"
          data-testid="community-alerts-empty-collapsed"
        >
          <h2 className="text-base font-semibold text-gray-100" id="community-alerts-title">
            {t('research.forum.hubAlertsTitle')}
          </h2>
          <p className="min-w-0 flex-1 text-sm text-gray-400">
            {t('research.forum.hubAlertsSummary', { count: fmt.formatNumber(activeAlerts ?? 0) })}
          </p>
          <Link className={`${ACTION_CHIP} shrink-0`} href="/alerts" prefetch={false}>
            {t('research.forum.hubAlertsLink')}
          </Link>
        </section>
      ) : (
        <section aria-labelledby="community-alerts-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
          <h2 className="text-base font-semibold text-gray-100" id="community-alerts-title">
            {t('research.forum.hubAlertsTitle')}
          </h2>
          <p className="mt-2 text-sm leading-6 text-gray-300">
            {activeAlerts === null
              ? t('research.forum.hubAlertsUnavailable')
              : activeAlerts === 1
                ? t('research.forum.hubAlertsSummaryOne')
                : t('research.forum.hubAlertsSummary', { count: fmt.formatNumber(activeAlerts ?? 0) })}
            {activeAlerts !== null && followedWithoutAlert > 0 && (
              <> {t('research.forum.hubAlertsGap', { count: fmt.formatNumber(followedWithoutAlert) })}</>
            )}
          </p>
          <Link
            className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
            href="/alerts"
            prefetch={false}
          >
            {t('research.forum.hubAlertsLink')}
          </Link>
        </section>
      )}
    </>
  );
}

async function HubReputationSection({ userId }: { userId: string }) {
  const [t, fmt, data] = await Promise.all([getT(), getFormat(), loadCommunityHubData(userId)]);
  const { hub } = data;
  return (
      <details className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <summary className="flex min-h-11 cursor-pointer items-center text-base font-semibold text-gray-100" id="community-reputation-title">
          {t('research.community.me')}
        </summary>
        {hub.ok ? (
          <>
            <p className="mt-2 text-base text-gray-200">
              {t('research.community.myPoints', {
                points: fmt.formatNumber(hub.data.me.points), level: t(levelKey(hub.data.me.level)),
              })}
              {' · '}
              {hub.data.me.posts === 1 ? t('research.community.myPostsOne') : t('research.community.myPosts', { count: fmt.formatNumber(hub.data.me.posts) })}
            </p>
            {hub.data.me.suspended_until && (
              <p role="alert" className="mt-2 text-sm text-gray-400">
                {t('research.community.suspended', {
                  date: fmt.formatUserDateTime(hub.data.me.suspended_until),
                })}
              </p>
            )}
            <p className="mt-2 text-sm leading-6 text-gray-400">
              {t('research.community.howItWorks')}
            </p>
            <h3 className="mt-4 text-base font-semibold text-gray-100">
              {t('research.community.leaders')}
            </h3>
            {hub.data.leaders.length === 0 ? (
              <p className="mt-2 text-sm text-gray-400">{t('research.community.emptyLeaders')}</p>
            ) : (
              <ol className="mt-3 space-y-2">
                {hub.data.leaders.map((leader) => (
                  <li key={leader.author}
                    className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-lg border border-gray-800 px-4 py-3">
                    <span className="text-sm font-semibold text-teal-300">
                      <Link
                        href={investorProfileHref(leader.author)} prefetch={false}
                        className="inline-flex min-h-11 min-w-0 items-center hover:text-teal-200 [overflow-wrap:anywhere]"
                      >
                        @{leader.author}
                      </Link>
                      {leader.mine && (
                        <span className="ml-2 font-normal text-gray-400">
                          {t('research.community.you')}
                        </span>
                      )}
                    </span>
                    <span className="text-sm text-gray-300">
                      {t('research.community.myPoints', {
                        points: fmt.formatNumber(leader.points), level: t(levelKey(leader.level)),
                      })}
                      {' · '}
                      {leader.posts === 1 ? t('research.community.postsCountOne') : t('research.community.postsCount', { count: fmt.formatNumber(leader.posts) })}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </>
        ) : (
          <p className="mt-2 text-sm text-gray-400" role="status">
            {t('research.forum.hubActivityUnavailable')}
          </p>
        )}
      </details>
  );
}

export default async function CommunityHubPage({ searchParams }: { searchParams: Promise<{ tesis?: string | string[]; leer?: string | string[]; tesisOffset?: string | string[]; comentariosOffset?: string | string[] }> }) {
  const params = await searchParams;
  const tesisQuery = params.tesis;
  const tesisSearch = (Array.isArray(tesisQuery) ? tesisQuery[0] : tesisQuery)?.slice(0, 120) ?? '';
  const leerQuery = params.leer;
  const leerId = Number(Array.isArray(leerQuery) ? leerQuery[0] : leerQuery);
  const selectedThesisId = Number.isSafeInteger(leerId) && leerId > 0 && leerId <= 2_147_483_647 ? leerId : undefined;
  const pageOffset = (value: string | string[] | undefined) => {
    const parsed = Number(Array.isArray(value) ? value[0] : value);
    return Number.isSafeInteger(parsed) && parsed > 0 && parsed <= 1_000_000_000 ? parsed : 0;
  };
  const { id: userId, username } = await requireAuthenticatedUser();
  const t = await getT();
  // Identidad limpia: un username demo/E2E/prueba heredado no se
  // presenta como identidad real; se elige uno limpio aquí mismo.
  const publicUsername = username && validateUsernameForClaim(username).ok ? username : null;

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-4xl flex-col gap-4 sm:gap-6">
      {/* Descripcion tras la (i) del titulo: en linea era un parrafo que
          empujaba el buscador de foros fuera de la primera pantalla movil. */}
      <PageHeader
        title={t('nav.items.comunidad')}
        description={t('research.forum.hubDescription')}
      />
      {/* Efecto visible del nivel: resumen llano en Simple e Intermedio;
          en Experto no ocupa sitio (la descripción sigue en la (i)). */}
      <PlainSummary>{t('nav.descriptionsPlain.comunidad')}</PlainSummary>

      {/* Sin subnav del hub: Inversores, Cartas y Aprender ya van en
          el acordeón de Comunidad del lateral (cajón en móvil);
          repetirlos aquí era navegación duplicada sobre el contenido. */}

      <Suspense fallback={<SectionSkeleton className="h-64" t={t} />}>
      <CommunityTheses
        commentOffset={pageOffset(params.comentariosOffset)}
        offset={pageOffset(params.tesisOffset)}
        query={tesisSearch}
        selectedId={selectedThesisId}
      />
      </Suspense>

      {/* Vacia no pinta nada: sin esqueleto, para no empujar el buscador
          y colapsar despues (salto de layout en la primera pantalla). */}
      <Suspense fallback={null}>
        <LibraryThesesSection />
      </Suspense>

      <section aria-labelledby="community-jump-title" className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <h2 className="text-base font-semibold text-gray-100" id="community-jump-title">
          {t('research.forum.hubJumpTitle')}
        </h2>
        {/* La identidad va ANTES del buscador: debajo, el desplegable de
            sugerencias la tapaba al escribir. Sin username (cuenta antigua)
            se elige en Ajustes: el foro no tiene un alias aparte. */}
        {publicUsername ? (
          <p className="mt-2 text-sm text-gray-400">
            {t('research.forum.identity', { name: publicUsername })}
          </p>
        ) : (
          /* Sin username no se puede publicar: elegirlo aqui mismo, sin
             mandar a Ajustes y perder el hilo. Mismo formulario y misma
             accion que en Ajustes > Perfil (sin alias de foro). */
          <div className="mt-2 scroll-mt-32" data-testid="community-username-inline" id="community-username">
            {/* Un solo aviso: el propio formulario ya dice que falta el
                nombre; repetirlo encima (y otra vez en listas) era el
                aviso duplicado de la auditoría. */}
            <UsernameForm initial={null} />
          </div>
        )}
        <div className="mt-3">
          <CommunityHubJump />
        </div>
      </section>

      <Suspense fallback={null}>
        <SocialInboxSection />
      </Suspense>

      {/* Seguir inversores es flujo principal de Comunidad, no el final
          de la pagina: iba tras alertas, reputacion y la segunda lista
          de tesis, a ocho secciones de distancia en movil. */}
      <InvestorDiscoverPanel />

      <Suspense fallback={<SectionSkeleton className="h-56" t={t} />}>
        <HubActivitySections userId={userId} />
      </Suspense>

      <Suspense fallback={null}>
        <HubAlertsSection userId={userId} />
      </Suspense>

      {/* Listas compartidas antes de lo plegado (reputacion y normas):
          lo accionable no va detras de dos <details> al final. */}
      <SharedListsPanel canPublish={publicUsername !== null} hideUsernameHint />

      <Suspense fallback={<SectionSkeleton className="h-12" t={t} />}>
        <HubReputationSection userId={userId} />
      </Suspense>

      {/* Los objetivos financieros viven en Estrategia
          (/propicks/estrategias), no en Comunidad: son tu plan, no debate. */}

      <details className="rounded-xl border border-gray-800 bg-surface-1 p-4">
        <summary className="flex min-h-11 cursor-pointer items-center text-base font-semibold text-gray-100" id="community-rules-title">
          {t('research.forum.hubRulesTitle')}
        </summary>
        <p className="mt-2 text-sm leading-6 text-gray-300">{t('research.forum.hubRules')}</p>
        {/* Las normas completas viven en la página pública: un solo texto
            para miembros y para quien aún no tiene cuenta. */}
        <Link
          className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 hover:text-teal-200"
          href="/comunidad-de-tesis"
          prefetch={false}
        >
          {t('research.forum.hubRulesPublicLink')}
        </Link>
      </details>
    </main>
  );
}
