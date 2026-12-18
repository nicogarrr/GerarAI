'use client';

import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Flag, MessageCircle, RefreshCw, Reply, ThumbsUp, Trash2, UserCheck, UserPlus } from 'lucide-react';

import {
  deleteCompanyPost, followForumAuthor, getCompanyForum, getCompanyForumAtPost, publishCompanyPost, reportCompanyPost,
  toggleHelpfulCompanyPost, unfollowForumAuthor,
  type ForumFeed, type ForumPost, type ForumPreview,
} from '@/lib/actions/company-forum.actions';
import type { CommunityWrite, ThesisReportReason } from '@/lib/actions/thesis-community.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { EmptyState } from '@/components/ui/empty-state';
import UsernameForm from '@/components/settings/UsernameForm';
import { safeHttpUrl } from '@/lib/safe-http-url';
import { isCommunityDemoAuthor, isCommunityDemoBody } from '@/lib/research/community-demo';

const action = 'inline-flex min-h-11 items-center gap-1.5 rounded-lg px-2 text-sm text-gray-300 hover:bg-surface-2 hover:text-teal-200 disabled:opacity-50';
const primary = 'inline-flex min-h-11 items-center justify-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50';

type Props = { ticker: string; initial: CommunityWrite<ForumFeed>; username: string | null; selectedId?: number | null };
type Prompt = { kind: 'delete' | 'report'; id: number };

