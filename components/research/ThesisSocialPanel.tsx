'use client';

import { useState } from 'react';
import { useThesisMutation } from './useThesisMutation';
import { Bell, BellRing, Bookmark, BookmarkCheck, GitFork, History, Lightbulb } from 'lucide-react';
import { useFormat, useT } from '@/lib/i18n/client';
import {
  addThesisToCollection,
  createThesisCollection,
  createThesisProposal,
  decideThesisProposal,
  forkThesis,
  removeThesisFromCollection,
  subscribeThesisUpdates,
  unsubscribeThesisUpdates,
  type ThesisSocialState,
} from '@/lib/actions/thesis-social.actions';

const CHIP = 'flex min-h-11 items-center gap-2 rounded-lg border px-3 text-sm font-medium disabled:opacity-50';
const CHIP_OFF = 'border-gray-700 text-gray-200 hover:border-gray-500';
const CHIP_ON = 'border-teal-600 bg-teal-950/40 text-teal-200';
const INPUT = 'min-h-11 w-full rounded-lg border border-gray-700 bg-transparent px-3 text-base text-gray-100 sm:text-sm';

/**
 * Social de la tesis publicada: seguir actualizaciones, guardarla en
 * colecciones, fork a borrador propio, propuestas de mejora e historial
 * de versiones con su actividad. Comentarios, voto y seguir autores van
 * en ThesisCommunityCard, justo encima.
 */
export function ThesisSocialPanel({
  ticker,
  state,
}: {
  ticker: string;
  state: ThesisSocialState | null;
}) {
  if (!state || typeof state.version !== 'number' || !Array.isArray(state.history)
    || !Array.isArray(state.collections) || !Array.isArray(state.proposals)) return null;

  // No arrastrar propuestas ni el permiso de publicar una colección a otra edición.
  return <SocialPanelContent key={`${ticker}:${state.thesis_version_id}`} ticker={ticker} state={state} />;
}

