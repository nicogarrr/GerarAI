'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useThesisMutation } from './useThesisMutation';

import {
  copyCommunityList, createSharedList, getCommunityLists, getMySharedLists, revokeSharedList,
  type SharedList,
} from '@/lib/actions/shared-lists.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { isCommunityDemoAuthor, isCommunityDemoTitle } from '@/lib/research/community-demo';
import { investorProfileHref } from '@/lib/research/investor-profile-href';
import { InfoTip } from '@/components/ui/info-tip';

const input = 'min-h-11 w-full rounded-lg border border-gray-700 bg-surface-0 px-3 text-base text-gray-100 placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400';
const primary = 'inline-flex min-h-11 items-center justify-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50';
const ghost = 'inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:border-teal-500/40 hover:text-teal-200 disabled:opacity-50';

function ListRow({ list, onRevoke, onCopy, busy }: {
  list: SharedList;
  busy?: boolean;
  onRevoke?: (id: number) => void;
  onCopy?: (id: number) => void;
}) {
  const t = useT();
  const f = useFormat();
  const total = list.items_total ?? list.items.length;
  // En modo demo la lista se ve, pero etiquetada: nunca como lista real
  // de un miembro (mismo predicado que tesis, perfiles y foro).
  const demo = isCommunityDemoAuthor(list.author)
    || isCommunityDemoTitle(list.title)
    || isCommunityDemoTitle(list.description);
  return (
    <li className="rounded-xl border border-gray-800 bg-surface-1 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="min-w-0 text-base font-semibold text-gray-100 [overflow-wrap:anywhere]">{list.title}</span>
          {demo ? (
            <span className="inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 text-sm font-semibold uppercase tracking-wide text-teal-300" data-testid="community-demo-badge">
              {t('research.communityTheses.demoBadge')}
            </span>
          ) : null}
        </span>
        <span className="text-sm text-gray-400 [overflow-wrap:anywhere]">
          {list.kind === 'model'
            ? t('research.sharedLists.kindModelBadge')
            : t('research.sharedLists.kindWatchlistBadge')}
          {' · '}{t('research.sharedLists.itemsCount', { count: f.formatNumber(total) })}
          {/* En tus listas, «de @ti» enlazando a tu perfil es ruido. */}
          {!list.mine && list.author && (
            <>
              {' · '}
              <Link href={investorProfileHref(list.author)} prefetch={false}
                className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200">
                {t('research.sharedLists.byAuthor', { author: list.author })}
              </Link>
            </>
          )}
        </span>
      </div>
      {list.description && (
        <p className="mt-1 text-sm text-gray-400 [overflow-wrap:anywhere]">{list.description}</p>
      )}
      <p className="mt-2 text-sm text-gray-300 [overflow-wrap:anywhere]">
        {list.items.slice(0, 8).map((item) => item.weight_pct !== null
          && item.weight_pct !== undefined
          ? `${item.symbol} ${t('research.sharedLists.weight', {
            weight: f.formatNumber(item.weight_pct, { maximumFractionDigits: 1 }),
          })}`
          : item.symbol).join(' · ')}
        {total > 8 ? ` · +${f.formatNumber(total - 8)}` : ''}
      </p>
      {onCopy && !list.mine && (
        <div className="mt-2">
          <button type="button" className={ghost} disabled={busy}
            data-testid={`shared-list-copy-${list.id}`}
            onClick={() => onCopy(list.id)}>
            {t('research.sharedLists.copyToWatchlist')}
          </button>
        </div>
      )}
      {onRevoke && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-sm text-gray-400">
            {list.revoked
              ? t('research.sharedLists.revoked')
              : t('research.sharedLists.active')}
            {/* Quién la ve, sin abrir nada: solo enlace (sin cuenta) o
                biblioteca de Comunidad (miembros). */}
            {' · '}{list.visibility === 'community'
              ? t('research.sharedLists.visibilityCommunity')
              : t('research.sharedLists.visibilityLink')}
          </span>
          {!list.revoked && (
            <button type="button" className={ghost} disabled={busy} onClick={() => onRevoke(list.id)}>
              {t('research.sharedLists.revoke')}
            </button>
          )}
        </div>
      )}
    </li>
  );
}

