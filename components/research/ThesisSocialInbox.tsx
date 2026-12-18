'use client';

import { useState } from 'react';
import { useThesisMutation } from './useThesisMutation';
import { ResearchRetryButton } from '@/components/research/sections/ResearchRetryButton';
import Link from 'next/link';
import { Bell, Bookmark, Trash2 } from 'lucide-react';
import { useFormat, useT } from '@/lib/i18n/client';
import {
  deleteThesisCollection,
  markThesisNotificationsRead,
  type ThesisCollection,
  type ThesisSocialNotification,
  type ThesisSocialOverview,
} from '@/lib/actions/thesis-social.actions';
import { isCommunityDemoAuthor, isCommunityDemoTitle } from '@/lib/research/community-demo';

/**
 * Bandeja social de tesis en Comunidad: notificaciones de actualizaciones
 * y autores seguidos, mis colecciones, colecciones públicas y tesis que sigo.
 */
export function ThesisSocialInbox({ overview }: { overview: ThesisSocialOverview | null }) {
  const t = useT();

  // Sin datos del backend no es «sin notificaciones»: antes la bandeja
  // desaparecia en silencio y el fallo parecia un vacio legitimo.
  if (
    !overview || !Array.isArray(overview.notifications) || !Array.isArray(overview.subscriptions)
    || !Array.isArray(overview.collections) || !Array.isArray(overview.public_collections)
    || [...overview.collections, ...overview.public_collections].some((row) => !Array.isArray(row?.items))
  ) {
    return (
      <section aria-labelledby="thesis-social-inbox-title" data-testid="thesis-social-inbox-unavailable">
        <h2 id="thesis-social-inbox-title" className="text-base font-semibold text-gray-100">
          {t('ui.thesisSocial.notifications')}
        </h2>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p className="min-w-0 text-sm text-gray-400" role="status">
            {t('research.communityTheses.unavailable')}
          </p>
          <ResearchRetryButton
            className="inline-flex min-h-11 items-center justify-center rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:text-gray-100"
            label={t('common.actions.retry')}
          />
        </div>
      </section>
    );
  }

  return <SocialInboxContent overview={overview} />;
}

/** Una edición guardada no es una URL de lectura. La ruta /tesis siempre
 * abre la actual del visitante, no necesariamente la del autor citado. */
function ThesisDestination({ ticker, company }: { ticker: string; company: boolean }) {
  const t = useT();
  if (!ticker) return null;
  const base = `/research/${encodeURIComponent(ticker)}`;
  const label = company ? t('research.forum.hubOpenCompany') : t('research.fichaCurrentThesis');
  return (
    <Link
      href={company ? base : `${base}/tesis`}
      prefetch={false}
      aria-label={`${label} ${ticker}`}
      title={company ? undefined : t('ui.thesisSocial.openThesis', { ticker })}
      className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
    >
      {label}
    </Link>
  );
}

function VersionReference({ ticker, version, company }: { ticker: string; version: number; company: boolean }) {
  return (
    <span className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-x-2 rounded-lg border border-gray-700 px-3 text-sm text-gray-200">
      <span className="[overflow-wrap:anywhere]">{ticker}{version > 0 ? ` · v${version}` : ''}</span>
      <ThesisDestination ticker={ticker} company={company} />
    </span>
  );
}

function NotificationTitle({ item }: { item: ThesisSocialNotification }) {
  if (!item.ticker) return item.title;
  if (item.kind === 'author_thesis' || item.kind === 'thesis_update') {
    return (
      <span className="inline-flex max-w-full flex-wrap items-center gap-x-2">
        <span>{item.title}</span>
        {item.thesis_version_id != null ? (
          <ThesisDestination ticker={item.ticker} company={item.kind === 'author_thesis'} />
        ) : null}
      </span>
    );
  }
  const forum = item.kind === 'forum_reply' || item.kind === 'author_forum_post';
  // Sin el campo: motor anterior, aún se puede abrir el foro. Un null
  // explícito indica que el mensaje se retiró o ya no está disponible.
  const id = item.forum_post_id;
  if (forum && id !== undefined && (id === null || !Number.isSafeInteger(id) || id < 1 || id > 2_147_483_647)) {
    return item.title;
  }
  const route = forum ? (id ? `foro?comentario=${id}` : 'foro') : 'tesis';
  return (
    <Link
      href={`/research/${encodeURIComponent(item.ticker)}/${route}`}
      prefetch={false}
      className="inline-flex min-h-11 items-center hover:text-teal-200 text-teal-300 underline underline-offset-4 [overflow-wrap:anywhere]"
    >
      {item.title}
    </Link>
  );
}

