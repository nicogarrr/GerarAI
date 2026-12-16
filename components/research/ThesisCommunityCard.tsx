'use client';

import { useState } from 'react';
import { useThesisMutation } from './useThesisMutation';
import { ThumbsUp, Flag, Heart, Pencil, Trash2, UserPlus, UserCheck } from 'lucide-react';
import { useFormat, useT } from '@/lib/i18n/client';
import {
  castThesisVote,
  createThesisComment,
  deleteThesisComment,
  editThesisComment,
  followCommentAuthor,
  removeThesisVote,
  reportThesisComment,
  type ThesisCommentItem,
  type ThesisCommentsOut,
  type ThesisReportReason,
  type ThesisVotesSummary,
  unfollowCommentAuthor,
} from '@/lib/actions/thesis-community.actions';
import { toggleThesisCommentLike } from '@/lib/actions/thesis-social.actions';
import { updateUsername } from '@/lib/actions/username.actions';
import { USERNAME_REQUIRED_CODE } from '@/lib/auth/username-policy';

const MAX_LEN = 280;

/**
 * Comunidad de la tesis: voto «me resulta útil» y comentarios cortos de
 * titulares. Las reglas las impone el backend (solo holders comentan, 280
 * caracteres, un reporte por tenant); aquí se muestran sus mensajes tal cual.
 * Sin tesis publicada o con el backend caído no se pinta nada: la tesis no
 * cae por la comunidad.
 */
export function ThesisCommunityCard({ ticker, votes, comments }: CommunityProps) {
  // Una respuesta sin la forma esperada no pinta nada.
  const validVotes = votes && typeof votes.vote_count === 'number' && typeof votes.holder_vote_count === 'number' ? votes : null;
  const validComments = comments && Array.isArray(comments.comments) ? comments : null;
  if (!validVotes && !validComments) return null;

  // Un borrador y la confirmación de borrar pertenecen a una única edición
  // y comentario propio, no a la próxima tesis de la misma página.
  const mine = validComments?.comments.find((item) => item?.mine);
  const scope = [ticker, validComments?.thesis_version_id ?? validVotes?.thesis_version_id, mine?.id, mine?.created_at];
  return <ThesisDiscussion key={scope.join(':')} ticker={ticker} votes={validVotes} comments={validComments} />;
}

type CommunityProps = {
  ticker: string;
  votes: ThesisVotesSummary | null;
  comments: ThesisCommentsOut | null;
};

