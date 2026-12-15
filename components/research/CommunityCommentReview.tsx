'use client';

import { useEffect, useRef, useState } from 'react';
import { decideUploadedComment, getUploadedCommentReview } from '@/lib/actions/community-comment-review.actions';
import type { CommunityWrite } from '@/lib/actions/thesis-community.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import {
  REPORT_KEYS, REPORT_REASONS, type ReviewAction, type ReviewPage, type ReviewState,
} from '@/lib/research/community-comment-review';
import { useThesisMutation } from './useThesisMutation';

const BUTTON = 'min-h-11 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 disabled:opacity-50';
const TAB = BUTTON + ' aria-pressed:border-teal-500 aria-pressed:text-teal-200';

export function CommunityCommentReview({ initial }: { initial: CommunityWrite<ReviewPage> }) {
  const t = useT();
  const fmt = useFormat();
  const { pending, error, setError, run } = useThesisMutation();
  const [state, setState] = useState<ReviewState>('pending');
  const [page, setPage] = useState<ReviewPage | null>(initial.ok ? initial.data : null);
  const [initialError, setInitialError] = useState(initial.ok ? null : initial.message);
  const [confirm, setConfirm] = useState<number | null>(null);
  const [saved, setSaved] = useState(false);
  const focus = useRef<string | null>(null);
  const issue = error || initialError;

  useEffect(() => {
    if (pending || !focus.current) return;
    document.getElementById(issue ? 'uploaded-review-error' : focus.current)?.focus();
    focus.current = null;
  }, [pending, issue, page, confirm]);

  function begin() {
    setInitialError(null);
    setSaved(false);
    setConfirm(null);
    focus.current = 'uploaded-review-heading';
  }

  function failed(result: { status: number | null; message: string }) {
    if (result.status === 401 || result.status === 403) setPage(null);
    setError(result.message);
  }

  function load(target: ReviewState, after = 0) {
    void run(async () => {
      begin();
      // Si falla al cambiar de cola, el botón de recarga repite esa
      // lectura, no una operación previa ni la pestaña anterior.
      if (target !== state) {
        setPage(null);
        setState(target);
      }
      const result = await getUploadedCommentReview(target, after);
      if (!result.ok) return failed(result);
      const next = result.data;
      if (after && next.items.length) focus.current = 'uploaded-review-' + next.items[0].id;
      setPage(after && page ? { ...next, items: [...page.items, ...next.items] } : next);
    });
  }

  function decide(id: number, action: ReviewAction) {
    void run(async () => {
      begin();
      const result = await decideUploadedComment(id, action);
      if (!result.ok) return failed(result);
      setPage(current => current && { ...current, items: current.items.filter(item => item.id !== id) });
      setSaved(true);
      focus.current = 'uploaded-review-saved';
    });
  }

  function ask(id: number, show: boolean) {
    setError(null);
    setSaved(false);
    focus.current = (show ? 'uploaded-review-yes-' : 'uploaded-review-remove-') + id;
    setConfirm(show ? id : null);
  }

  return (
    <section aria-labelledby="uploaded-review-heading" aria-busy={pending} className="mt-6 border-t border-gray-800 pt-4">
      <h2 id="uploaded-review-heading" tabIndex={-1} className="mb-2 text-base font-semibold text-gray-100">
        {t('ui.thesisModeration.uploaded')}
      </h2>
      <div className="mb-3 flex flex-wrap gap-2">
        {(['pending', 'removed'] as const).map(target => (
          <button key={target} type="button" className={TAB} aria-pressed={state === target}
            disabled={pending} onClick={() => load(target)}>
            {t(target === 'pending' ? 'ui.thesisModeration.pending' : 'ui.thesisModeration.withdrawn')}
          </button>
        ))}
      </div>
      {issue && (
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <p role="alert" id="uploaded-review-error" tabIndex={-1} className="text-sm text-red-300">{issue}</p>
          <button type="button" className={BUTTON} disabled={pending} onClick={() => load(state)}>
            {t('ui.thesisModeration.refresh')}
          </button>
        </div>
      )}
      {saved && <p role="status" id="uploaded-review-saved" tabIndex={-1} className="mb-2 text-sm text-teal-300">
        {t('ui.thesisModeration.decisionDone')}
      </p>}
      {page && !page.items.length && !page.next_after_id && !issue && !pending && (
        <p className="text-sm text-gray-400">
          {t(state === 'pending' ? 'ui.thesisModeration.noPending' : 'ui.thesisModeration.noWithdrawn')}
        </p>
      )}
      <ul className="space-y-3">
        {page?.items.map(item => (
          <li key={item.id} id={'uploaded-review-' + item.id} tabIndex={-1}
            className="min-w-0 rounded-lg border border-gray-800 p-3 text-sm [overflow-wrap:anywhere]">
            <p className="whitespace-pre-line text-gray-200">{item.body}</p>
            <p className="mt-1 text-xs text-gray-400">
              {t('ui.thesisModeration.publication', { id: item.publication_id })}
              {' · '}{fmt.formatUserDateTime(item.created_at)}
              {REPORT_REASONS.filter(code => item.reports[code] > 0).map(code => (
                <span key={code}> · {t(`ui.thesisCommunity.${REPORT_KEYS[code]}`)} {item.reports[code]}</span>
              ))}
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {confirm === item.id ? (
                <>
                  <span className="basis-full text-gray-300">{t('ui.thesisModeration.withdrawConfirm')}</span>
                  <button type="button" id={'uploaded-review-yes-' + item.id} className={BUTTON + ' text-red-300'}
                    disabled={pending} onClick={() => decide(item.id, 'remove')}>
                    {t('ui.thesisModeration.removeYes')}
                  </button>
                  <button type="button" className={BUTTON} disabled={pending} onClick={() => ask(item.id, false)}>
                    {t('ui.thesisCommunity.cancel')}
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className={BUTTON} disabled={pending} onClick={() => decide(item.id, 'restore')}>
                    {t(state === 'pending' ? 'research.forum.dismiss' : 'ui.thesisModeration.restore')}
                  </button>
                  {state === 'pending' && <button type="button" id={'uploaded-review-remove-' + item.id}
                    className={BUTTON} disabled={pending} onClick={() => ask(item.id, true)}>
                    {t('ui.thesisModeration.remove')}
                  </button>}
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      {page?.next_after_id != null && <button type="button" className={BUTTON + ' mt-3'}
        disabled={pending} onClick={() => load(state, page.next_after_id ?? 0)}>
        {t('ui.thesisModeration.showMore')}
      </button>}
    </section>
  );
}