export function SharedListsPanel({ canPublish = true, hideUsernameHint = false }: { canPublish?: boolean; hideUsernameHint?: boolean }) {
  const t = useT();
  // undefined = cargando, null = no disponible, [] = vacio de verdad:
  // antes al cargar ya se leia «aun no has compartido ninguna lista».
  const [mine, setMine] = useState<SharedList[] | null | undefined>(undefined);
  const [library, setLibrary] = useState<SharedList[] | null | undefined>(undefined);
  const [kind, setKind] = useState<'watchlist' | 'model'>('model');
  const [visibility, setVisibility] = useState<'link' | 'community'>('link');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [created, setCreated] = useState<{ id: number; url: string } | null>(null);
  const link = created?.url;
  const [notice, setNotice] = useState<string | null>(null);
  const { pending: busy, error, setError, run } = useThesisMutation();
  const generation = useRef<symbol | null>(null);

  const refresh = useCallback(async () => {
    const id = Symbol();
    generation.current = id;
    const [own, shared] = await Promise.allSettled([getMySharedLists(), getCommunityLists()]);
    if (generation.current !== id) return;
    const rows = own.status === 'fulfilled' && own.value.ok ? own.value.data : null;
    setMine(rows);
    setLibrary(shared.status === 'fulfilled' && shared.value.ok ? shared.value.data : null);
    setCreated((current) => current && rows?.some((row) => row.id === current.id && row.revoked) ? null : current);
  }, []);

  useEffect(() => {
    void refresh();
    return () => { generation.current = null; };
  }, [refresh]);

  const create = () => run(async () => {
    if (!title.trim()) return;
    setNotice(null);
    const result = await createSharedList({
      kind, title: title.trim(), description: description.trim(), visibility,
    });
    if (!result.ok || !result.data.token) {
      setError((!result.ok && result.message) || t('research.sharedLists.unavailable'));
      return;
    }
    setCreated({ id: result.data.id, url: `${window.location.origin}/l/${result.data.token}` });
    setNotice(t('research.sharedLists.created'));
    setTitle('');
    setDescription('');
    await refresh();
  });

  const copy = (id: number) => run(async () => {
    setNotice(null);
    const result = await copyCommunityList(id);
    if (!result.ok) {
      setError(result.message || t('research.sharedLists.unavailable'));
      return;
    }
    // Copiar dos veces no duplica: el aviso dice cuántos ya seguías.
    setNotice(t('research.sharedLists.copiedToWatchlist', {
      added: result.data.added, already: result.data.already,
    }));
  });

  const revoke = (id: number) => run(async () => {
    setNotice(null);
    // Retirar solo el enlace correspondiente. Si se corta la respuesta,
    // tampoco sabemos si sigue vigente: no ofrecerlo para copiar.
    setCreated((current) => current?.id === id ? null : current);
    const result = await revokeSharedList(id);
    if (!result.ok) {
      setError(result.message || t('research.sharedLists.unavailable'));
      return;
    }
    await refresh();
  });

  // La biblioteca trae también tus listas de comunidad: repetirlas bajo
  // «Biblioteca» cuando ya van en «Tus listas» era la misma tarjeta dos
  // veces. Aquí solo van las de otros miembros.
  const libraryRows = Array.isArray(library)
    ? library.filter((list) => !list.mine) : library;
  // Ambas listas vacias de verdad: una sola linea de vacio, no dos
  // subsecciones («Mis listas» + «Biblioteca») diciendo lo mismo.
  const bothEmpty = Array.isArray(mine) && mine.length === 0
    && Array.isArray(libraryRows) && libraryRows.length === 0;
  // Una subsección vacía junto a la otra con contenido es ruido: el alta
  // plegada de arriba ya es el siguiente paso para compartir la tuya, y
  // tus listas ya se ven sin anunciar que no hay de otros.
  const hideMine = Array.isArray(mine) && mine.length === 0
    && Array.isArray(libraryRows) && libraryRows.length > 0;
  const hideLibrary = Array.isArray(libraryRows) && libraryRows.length === 0
    && Array.isArray(mine) && mine.length > 0;
  const hasDemo = [...(Array.isArray(mine) ? mine : []),
    ...(Array.isArray(libraryRows) ? libraryRows : [])].some((list) =>
    isCommunityDemoAuthor(list.author) || isCommunityDemoTitle(list.title)
    || isCommunityDemoTitle(list.description));

  return (
    <section aria-labelledby="shared-lists-title" className="space-y-4" data-testid={bothEmpty ? 'shared-lists-empty-collapsed' : undefined}>
      <div>
        <h2 id="shared-lists-title" className="flex items-center gap-1 text-base font-semibold text-gray-100">
          {t('research.sharedLists.title')}
          <InfoTip label={t('research.sharedLists.title')}><p>{t('research.sharedLists.description')}</p></InfoTip>
        </h2>
      </div>
      {/* Sin nombre de usuario no se puede publicar una lista: se dice
          aquí mismo (el formulario para elegirlo está arriba en
          Comunidad) en vez de dejar un alta que fallaría al enviar.
          Con nombre, el alta va plegada: sin listas, el formulario
          abierto era media Comunidad. */}
      {!canPublish ? (
        // En Comunidad el aviso ya va con el formulario de nombre de
        // usuario de arriba: repetirlo aquí duplicaba el mismo texto.
        hideUsernameHint ? null : (
        <p className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-3 text-sm text-gray-400" data-testid="shared-lists-username-needed">
          {t('research.sharedLists.usernameNeeded')}{' '}
          <Link className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200" href="#community-username">
            {t('research.sharedLists.usernameNeededLink')}
          </Link>
        </p>
        )
      ) : (
      <details className="rounded-xl border border-gray-800 bg-surface-1 px-4 py-2" data-testid="shared-lists-create-details">
        <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300 hover:text-teal-200">
          {t('research.sharedLists.create')}
        </summary>
      <form
        className="space-y-3 pb-2 pt-1"
        onSubmit={(event) => { event.preventDefault(); void create(); }}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm text-gray-300">
            {t('research.sharedLists.titleLabel')}
            <input
              className={input} readOnly={busy} value={title} maxLength={120} required
              placeholder={t('research.sharedLists.titlePlaceholder')}
              onChange={(event) => setTitle(event.target.value)}
            />
          </label>
          <label className="text-sm text-gray-300">
            {t('research.sharedLists.descriptionLabel')}
            <input
              className={input} readOnly={busy} value={description} maxLength={280}
              onChange={(event) => setDescription(event.target.value)}
            />
          </label>
        </div>
        <div className="flex flex-wrap gap-4 text-sm text-gray-300">
          <label className="inline-flex min-h-11 items-center gap-2">
            <input type="radio" disabled={busy} name="list-kind" checked={kind === 'model'}
              onChange={() => setKind('model')} />
            {t('research.sharedLists.kindModel')}
          </label>
          <label className="inline-flex min-h-11 items-center gap-2">
            <input type="radio" disabled={busy} name="list-kind" checked={kind === 'watchlist'}
              onChange={() => setKind('watchlist')} />
            {t('research.sharedLists.kindWatchlist')}
          </label>
          <label className="inline-flex min-h-11 items-center gap-2">
            <input type="radio" disabled={busy} name="list-visibility" checked={visibility === 'link'}
              onChange={() => setVisibility('link')} />
            {t('research.sharedLists.visibilityLink')}
          </label>
          <label className="inline-flex min-h-11 items-center gap-2">
            <input type="radio" disabled={busy} name="list-visibility" checked={visibility === 'community'}
              onChange={() => setVisibility('community')} />
            {t('research.sharedLists.visibilityCommunity')}
          </label>
        </div>
        <button type="submit" className={primary} disabled={busy || !title.trim()}>
          {t('research.sharedLists.create')}
        </button>
        {link && (
          <div className="flex flex-wrap items-center gap-2">
            <Link href={link} prefetch={false}
              className="min-w-0 break-all text-sm text-teal-300 underline">
              {link}
            </Link>
            <button
              type="button" className={ghost} disabled={busy}
              onClick={async () => {
                // En móvil el portapapeles falla a menudo: no se
                // anuncia «copiado» si no se ha copiado nada.
                try {
                  await navigator.clipboard.writeText(link);
                  setNotice(t('research.sharedLists.copied'));
                } catch {
                  setNotice(t('researchShared.blockActions.copyFailed'));
                }
              }}
            >
              {t('research.sharedLists.copyLink')}
            </button>
            <Link href={link} prefetch={false} className={ghost}>
              {t('research.sharedLists.openList')}
            </Link>
          </div>
        )}
      </form>
      </details>
      )}

      {mine === null || library === null ? (
        <button type="button" className={ghost} disabled={busy} onClick={() => void run(refresh)}>
          {t('common.actions.retry')}
        </button>
      ) : null}
      {error ? <p role="alert" className="text-sm text-red-300">{error}</p> : null}
      {notice && (
        <p className="text-sm text-teal-300" data-testid="shared-lists-notice" role="status">{notice}</p>
      )}
      {hasDemo ? (
        <p className="rounded-lg border border-teal-500/30 bg-teal-500/5 px-3 py-2 text-sm text-gray-300" data-testid="community-demo-notice" role="status">
          {t('research.communityTheses.demoNotice')}
        </p>
      ) : null}
      {bothEmpty ? (
        <p className="text-sm text-gray-400">{t('research.sharedLists.emptyMine')}</p>
      ) : (<>
      {!hideMine && (
      <div>
        <h3 className="text-sm font-semibold text-gray-100">
          {t('research.sharedLists.mine')}
        </h3>
        {mine === undefined ? (
          <p className="mt-2 text-sm text-gray-400" role="status">{t('common.states.loading')}</p>
        ) : mine === null ? (
          <p className="mt-2 text-sm text-gray-400" role="status">{t('research.sharedLists.unavailable')}</p>
        ) : mine.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {t('research.sharedLists.emptyMine')}
          </p>
        ) : (
          <ul className="mt-2 grid gap-3">
            {mine.map((list) => (
              <ListRow key={list.id} list={list} busy={busy} onRevoke={(id) => void revoke(id)} />
            ))}
          </ul>
        )}
      </div>
      )}

      {!hideLibrary && (
      <div>
        <h3 className="text-sm font-semibold text-gray-100">
          {t('research.sharedLists.library')}
        </h3>
        {libraryRows === undefined ? (
          <p className="mt-2 text-sm text-gray-400" role="status">{t('common.states.loading')}</p>
        ) : libraryRows === null ? (
          <p className="mt-2 text-sm text-gray-400" role="status">{t('research.sharedLists.unavailable')}</p>
        ) : libraryRows.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">
            {t('research.sharedLists.libraryEmpty')}
          </p>
        ) : (
          <ul className="mt-2 grid gap-3">
            {libraryRows.map((list) => (
              <ListRow key={list.id} list={list} busy={busy}
                onCopy={(id) => void copy(id)} />
            ))}
          </ul>
        )}
      </div>
      )}
      </>)}
    </section>
  );
}