function ThesisDiscussion({ ticker, votes, comments }: CommunityProps) {
  const t = useT();
  const fmt = useFormat();
  // Una respuesta local solo puede modificar la lectura que inició la
  // acción. En un refresco mandan los nuevos datos, incluida la moderación.
  const [voteChange, setVoteChange] = useState<{ source: typeof votes; value: ThesisVotesSummary }>();
  const voteState = voteChange?.source === votes ? voteChange.value : votes;
  const [commentChange, setCommentChange] = useState<{ source: typeof comments; items: ThesisCommentItem[] }>();
  const items = commentChange?.source === comments ? commentChange.items : (comments?.comments ?? []).filter(
    (item) =>
      item &&
      typeof item.id === 'number' &&
      typeof item.author === 'string' &&
      typeof item.body === 'string' &&
      // Lo oculto o retirado de otro nunca se muestra. Lo propio se avisa.
      (item.status === 'visible' || (item.status === 'hidden' && item.mine === true)),
  );
  const setItems = (update: (prev: ThesisCommentItem[]) => ThesisCommentItem[]) => {
    setCommentChange({ source: comments, items: update(items) });
  };
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [reportingId, setReportingId] = useState<number | null>(null);
  const [reportedIds, setReportedIds] = useState<number[]>([]);
  const { pending, error, setError, run, isCurrent } = useThesisMutation();
  // Flujo guiado: la cuenta no tiene nombre público y lo elige aquí mismo
  // (fase 3). El borrador del comentario se conserva y se publica al guardar.
  const [askingUsername, setAskingUsername] = useState(false);
  const [usernameDraft, setUsernameDraft] = useState('');

  const mine = items.find((item) => item.mine) ?? null;

  const fail = (result: { ok: boolean; status?: number | null; message?: string }) => {
    setError(result.status === 401 ? t('ui.thesisCommunity.signIn') : (result.message || t('ui.rootError.unexpected')));
  };

  const toggleVote = () => run(async () => {
    if (!voteState) return;
    const result = voteState.my_vote ? await removeThesisVote(ticker) : await castThesisVote(ticker);
    if (result.ok) setVoteChange({ source: votes, value: result.data });
    else fail(result);
  });

  // 404: el comentario ya no existe o se ocultó mientras mirabas; 422/429 traen su
  // motivo en español desde el backend (uno mismo, sin nombre público, topes).
  const toggleFollow = (item: ThesisCommentItem) => run(async () => {
    const result = item.followed ? await unfollowCommentAuthor(item.id) : await followCommentAuthor(item.id);
    if (result.ok) {
      const followed = result.data.followed === true;
      setItems((prev) => prev.map((entry) => (entry.id === item.id ? { ...entry, followed } : entry)));
    } else if (result.status === 404) {
      setError(t('ui.thesisCommunity.followNotFound'));
    } else {
      fail(result);
    }
  });

  const toggleLike = (item: ThesisCommentItem) => run(async () => {
    const result = await toggleThesisCommentLike(item.id);
    if (result.ok) {
      setItems((prev) => prev.map((entry) => (entry.id === item.id
        ? { ...entry, my_like: result.data.liked, like_count: result.data.like_count }
        : entry)));
    } else {
      fail(result);
    }
  });

  const publishDraft = async () => {
    const body = draft.trim();
    if (!body) return;
    const result = editing
      ? await editThesisComment(ticker, body)
      : await createThesisComment(ticker, body);
    if (result.ok) {
      const saved = result.data;
      setItems((prev) => {
        const rest = prev.filter((item) => item.id !== saved.id && !item.mine);
        // Los motores anteriores devolvían siempre 0 al editar. Solo sustituir
        // el recuento conocido por uno verificado, incluido un cero real.
        const current = editing ? prev.find((item) => item.mine && item.id === saved.id) : null;
        const verified = saved.like_count_verified === true
          && Number.isSafeInteger(saved.like_count) && (saved.like_count ?? -1) >= 0;
        return [...rest, current ? {
          ...saved,
          like_count: verified ? saved.like_count : current.like_count,
          my_like: current.my_like ?? saved.my_like,
        } : saved];
      });
      setDraft('');
      setEditing(false);
      setAskingUsername(false);
    } else if (result.code === USERNAME_REQUIRED_CODE) {
      // No es un error: la acción pide elegir nombre público primero.
      setAskingUsername(true);
    } else {
      fail(result);
    }
  };

  const publish = () => run(publishDraft);

  const saveUsernameAndPublish = () => run(async () => {
    const name = usernameDraft.trim();
    if (!name || !draft.trim()) return;
    const chosen = await updateUsername(name);
    // Cambió la edición o se salió de la página mientras se guardaba el alias.
    if (!isCurrent()) return;
    if (!chosen.ok) {
      // Validador compartido con el alta y ajustes: el mensaje ya viene
      // listo (en uso, no válido...).
      setError(chosen.message);
      return;
    }
    setAskingUsername(false);
    setUsernameDraft('');
    // Ambos pasos comparten el bloqueo; si el segundo falla el alias
    // ya está guardado y solo queda reintentar el comentario.
    await publishDraft();
  });

  const startEdit = () => {
    if (!mine) return;
    setDraft(mine.body);
    setEditing(true);
    setConfirmingDelete(false);
    setError(null);
  };

  const remove = () => run(async () => {
    const result = await deleteThesisComment(ticker);
    if (result.ok) {
      setItems((prev) => prev.filter((item) => !item.mine));
      setConfirmingDelete(false);
      setEditing(false);
      setDraft('');
    } else {
      fail(result);
    }
  });

  const report = (id: number, reason: ThesisReportReason) => run(async () => {
    const result = await reportThesisComment(id, reason);
    if (result.ok) {
      setReportedIds((prev) => [...prev, id]);
      setReportingId(null);
    } else {
      fail(result);
    }
  });

  const REASONS: { key: ThesisReportReason; label: string }[] = [
    { key: 'spam', label: t('ui.thesisCommunity.reasonSpam') },
    { key: 'abuso', label: t('ui.thesisCommunity.reasonAbuse') },
    { key: 'datos_falsos', label: t('ui.thesisCommunity.reasonFalseData') },
    { key: 'datos_personales', label: t('ui.thesisCommunity.reasonPersonalData') },
    { key: 'promesa', label: t('ui.thesisCommunity.reasonReturnPromise') },
    { key: 'otro', label: t('ui.thesisCommunity.reasonOther') },
  ];

  return (
    <section aria-labelledby="thesis-community-title" className="mt-6 rounded-xl border border-gray-800 bg-surface-1 p-4" data-testid="thesis-community">
      <h3 id="thesis-community-title" className="text-sm font-semibold text-gray-100">{t('ui.thesisCommunity.title')}</h3>

      {voteState ? (
        <div className="mt-3" data-testid="thesis-votes">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              aria-pressed={voteState.my_vote === true}
              disabled={pending}
              onClick={toggleVote}
              className={`flex min-h-11 items-center gap-2 rounded-lg border px-4 text-sm font-medium disabled:opacity-50 ${
                voteState.my_vote
                  ? 'border-teal-600 bg-teal-950/40 text-teal-200'
                  : 'border-gray-700 text-gray-200 hover:border-gray-500'
              }`}
              data-testid="thesis-vote-toggle"
            >
              <ThumbsUp aria-hidden="true" className="h-4 w-4" />
              {voteState.my_vote ? t('ui.thesisCommunity.voteDone') : t('ui.thesisCommunity.voteAction')}
            </button>
            <p className="text-sm text-gray-400" data-testid="thesis-vote-count">
              {t('ui.thesisCommunity.voteCount', { count: voteState.vote_count, holders: voteState.holder_vote_count })}
            </p>
          </div>
          <p className="mt-1 text-sm text-gray-500">{t('ui.thesisCommunity.votesLabel')}</p>
          {voteState.few_votes ? (
            <p className="mt-1 text-sm text-gray-400/90" data-testid="thesis-vote-few">{t('ui.thesisCommunity.fewVotes')}</p>
          ) : null}
        </div>
      ) : null}

      {comments ? (
        <div className="mt-4 border-t border-gray-800 pt-3" data-testid="thesis-comments">
          <p className="text-sm text-gray-500">{t('ui.thesisCommunity.commentsLabel')}</p>
          {items.length === 0 ? (
            <p className="mt-2 text-sm text-gray-400" data-testid="thesis-comments-empty">{t('ui.thesisCommunity.empty')}</p>
          ) : (
            <ul className="mt-2 space-y-3" data-testid="thesis-comment-list">
              {items.map((item) => (
                <li key={item.id} className="rounded-lg border border-gray-800/70 p-3" data-testid={`thesis-comment-${item.id}`}>
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-sm text-gray-500">
                    <span className="font-medium text-gray-400">{item.author}</span>
                    <span>
                      {fmt.formatMarketDate(item.created_at, { day: '2-digit', month: '2-digit', year: 'numeric' })}
                      {item.edited ? ` · ${t('ui.thesisCommunity.edited')}` : ''}
                    </span>
                  </div>
                  <p className="mt-1 whitespace-pre-line text-sm text-gray-200">{item.body}</p>
                  {item.mine && item.status === 'hidden' ? (
                    <p className="mt-1 text-sm text-gray-400/90" data-testid="thesis-comment-hidden">{t('ui.thesisCommunity.hiddenMine')}</p>
                  ) : null}
                  {item.mine ? (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {item.status === 'visible' && (item.like_count ?? 0) > 0 ? (
                        <span className="text-sm tabular-nums text-gray-400" data-testid="thesis-comment-own-likes">
                          {t('research.communityTheses.likes', { count: item.like_count ?? 0 })}
                        </span>
                      ) : null}
                      {confirmingDelete ? (
                        <>
                          <span className="text-sm text-gray-400">{t('ui.thesisCommunity.deleteConfirm')}</span>
                          <button
                            type="button"
                            disabled={pending}
                            onClick={remove}
                            className="flex min-h-11 items-center rounded-lg border border-red-800 px-3 text-sm text-red-300 disabled:opacity-50"
                            data-testid="thesis-comment-delete-yes"
                          >
                            {t('ui.thesisCommunity.deleteYes')}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmingDelete(false)}
                            className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                          >
                            {t('ui.thesisCommunity.cancel')}
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            disabled={pending}
                            onClick={startEdit}
                            className="flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm text-gray-400 hover:text-gray-200"
                            data-testid="thesis-comment-edit"
                          >
                            <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
                            {t('ui.thesisCommunity.edit')}
                          </button>
                          <button
                            type="button"
                            disabled={pending}
                            onClick={() => setConfirmingDelete(true)}
                            className="flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm text-gray-400 hover:text-red-300"
                            data-testid="thesis-comment-delete"
                          >
                            <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                            {t('ui.thesisCommunity.delete')}
                          </button>
                        </>
                      )}
                    </div>
                  ) : reportedIds.includes(item.id) ? (
                    <p className="mt-2 text-sm text-gray-500" data-testid={`thesis-comment-reported-${item.id}`}>{t('ui.thesisCommunity.reported')}</p>
                  ) : reportingId === item.id ? (
                    <div className="mt-2" data-testid={`thesis-comment-report-reasons-${item.id}`}>
                      <p className="text-sm text-gray-400">{t('ui.thesisCommunity.reportQuestion')}</p>
                      <div className="mt-1 flex flex-wrap gap-2">
                        {REASONS.map((reason) => (
                          <button
                            key={reason.key}
                            type="button"
                            disabled={pending}
                            onClick={() => report(item.id, reason.key)}
                            className="flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:border-gray-500 disabled:opacity-50"
                          >
                            {reason.label}
                          </button>
                        ))}
                        <button
                          type="button"
                          onClick={() => setReportingId(null)}
                          className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                        >
                          {t('ui.thesisCommunity.cancel')}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {item.status === 'visible' ? (
                        <button
                          type="button"
                          aria-pressed={item.my_like === true}
                          aria-label={t(item.my_like ? 'ui.thesisSocial.liked' : 'ui.thesisSocial.like')}
                          disabled={pending}
                          onClick={() => toggleLike(item)}
                          className={`flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-lg border px-3 text-sm font-medium disabled:opacity-50 ${
                            item.my_like
                              ? 'border-teal-600 bg-teal-950/40 text-teal-200'
                              : 'border-gray-700 text-gray-200 hover:border-gray-500'
                          }`}
                          data-testid={`thesis-comment-like-${item.id}`}
                        >
                          <Heart aria-hidden="true" className="h-4 w-4" />
                          {item.my_like ? t('ui.thesisSocial.liked') : t('ui.thesisSocial.like')}
                          {(item.like_count ?? 0) > 0 ? <span className="tabular-nums">{item.like_count}</span> : null}
                        </button>
                      ) : null}
                      {item.status === 'visible' && (item.followed || item.can_follow !== false) ? (
                        <button
                          type="button"
                          aria-pressed={item.followed === true}
                          aria-label={t(item.followed ? 'ui.thesisCommunity.unfollowAria' : 'ui.thesisCommunity.followAria', { name: item.author })}
                          disabled={pending}
                          onClick={() => toggleFollow(item)}
                          className={`flex min-h-11 min-w-11 items-center justify-center gap-1 rounded-lg border px-3 text-sm font-medium disabled:opacity-50 ${
                            item.followed
                              ? 'border-teal-600 bg-teal-950/40 text-teal-200'
                              : 'border-gray-700 text-gray-200 hover:border-gray-500'
                          }`}
                          data-testid={`thesis-comment-follow-${item.id}`}
                        >
                          {item.followed ? <UserCheck aria-hidden="true" className="h-4 w-4" /> : <UserPlus aria-hidden="true" className="h-4 w-4" />}
                          {item.followed ? t('ui.thesisCommunity.following') : t('ui.thesisCommunity.follow')}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => setReportingId(item.id)}
                        className="flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm text-gray-500 hover:text-gray-300"
                        data-testid={`thesis-comment-report-${item.id}`}
                      >
                        <Flag aria-hidden="true" className="h-3.5 w-3.5" />
                        {t('ui.thesisCommunity.report')}
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}

          {askingUsername ? (
            <div className="mt-3 rounded-lg border border-gray-700 p-3" data-testid="thesis-username-form">
              <label htmlFor="thesis-username-input" className="text-sm font-medium text-gray-200">
                {t('ui.thesisCommunity.usernameNeeded')}
              </label>
              <input
                id="thesis-username-input"
                type="text"
                readOnly={pending}
                value={usernameDraft}
                maxLength={20}
                autoComplete="off"
                onChange={(event) => setUsernameDraft(event.target.value)}
                placeholder={t('auth.signUp.usernamePlaceholder')}
                className="mt-2 w-full rounded-lg border border-gray-700 bg-transparent p-3 text-base text-gray-100 placeholder:text-gray-500 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-sm"
                data-testid="thesis-username-input"
              />
              <p className="mt-1 text-sm text-gray-500" data-testid="thesis-username-hint">{t('auth.signUp.usernameHint')}</p>
              <div className="mt-2 flex items-center justify-end gap-2">
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => { setAskingUsername(false); setUsernameDraft(''); setError(null); }}
                  className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                >
                  {t('ui.thesisCommunity.cancel')}
                </button>
                <button
                  type="button"
                  disabled={pending || !usernameDraft.trim() || !draft.trim()}
                  onClick={saveUsernameAndPublish}
                  className="flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
                  data-testid="thesis-username-save"
                >
                  {t('ui.thesisCommunity.saveAndPublish')}
                </button>
              </div>
            </div>
          ) : null}

          <div className="mt-3" data-testid="thesis-comment-form">
            <label htmlFor="thesis-comment-body" className="sr-only">{t('ui.thesisCommunity.placeholder')}</label>
            <textarea
              id="thesis-comment-body"
              readOnly={pending}
              value={draft}
              maxLength={MAX_LEN}
              rows={3}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={t('ui.thesisCommunity.placeholder')}
              className="w-full rounded-lg border border-gray-700 bg-transparent p-3 text-base text-gray-100 placeholder:text-gray-500 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-sm"
            />
            <div className="mt-1 flex items-center justify-between gap-3">
              <p className="text-sm text-gray-500">
                {t('ui.thesisCommunity.onlyHolders')}
                <span className="ml-2 tabular-nums" data-testid="thesis-comment-counter">{draft.trim().length}/{MAX_LEN}</span>
              </p>
              <div className="flex items-center gap-2">
                {editing ? (
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => { setEditing(false); setDraft(''); }}
                    className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                  >
                    {t('ui.thesisCommunity.cancel')}
                  </button>
                ) : null}
                <button
                  type="button"
                  disabled={pending || draft.trim().length === 0}
                  onClick={publish}
                  className="flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
                  data-testid="thesis-comment-publish"
                >
                  {editing ? t('ui.thesisCommunity.save') : t('ui.thesisCommunity.publish')}
                </button>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {error ? (
        <p role="alert" className="mt-3 text-sm text-red-300" data-testid="thesis-community-error">{error}</p>
      ) : null}
    </section>
  );
}