/** La identidad y el contenido de cada cita proceden del motor, no del borrador. */
export function CompanyForum({ ticker, initial, username: initialUsername, selectedId }: Props) {
  const t = useT();
  // Elegido aquí mismo sin salir del foro: al guardarlo se desbloquea
  // publicar conservando el borrador (antes mandaba a Ajustes y se perdía).
  const [username, setUsername] = useState(initialUsername);
  const [feed, setFeed] = useState(initial.ok ? initial.data : null);
  const [draft, setDraft] = useState('');
  const [attachThesis, setAttachThesis] = useState(false);
  const [evidenceUrl, setEvidenceUrl] = useState('');
  const [target, setTarget] = useState<ForumPreview | null>(null);
  const [prompt, setPrompt] = useState<Prompt | null>(null);
  const [error, setError] = useState<string | null>(initial.ok ? null : initial.message);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const editor = useRef<HTMLTextAreaElement>(null);
  const top = useRef<HTMLDivElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (error || notice) feedback.current?.scrollIntoView?.({ block: 'nearest' });
  }, [error, notice]);
  const parent = feed?.parent ?? null;
  const replying = target ?? parent;
  // Leer desde Comunidad no significa responder. Solo una acción expresa
  // del lector cambia el destino del borrador.
  const selected = !parent && selectedId ? feed?.posts.find(post => post.id === selectedId && !post.hidden) : null;
  const posts = selected ? feed?.posts.filter(post => post.id !== selected.id) : feed?.posts;
  const focusCard = useRef<HTMLDivElement>(null);
  const showingSelected = Boolean(selected);
  useEffect(() => {
    if (showingSelected) focusCard.current?.focus();
  }, [showingSelected, selectedId]);

  async function run(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await task();
    } catch {
      setError(t('research.forum.failure'));
    } finally {
      setBusy(false);
    }
  }

  // Actualizar conserva el destino. Un cambio de hilo nunca puede convertir
  // silenciosamente una respuesta en un comentario independiente (o viceversa).
  function finishDraft() {
    setNotice(null);
    setError(t('research.forum.finishDraft'));
    editor.current?.focus();
  }

  function load(thread: number | null, before: number | null = null) {
    const changing = thread !== (parent?.id ?? null);
    if (changing && draft.trim()) return finishDraft();
    return run(async () => {
      const result = selectedId && before === null && thread === null
        ? await getCompanyForumAtPost(ticker, selectedId)
        : await getCompanyForum(ticker, before, thread);
      if (!result.ok) {
        if (result.status === 404 && parent && !draft.trim()) {
          setFeed(null);
          setTarget(null);
        }
        setError(result.message);
        return;
      }
      const page = result.data;
      if (before && feed) {
        // Al alcanzar su tramo, la página recién leída sustituye al
        // comentario adelantado (también si lo han retirado).
        const reachesSelected = selectedId && selectedId < before && (!page.next_before || selectedId >= page.next_before);
        const previous = reachesSelected ? feed.posts.filter(post => post.id !== selectedId) : feed.posts;
        setFeed({ ...page, posts: [...previous, ...page.posts] });
      } else {
        setFeed(page);
        if (changing || !draft.trim()) setTarget(null);
        top.current?.focus();
      }
      setPrompt(null);
    });
  }

  function reply(post: ForumPost) {
    if (target && target.id !== post.id && draft.trim()) return finishDraft();
    setTarget(post);
    setPrompt(null);
    setError(null);
    setNotice(null);
    editor.current?.focus();
  }

  function publish() {
    const body = draft.trim();
    if (!feed || !body || !username) return;
    return run(async () => {
      const result = await publishCompanyPost(ticker, body, replying?.id ?? null, username, { attachThesis, evidenceUrl });
      if (!result.ok) {
        // Nunca convertir una respuesta fallida en un comentario suelto.
        setError(result.message);
        return;
      }
      const saved = result.data;
      const posts = feed.posts.map(post => post.id === saved.reply_to?.id
        ? { ...post, replies: post.replies + 1 } : post);
      setFeed({ ...feed, posts: [saved, ...posts] });
      setTarget(null);
      setPrompt(null);
      setDraft('');
      setAttachThesis(false);
      setEvidenceUrl('');
      setNotice(t('research.forum.posted'));
    });
  }

  // Borrar u ocultar un original retira también las citas ya cargadas.
  function forget(post: ForumPost) {
    if (!feed) return;
    if (target?.id === post.id) setTarget(null);
    setFeed({ ...feed, posts: feed.posts.filter(item => item.id !== post.id).map(item => {
      if (item.reply_to?.id === post.id) return { ...item, reply_to: null };
      if (!post.hidden && item.id === post.reply_to?.id) return { ...item, replies: Math.max(0, item.replies - 1) };
      return item;
    }) });
  }

  function remove(post: ForumPost) {
    if (target?.id === post.id && draft.trim()) return finishDraft();
    return run(async () => {
      const result = await deleteCompanyPost(ticker, post.id);
      if (!result.ok) return setError(result.message);
      forget(post);
      setPrompt(null);
      setNotice(t('research.forum.deleted'));
    });
  }

  function vote(post: ForumPost) {
    if (!feed) return;
    return run(async () => {
      const result = await toggleHelpfulCompanyPost(ticker, post.id);
      if (!result.ok) return setError(result.message);
      setFeed({ ...feed, posts: feed.posts.map(item => item.id === post.id
        ? { ...item, helpful: result.data.helpful, voted: result.data.voted } : item) });
    });
  }

  function toggleFollow(post: ForumPost) {
    if (!feed) return;
    return run(async () => {
      const result = post.followed
        ? await unfollowForumAuthor(ticker, post.id)
        : await followForumAuthor(ticker, post.id);
      if (!result.ok) return setError(result.message);
      // Solo el comentario pulsado: el alias puede reasignarse y otro
      // comentario con el mismo alias podría ser de otra persona. Al
      // actualizar, el feed marca todos los del autor seguido.
      const followed = result.data.followed === true;
      setFeed({ ...feed, posts: feed.posts.map(item => item.id === post.id
        ? { ...item, followed } : item) });
    });
  }

  function report(post: ForumPost, reason: ThesisReportReason) {
    if (!feed) return;
    if (target?.id === post.id && draft.trim()) return finishDraft();
    return run(async () => {
      const result = await reportCompanyPost(ticker, post.id, reason);
      if (!result.ok) return setError(result.message);
      if (result.data.hidden) forget(post);
      else setFeed({ ...feed, posts: feed.posts.map(item => item.id === post.id ? { ...item, reported: true } : item) });
      setPrompt(null);
      setNotice(t(result.data.duplicate ? 'research.forum.alreadyReported' : 'ui.thesisCommunity.reported'));
    });
  }

  const listProps = { ticker, inThread: !!parent, busy, prompt, setPrompt, reply, load, remove, report, vote, toggleFollow };
  return (
    <div ref={top} tabIndex={-1} className="min-w-0 scroll-mt-24 space-y-4 focus:outline-none">
      {selected ? (
        <div ref={focusCard} tabIndex={-1} role="region" aria-current="true"
          aria-label={t(selected.is_reply ? 'research.forum.selectedReply' : 'research.forum.selectedThread', { ticker })}
          className="scroll-mt-32 rounded-xl border border-teal-500/50 bg-surface-1 px-4 pt-4 focus-visible:ring-2 focus-visible:ring-teal-400">
          <p className="pb-2 text-sm font-medium text-teal-300" data-testid="forum-selected-context">
            {t(selected.is_reply ? 'research.forum.selectedReply' : 'research.forum.selectedThread', { ticker })}
          </p>
          <PostList posts={[selected]} {...listProps} />
        </div>
      ) : selectedId && feed && !parent ? (
        <p role="status" className="text-sm text-gray-300">{t('research.forum.removed')}</p>
      ) : null}
      {feed && (
        <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
          {parent && <button className={action} disabled={busy} onClick={() => load(null)} type="button">
            <ArrowLeft aria-hidden className="size-4" />{t('research.forum.all', { ticker })}
          </button>}
          {replying && (
            <div className="mb-3 border-l-2 border-teal-600 pl-3 text-sm [overflow-wrap:anywhere]">
              <div className="flex flex-wrap items-center justify-between gap-2 text-teal-300">
                <span>{t('research.forum.replying', { name: replying.author })}</span>
                {target && <button type="button" className={action} disabled={busy}
                  onClick={() => { setTarget(null); editor.current?.focus(); }}>{t('common.actions.cancel')}</button>}
              </div>
              <p className="text-gray-300">{replying.body}</p>
            </div>
          )}
          {/* Se publica con el username de la cuenta, sin alias de foro.
              Sin username (cuenta antigua u OAuth) se elige aquí mismo,
              con el mismo formulario de Ajustes, sin perder el borrador. */}
          {username ? <p className="mb-2 text-sm text-gray-300">{t('research.forum.identity', { name: username })}</p> : (
            <div className="mb-4" data-testid="forum-username-inline">
              <p className="text-sm text-gray-200">{t('research.forum.usernameHint')}</p>
              <UsernameForm initial={null} onSaved={setUsername} />
            </div>
          )}
          <form onSubmit={event => { event.preventDefault(); void publish(); }}>
            <label className="sr-only" htmlFor="forum-message">{t('research.forum.compose', { ticker })}</label>
            <textarea id="forum-message" aria-describedby="forum-help forum-counter" ref={editor}
              className="w-full scroll-mt-52 resize-y rounded-lg border border-gray-700 bg-surface-0 p-3 text-base text-gray-100 placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400"
              rows={3} maxLength={280} disabled={busy} value={draft} onChange={event => setDraft(event.target.value)}
              placeholder={t('research.forum.prompt', { ticker })} />
            <p id="forum-help" className="mt-1 text-sm leading-6 text-gray-400">{t('research.forum.help')}</p>
            <div className="mt-3 flex flex-col gap-2">
              <label className="inline-flex min-h-11 items-center gap-2 text-sm text-gray-300">
                <input type="checkbox" checked={attachThesis} disabled={busy}
                  onChange={event => setAttachThesis(event.target.checked)} />
                {t('research.forum.attachThesis', { ticker })}
              </label>
              <label className="text-sm text-gray-300">
                {t('research.forum.evidenceLabel')}
                <input type="url" inputMode="url" value={evidenceUrl} disabled={busy}
                  maxLength={500} placeholder={t('research.forum.evidencePlaceholder')}
                  className="mt-1 min-h-11 w-full rounded-lg border border-gray-700 bg-surface-0 px-3 text-base text-gray-100 placeholder:text-gray-400 focus-visible:ring-2 focus-visible:ring-teal-400"
                  onChange={event => setEvidenceUrl(event.target.value)} />
              </label>
            </div>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <span id="forum-counter" className="text-sm tabular-nums text-gray-400">{draft.length}/280</span>
              <button type="submit" className={primary} disabled={busy || !username || !draft.trim()}>
                {t(replying ? 'research.forum.sendReply' : 'ui.thesisCommunity.publish')}
              </button>
            </div>
          </form>
        </div>
      )}
      <div ref={feedback} className="scroll-my-24">
        {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
        <p role="status" className="text-sm text-teal-300 empty:hidden">{busy ? t('common.states.loading') : notice}</p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        {feed && (!selected || posts?.length) ? <h2 className="text-base font-semibold text-gray-100">
          {t(parent ? 'research.forum.replies' : 'research.forum.latest')}
        </h2> : null}
        <button type="button" className={action} disabled={busy} onClick={() => load(parent?.id ?? null)}>
          <RefreshCw aria-hidden className="size-4" />{t(feed ? 'research.forum.refresh' : 'common.actions.retry')}
        </button>
      </div>
      {feed && feed.posts.length === 0 && (
        <div>
          <EmptyState
            className="px-5 py-6"
            icon={MessageCircle}
            title={t(parent ? 'research.forum.noReplies' : 'research.forum.empty', { ticker })}
          />
          {/* Vacío accionable: el editor está arriba, pero en móvil queda
              fuera de pantalla tras el estado vacío; este botón lleva a él
              (o a elegir username, sin el cual no se puede publicar). */}
          {/* Plantillas de primer comentario: rellenan TU borrador para
              editarlo; nada se publica solo ni en nombre de nadie. Solo
              con el borrador vacio, para no pisar lo ya escrito. */}
          {!parent && !draft.trim() && (
            <div className="mt-3" data-testid="forum-debate-starters">
              <p className="text-sm text-gray-400">{t('research.forum.starterTitle')}</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {([
                  ['research.forum.starterThesisLabel', 'research.forum.starterThesis'],
                  ['research.forum.starterRiskLabel', 'research.forum.starterRisk'],
                  ['research.forum.starterValuationLabel', 'research.forum.starterValuation'],
                ] as const).map(([label, template]) => (
                  <button
                    key={label}
                    type="button"
                    className="inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-100 transition-colors hover:border-teal-500/40 hover:text-teal-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400"
                    disabled={busy}
                    onClick={() => { setDraft(t(template, { ticker })); editor.current?.focus(); }}
                  >
                    {t(label)}
                  </button>
                ))}
              </div>
            </div>
          )}
          {!parent && (username ? (
            <button
              type="button"
              className={`${primary} mt-3 w-full sm:w-auto`}
              data-testid="forum-first-post-action"
              disabled={busy}
              onClick={() => editor.current?.focus()}
            >
              {t('research.forum.firstPostAction')}
            </button>
          ) : (
            <button
              type="button"
              className={`${primary} mt-3 w-full sm:w-auto`}
              data-testid="forum-first-post-action"
              onClick={() => document.getElementById('username-input')?.focus()}
            >
              {t('research.forum.chooseUsername')}
            </button>
          ))}
        </div>
      )}
      {posts?.length ? <PostList posts={posts} {...listProps} /> : null}
      {feed?.next_before && <button className={action} type="button" disabled={busy}
        onClick={() => load(parent?.id ?? null, feed.next_before)}>{t('research.forum.more')}</button>}
    </div>
  );
}