type InboxChanges = {
  source: ThesisSocialOverview;
  readAll: boolean;
  removed: number[];
};

function SocialInboxContent({ overview }: { overview: ThesisSocialOverview }) {
  const t = useT();
  const fmt = useFormat();
  // Una navegación de App Router puede refrescar las props sin desmontar
  // el panel. No conservar como estado la primera copia del contenido.
  const [changes, setChanges] = useState<InboxChanges>();
  const current: InboxChanges = changes?.source === overview
    ? changes : { source: overview, readAll: false, removed: [] };
  const unread = current.readAll ? 0 : overview.unread;
  const notifications = overview.notifications;
  const collections = overview.collections.filter((row) => !current.removed.includes(row.id));
  const { pending, error, setError, run } = useThesisMutation();
  // Bandeja vacia del todo (sin notificaciones, tesis seguidas ni
  // colecciones): no se pinta. «Notificaciones / Sin notificaciones
  // todavia» era una seccion entera de ruido en la Comunidad nueva;
  // el fallo de lectura sigue visible arriba (unavailable).
  if (!error && notifications.length === 0 && overview.subscriptions.length === 0
    && collections.length === 0 && overview.public_collections.length === 0) {
    return null;
  }

  const markRead = () => run(async () => {
    setChanges(current);
    const result = await markThesisNotificationsRead();
    if (result.ok) {
      setChanges({ ...current, readAll: true });
    } else {
      setError(result.status === 401 ? t('ui.thesisSocial.signIn') : result.message);
    }
  });

  const removeCollection = (id: number) => run(async () => {
    setChanges(current);
    const result = await deleteThesisCollection(id);
    if (result.ok) {
      setChanges({ ...current, removed: [...current.removed, id] });
    } else {
      setError(result.status === 401 ? t('ui.thesisSocial.signIn') : result.message);
    }
  });

  const isDemoCollection = (collection: ThesisCollection) =>
    isCommunityDemoAuthor(collection.author)
    || isCommunityDemoTitle(collection.name)
    || isCommunityDemoTitle(collection.description);
  const hasDemo = [...collections, ...overview.public_collections]
    .some(isDemoCollection);

  const collectionCard = (collection: ThesisCollection) => (
    <li key={collection.id} className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid={`thesis-collection-${collection.id}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="flex min-w-0 items-center gap-2 text-base font-semibold text-gray-100 [overflow-wrap:anywhere]">
          <Bookmark aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-300" />
          {collection.name}
          {isDemoCollection(collection) ? (
            <span className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300" data-testid="community-demo-badge">
              {t('research.communityTheses.demoBadge')}
            </span>
          ) : null}
          {/* En las tuyas, quién la ve: privada (solo tú) o pública
              para miembros. En las ajenas ya lo dice la sección. */}
          {collection.mine ? (
            <span className="text-sm font-normal text-gray-400">
              {collection.visibility === 'public'
                ? t('research.communityTheses.public')
                : t('research.communityTheses.private')}
            </span>
          ) : null}
        </p>
        {collection.mine ? (
          <button
            type="button"
            disabled={pending}
            onClick={() => removeCollection(collection.id)}
            aria-label={t('ui.thesisSocial.deleteCollection')}
            className="flex min-h-11 min-w-11 items-center justify-center rounded-lg text-gray-500 hover:text-red-300 disabled:opacity-50"
            data-testid={`thesis-collection-delete-${collection.id}`}
          >
            <Trash2 aria-hidden="true" className="h-4 w-4" />
          </button>
        ) : collection.author ? (
          <span className="text-sm text-gray-400 [overflow-wrap:anywhere]">{t('ui.thesisSocial.byAuthor', { name: collection.author })}</span>
        ) : null}
      </div>
      {collection.description ? (
        <p className="mt-1 text-sm text-gray-400 [overflow-wrap:anywhere]">{collection.description}</p>
      ) : null}
      {collection.items.length === 0 ? (
        <p className="mt-2 text-sm text-gray-500">{t('ui.thesisSocial.emptyCollection')}</p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-2">
          {collection.items.map((item) => (
            <VersionReference
              key={item.company_id} ticker={item.ticker}
              version={item.saved_version} company={!collection.mine}
            />
          ))}
        </div>
      )}
    </li>
  );

  return (
    <section aria-labelledby="thesis-social-inbox-title" data-testid="thesis-social-inbox">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="thesis-social-inbox-title" className="flex items-center gap-2 text-base font-semibold text-gray-100">
          <Bell aria-hidden="true" className="h-4 w-4 shrink-0 text-teal-300" />
          {t('ui.thesisSocial.notifications')}
          {unread > 0 ? (
            <span className="text-sm font-medium text-teal-300">
              {t('ui.thesisSocial.unread', { count: unread })}
            </span>
          ) : null}
        </h2>
        {unread > 0 ? (
          <button
            type="button"
            disabled={pending}
            onClick={markRead}
            className="inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:border-gray-500 disabled:opacity-50"
            data-testid="thesis-notifications-mark-read"
          >
            {t('ui.thesisSocial.markRead')}
          </button>
        ) : null}
      </div>
      {error && changes?.source === overview ? <p className="mt-2 text-sm text-red-300" role="alert">{error}</p> : null}
      {hasDemo ? (
        <p className="mt-3 rounded-lg border border-teal-500/30 bg-teal-500/5 px-3 py-2 text-sm text-gray-300" data-testid="community-demo-notice" role="status">
          {t('research.communityTheses.demoNotice')}
        </p>
      ) : null}
      {notifications.length === 0 ? null : (
        <ul className="mt-3 flex flex-col gap-3">
          {notifications.map((notification) => (
            <li key={notification.id} className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid={`thesis-notification-${notification.id}`}>
              <p className={`text-sm [overflow-wrap:anywhere] ${notification.read || current.readAll ? 'text-gray-400' : 'font-medium text-gray-100'}`}>
                <NotificationTitle item={notification} />
                <span className="ml-2 text-sm text-gray-400">
                  {fmt.formatUserDateTime(notification.created_at)}
                </span>
              </p>
              {notification.body ? (
                <p className="mt-1 line-clamp-3 text-sm leading-6 text-gray-400 [overflow-wrap:anywhere]">{notification.body}</p>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      {overview.subscriptions.length > 0 ? (
        <>
          <h3 className="mt-5 text-base font-semibold text-gray-100">{t('ui.thesisSocial.followedTheses')}</h3>
          <div className="mt-2 flex flex-wrap gap-2">
            {overview.subscriptions.map((subscription) => (
              <VersionReference
                key={subscription.company_id} ticker={subscription.ticker}
                version={subscription.baseline_version} company={false}
              />
            ))}
          </div>
        </>
      ) : null}

      {collections.length > 0 ? (
        <>
          <h3 className="mt-5 text-base font-semibold text-gray-100">{t('ui.thesisSocial.myCollections')}</h3>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">{collections.map(collectionCard)}</ul>
        </>
      ) : null}

      {overview.public_collections.length > 0 ? (
        <>
          <h3 className="mt-5 text-base font-semibold text-gray-100">{t('ui.thesisSocial.publicCollections')}</h3>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">{overview.public_collections.map(collectionCard)}</ul>
        </>
      ) : null}
    </section>
  );
}