function SocialPanelContent({ ticker, state }: { ticker: string; state: ThesisSocialState }) {
  const t = useT();
  const fmt = useFormat();
  // Los cambios locales complementan una única lectura. Cuando App Router
  // trae datos nuevos prevalecen los permisos y las propuestas actuales.
  const [change, setChange] = useState<{ source: ThesisSocialState; value: ThesisSocialState; notice: string | null }>();
  const current = change?.source === state ? change : null;
  const view = current?.value ?? state;
  const { subscribed, collections, fork, proposals } = view;
  const patch = (updates: Partial<ThesisSocialState>, notice: string | null = null) =>
    setChange({ source: state, value: { ...view, ...updates }, notice });
  const [newCollection, setNewCollection] = useState('');
  const [makePublic, setMakePublic] = useState(false);
  const [proposalTitle, setProposalTitle] = useState('');
  const [proposalBody, setProposalBody] = useState('');
  const { pending, error, setError, run, isCurrent } = useThesisMutation();

  const mutate = (call: () => Promise<{ ok: boolean; status?: number | null; message?: string }>) =>
    run(async () => {
      patch({});
      const result = await call();
      if (!result.ok) {
        setError(result.status === 401 ? t('ui.thesisSocial.signIn') : (result.message || t('ui.rootError.unexpected')));
      }
    });

  const toggleSubscription = () => mutate(async () => {
    const result = subscribed
      ? await unsubscribeThesisUpdates(ticker)
      : await subscribeThesisUpdates(ticker);
    if (result.ok) patch({ subscribed: result.data.subscribed });
    return result;
  });

  const toggleCollection = (id: number, contains: boolean) => mutate(async () => {
    const result = contains
      ? await removeThesisFromCollection(ticker, id)
      : await addThesisToCollection(ticker, id);
    if (result.ok) {
      patch({ collections: collections.map((row) => (row.id === id ? { ...row, contains: !contains } : row)) });
    }
    return result;
  });

  const createCollection = () => mutate(async () => {
    const name = newCollection.trim();
    if (!name) return { ok: false, message: t('ui.thesisSocial.collectionName') };
    const result = await createThesisCollection(name, '', makePublic ? 'public' : 'private');
    if (result.ok && isCurrent()) {
      // Crear y añadir son dos operaciones distintas. Si la segunda falla,
      // la colección ya existe: se reintenta desde su botón y no se duplica.
      const { id, name, visibility } = result.data;
      const created = [...collections, { id, name, visibility, contains: false }];
      patch({ collections: created });
      setNewCollection('');
      setMakePublic(false);
      const added = await addThesisToCollection(ticker, id);
      if (!added.ok) return added;
      patch({ collections: created.map((row) => row.id === id ? { ...row, contains: true } : row) });
    }
    return result;
  });

  const doFork = () => mutate(async () => {
    const result = await forkThesis(ticker);
    if (result.ok) {
      const { fork_thesis_version_id, source_version } = result.data;
      patch({ fork: { fork_thesis_version_id, source_version } }, t('ui.thesisSocial.forked', { version: source_version }));
    }
    return result;
  });

  const sendProposal = () => mutate(async () => {
    const result = await createThesisProposal(ticker, proposalTitle.trim(), proposalBody.trim());
    if (result.ok) {
      patch({ proposals: [result.data, ...proposals] });
      setProposalTitle('');
      setProposalBody('');
    }
    return result;
  });

  const decide = (id: number, action: 'accept' | 'reject') => mutate(async () => {
    const result = await decideThesisProposal(id, action, '');
    if (result.ok) {
      patch({ proposals: proposals.map((row) => (row.id === id ? result.data : row)) });
    }
    return result;
  });

  const statusLabel = (status: string) => status === 'accepted'
    ? t('ui.thesisSocial.proposalAccepted')
    : status === 'rejected'
      ? t('ui.thesisSocial.proposalRejected')
      : t('ui.thesisSocial.proposalPending');

  return (
    <section aria-labelledby="thesis-social-title" className="mt-6 rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="thesis-social">
      <h3 id="thesis-social-title" className="text-sm font-semibold text-gray-100">
        {t('ui.thesisSocial.title')}
      </h3>
      {error && current ? <p className="mt-2 text-sm text-red-300" role="alert">{error}</p> : null}
      {current?.notice ? <p className="mt-2 text-sm text-teal-300" role="status">{current.notice}</p> : null}

      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="button"
          aria-pressed={subscribed}
          disabled={pending}
          onClick={toggleSubscription}
          className={`${CHIP} ${subscribed ? CHIP_ON : CHIP_OFF}`}
          data-testid="thesis-social-subscribe"
        >
          {subscribed ? <BellRing aria-hidden="true" className="h-4 w-4" /> : <Bell aria-hidden="true" className="h-4 w-4" />}
          {subscribed ? t('ui.thesisSocial.subscribed') : t('ui.thesisSocial.subscribe')}
        </button>
        <button
          type="button"
          disabled={pending || fork !== null}
          onClick={doFork}
          className={`${CHIP} ${fork ? CHIP_ON : CHIP_OFF}`}
          data-testid="thesis-social-fork"
        >
          <GitFork aria-hidden="true" className="h-4 w-4" />
          {fork
            ? t('ui.thesisSocial.forkExists', { version: fork.source_version })
            : t('ui.thesisSocial.fork')}
        </button>
      </div>

      <div className="mt-4 border-t border-gray-800 pt-3" data-testid="thesis-social-collections">
        <p className="text-sm text-gray-400">{t('ui.thesisSocial.collections')}</p>
        {collections.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">{t('ui.thesisSocial.noCollections')}</p>
        ) : (
          <div className="mt-2 flex flex-wrap gap-2">
            {collections.map((collection) => (
              <button
                key={collection.id}
                type="button"
                aria-pressed={collection.contains}
                aria-label={collection.contains
                  ? t('ui.thesisSocial.removeFrom', { name: collection.name })
                  : `${t('ui.thesisSocial.saveTo')} ${collection.name}`}
                disabled={pending}
                onClick={() => toggleCollection(collection.id, collection.contains)}
                className={`${CHIP} max-w-full [overflow-wrap:anywhere] ${collection.contains ? CHIP_ON : CHIP_OFF}`}
                data-testid={`thesis-social-collection-${collection.id}`}
              >
                {collection.contains
                  ? <BookmarkCheck aria-hidden="true" className="h-4 w-4" />
                  : <Bookmark aria-hidden="true" className="h-4 w-4" />}
                {collection.contains
                  ? t('ui.thesisSocial.savedIn', { name: collection.name })
                  : collection.name}
              </button>
            ))}
          </div>
        )}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <label htmlFor="thesis-social-new-collection" className="sr-only">
            {t('ui.thesisSocial.collectionName')}
          </label>
          <input
            id="thesis-social-new-collection"
            type="text"
            readOnly={pending}
            value={newCollection}
            maxLength={80}
            onChange={(event) => setNewCollection(event.target.value)}
            placeholder={t('ui.thesisSocial.collectionName')}
            className={`${INPUT} max-w-xs`}
          />
          <label className="flex min-h-11 items-center gap-2 text-sm text-gray-300">
            <input
              type="checkbox"
              checked={makePublic}
              disabled={pending}
              onChange={(event) => setMakePublic(event.target.checked)}
              className="h-4 w-4"
            />
            {t('ui.thesisSocial.makePublic')}
          </label>
          <button
            type="button"
            disabled={pending || !newCollection.trim()}
            onClick={createCollection}
            className={`${CHIP} ${CHIP_OFF}`}
            data-testid="thesis-social-create-collection"
          >
            {t('ui.thesisSocial.createCollection')}
          </button>
        </div>
      </div>

      <div className="mt-4 border-t border-gray-800 pt-3" data-testid="thesis-social-proposals">
        <p className="flex items-center gap-2 text-sm text-gray-400">
          <Lightbulb aria-hidden="true" className="h-4 w-4" />
          {t('ui.thesisSocial.proposals')}
        </p>
        {proposals.length > 0 ? (
          <ul className="mt-2 space-y-3">
            {proposals.map((proposal) => (
              <li key={proposal.id} className="rounded-lg border border-gray-800/70 p-3" data-testid={`thesis-proposal-${proposal.id}`}>
                <p className="text-sm font-medium text-gray-100 [overflow-wrap:anywhere]">
                  {proposal.title}
                  <span className="ml-2 text-sm text-gray-400">
                    {statusLabel(proposal.status)} · {proposal.author}
                  </span>
                </p>
                <p className="mt-1 whitespace-pre-line text-sm text-gray-300 [overflow-wrap:anywhere]">{proposal.body}</p>
                {proposal.decision_note ? (
                  <p className="mt-1 text-sm text-gray-400">{proposal.decision_note}</p>
                ) : null}
                {proposal.can_decide && proposal.status === 'pending' ? (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={pending}
                      onClick={() => decide(proposal.id, 'accept')}
                      className={`${CHIP} ${CHIP_ON}`}
                      data-testid={`thesis-proposal-accept-${proposal.id}`}
                    >
                      {t('ui.thesisSocial.accept')}
                    </button>
                    <button
                      type="button"
                      disabled={pending}
                      onClick={() => decide(proposal.id, 'reject')}
                      className={`${CHIP} ${CHIP_OFF}`}
                      data-testid={`thesis-proposal-reject-${proposal.id}`}
                    >
                      {t('ui.thesisSocial.reject')}
                    </button>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
        <div className="mt-3 space-y-2">
          <label htmlFor="thesis-proposal-title" className="sr-only">{t('ui.thesisSocial.proposalTitle')}</label>
          <input
            id="thesis-proposal-title"
            type="text"
            readOnly={pending}
            value={proposalTitle}
            maxLength={120}
            onChange={(event) => setProposalTitle(event.target.value)}
            placeholder={t('ui.thesisSocial.proposalTitle')}
            className={INPUT}
          />
          <label htmlFor="thesis-proposal-body" className="sr-only">{t('ui.thesisSocial.propose')}</label>
          <textarea
            id="thesis-proposal-body"
            readOnly={pending}
            value={proposalBody}
            maxLength={2000}
            rows={3}
            onChange={(event) => setProposalBody(event.target.value)}
            placeholder={t('ui.thesisSocial.proposalBody')}
            className="w-full rounded-lg border border-gray-700 bg-transparent px-3 py-2 text-base text-gray-100 sm:text-sm"
          />
          <button
            type="button"
            disabled={pending || !proposalTitle.trim() || !proposalBody.trim()}
            onClick={sendProposal}
            className={`${CHIP} ${CHIP_OFF}`}
            data-testid="thesis-social-send-proposal"
          >
            {t('ui.thesisSocial.sendProposal')}
          </button>
        </div>
      </div>

      {state.history.length > 0 ? (
        <div className="mt-4 border-t border-gray-800 pt-3" data-testid="thesis-social-history">
          <p className="flex items-center gap-2 text-sm text-gray-400">
            <History aria-hidden="true" className="h-4 w-4" />
            {t('ui.thesisSocial.history')}
          </p>
          <ul className="mt-2 space-y-1">
            {state.history.map((row) => (
              <li key={row.thesis_version_id} className="flex flex-wrap items-baseline gap-x-2 text-sm text-gray-300 [overflow-wrap:anywhere]">
                <span>
                  {t('ui.thesisSocial.historyRow', {
                    version: row.version, votes: row.votes, comments: row.comments,
                    forks: row.forks, proposals: row.proposals,
                  })}
                </span>
                <span className="text-sm text-gray-400">
                  {fmt.formatMarketDate(row.created_at, { day: '2-digit', month: '2-digit', year: 'numeric' })}
                  {row.current ? ` · ${t('ui.thesisSocial.current')}` : ''}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