function PostList({ ticker, posts, inThread, busy, prompt, setPrompt, reply, load, remove, report, vote, toggleFollow }: {
  ticker: string;
  posts: ForumPost[];
  inThread: boolean;
  busy: boolean;
  prompt: Prompt | null;
  setPrompt: (value: Prompt | null) => void;
  reply: (post: ForumPost) => void;
  load: (id: number) => void;
  remove: (post: ForumPost) => void;
  report: (post: ForumPost, reason: ThesisReportReason) => void;
  vote: (post: ForumPost) => void;
  toggleFollow: (post: ForumPost) => void;
}) {
  const t = useT();
  const fmt = useFormat();
  const reasons: [ThesisReportReason, string][] = [
    ['spam', t('ui.thesisCommunity.reasonSpam')], ['abuso', t('ui.thesisCommunity.reasonAbuse')],
    ['datos_falsos', t('ui.thesisCommunity.reasonFalseData')], ['datos_personales', t('ui.thesisCommunity.reasonPersonalData')],
    ['promesa', t('ui.thesisCommunity.reasonReturnPromise')], ['otro', t('ui.thesisCommunity.reasonOther')],
  ];

  return (
    <ol className="divide-y divide-gray-800" aria-busy={busy}>
      {posts.map(post => (
        <li key={post.id} className="py-4 first:pt-0 [overflow-wrap:anywhere]">
          <article aria-label={t('research.forum.by', { name: post.author })}>
            <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
              <span className="text-sm font-semibold text-teal-300">
                {/* El alias se guarda con el comentario y puede reasignarse.
                    No permite identificar el perfil actual del autor. */}
                {post.author ? <span className="[overflow-wrap:anywhere]">@{post.author}</span> : null}
                {/* Debate demo del seed: etiquetado y sin reputación a
                    la vista, nunca como actividad real. */}
                {(isCommunityDemoAuthor(post.author) || isCommunityDemoBody(post.body)) && (
                  <span
                    className="ml-2 inline-flex min-h-6 items-center rounded-full border border-teal-500/40 px-2 align-middle text-sm font-semibold uppercase tracking-wide text-teal-300"
                    data-testid="community-forum-demo-badge"
                  >
                    {t('research.communityTheses.demoBadge')}
                  </span>
                )}
                {!isCommunityDemoAuthor(post.author) && !isCommunityDemoBody(post.body) && post.author_points > 0 && (
                  <span className="ml-2 font-normal text-gray-400">
                    {t('research.community.myPoints', {
                      points: post.author_points,
                      level: t(post.author_level === 'referente'
                        ? 'research.community.levelReferente'
                        : post.author_level === 'activo'
                          ? 'research.community.levelActivo'
                          : 'research.community.levelMiembro'),
                    })}
                  </span>
                )}
              </span>
              <time className="text-sm text-gray-400" dateTime={post.created_at}>{fmt.formatUserDateTime(post.created_at)}</time>
            </header>
            {post.is_reply && !inThread && (
              <blockquote className="mt-3 border-l-2 border-gray-600 pl-3 text-sm text-gray-400">
                {post.reply_to ? <>{post.reply_to.author ? <span className="font-medium">@{post.reply_to.author}</span> : null}{' '}{post.reply_to.body}</> : t('research.forum.removed')}
              </blockquote>
            )}
            <p className="mt-2 text-base leading-6 text-gray-100">{post.body}</p>
            {(post.thesis_version != null || post.evidence_url) && (
              <p className="mt-1 flex flex-wrap items-center gap-x-3 text-sm">
                {/* El foro solo trae el número de edición. La página de
                    lectura abre la última publicada, no la citada. */}
                {post.thesis_version != null && (
                  <span className="rounded-md border border-gray-700 px-2 py-1 text-gray-300">
                    {t('research.forum.linkedThesis', { ticker, version: post.thesis_version })}
                  </span>
                )}
                {post.evidence_url && (
                  <a className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200"
                    href={safeHttpUrl(post.evidence_url) ?? undefined} target="_blank" rel="noopener noreferrer nofollow">
                    {t('research.forum.evidence')}
                  </a>
                )}
              </p>
            )}
            {post.hidden && <p className="mt-1 text-sm text-gray-400">{t('ui.thesisCommunity.hiddenMine')}</p>}
            <div className="-mx-2 mt-1 flex flex-wrap items-center gap-x-2">
              {!post.hidden && !inThread && <button type="button" className={action} disabled={busy}
                onClick={() => reply(post)}>
                <Reply aria-hidden className="size-4" />{t('research.forum.reply')}
              </button>}
              {!post.hidden && (post.replies > 0 || inThread) && <button type="button" className={action} disabled={busy}
                onClick={() => load(post.id)}>
                <MessageCircle aria-hidden className="size-4" />
                {post.replies ? t('research.forum.showReplies', { count: post.replies }) : t('research.forum.reply')}
              </button>}
              {!post.mine && !post.hidden && <button type="button" className={action}
                aria-pressed={post.voted} disabled={busy} onClick={() => vote(post)}>
                <ThumbsUp aria-hidden className="size-4" />
                {t('research.forum.helpful')}{post.helpful > 0 ? ` ${post.helpful}` : ''}
              </button>}
              {!post.mine && !post.hidden && post.author && <button type="button" className={action}
                aria-pressed={post.followed === true} disabled={busy} onClick={() => toggleFollow(post)}
                aria-label={t(post.followed ? 'ui.thesisCommunity.unfollowAria' : 'ui.thesisCommunity.followAria', { name: post.author })}
                data-testid={`forum-follow-${post.id}`}>
                {post.followed
                  ? <UserCheck aria-hidden className="size-4" />
                  : <UserPlus aria-hidden className="size-4" />}
                {t(post.followed ? 'ui.thesisCommunity.following' : 'ui.thesisCommunity.follow')}
              </button>}
              {post.mine ? <button type="button" className={action} disabled={busy}
                onClick={() => setPrompt({ kind: 'delete', id: post.id })}>
                <Trash2 aria-hidden className="size-4" />{t('ui.thesisCommunity.delete')}
              </button> : post.reported ? (
                <span className="px-2 text-sm text-gray-400">{t('research.forum.reported')}</span>
              ) : post.can_report && <button type="button" className={action} disabled={busy}
                onClick={() => setPrompt({ kind: 'report', id: post.id })}>
                <Flag aria-hidden className="size-4" />{t('ui.thesisCommunity.report')}
              </button>}
            </div>
            {prompt?.id === post.id && (
              <div className="rounded-lg border border-gray-700 p-3">
                <p className="text-sm text-gray-200">{t(prompt.kind === 'delete' ? 'ui.thesisCommunity.deleteConfirm' : 'ui.thesisCommunity.reportQuestion')}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  {prompt.kind === 'delete' ? (
                    <button type="button" className={action + ' text-red-300'} disabled={busy}
                      onClick={() => remove(post)}>{t('ui.thesisCommunity.deleteYes')}</button>
                  ) : reasons.map(([reason, label]) => (
                    <button type="button" key={reason} className={action} disabled={busy}
                      onClick={() => report(post, reason)}>{label}</button>
                  ))}
                  <button type="button" className={action} disabled={busy} onClick={() => setPrompt(null)}>{t('common.actions.cancel')}</button>
                </div>
              </div>
            )}
          </article>
        </li>
      ))}
    </ol>
  );
}
