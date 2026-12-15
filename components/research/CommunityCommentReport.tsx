'use client';

import { useEffect, useRef, useState } from 'react';
import { reportUploadedComment } from '@/lib/actions/community-comment-review.actions';
import { useT } from '@/lib/i18n/client';
import { REPORT_KEYS, REPORT_REASONS, type ReportReason } from '@/lib/research/community-comment-review';
import { useThesisMutation } from './useThesisMutation';

export function CommunityCommentReport({ publicationId, commentId, author }: {
  publicationId: number;
  commentId: number;
  author: string | null;
}) {
  const t = useT();
  const { pending, error, setError, run } = useThesisMutation();
  const [step, setStep] = useState<'idle' | 'reason' | 'sent'>('idle');
  const [reason, setReason] = useState<ReportReason | ''>('');
  const trigger = useRef<HTMLButtonElement>(null);
  const select = useRef<HTMLSelectElement>(null);
  const done = useRef<HTMLSpanElement>(null);
  const opened = useRef(false);

  useEffect(() => {
    if (step === 'reason') select.current?.focus();
    if (step === 'sent') done.current?.focus();
    if (step === 'idle' && opened.current) trigger.current?.focus();
  }, [step]);

  function cancel() {
    if (pending) return;
    setError(null);
    setReason('');
    setStep('idle');
  }

  if (step === 'sent') {
    return <span tabIndex={-1} ref={done} role="status" className="text-teal-300">{t('ui.thesisCommunity.reported')}</span>;
  }
  if (step === 'idle') {
    return (
      <button
        type="button" ref={trigger}
        aria-label={author ? t('ui.thesisModeration.reportBy', { author }) : undefined}
        onClick={() => { opened.current = true; setStep('reason'); }}
        className="min-h-11 text-sm text-gray-400 hover:text-gray-100"
      >
        {t('ui.thesisCommunity.report')}
      </button>
    );
  }
  return (
    <form
      className="flex min-w-0 basis-full flex-wrap items-end gap-2 py-1"
      aria-busy={pending}
      onKeyDown={event => { if (event.key === 'Escape') cancel(); }}
      onSubmit={event => {
        event.preventDefault();
        if (!reason) return;
        void run(async () => {
          const result = await reportUploadedComment(publicationId, commentId, reason);
          if (!result.ok) setError(result.message);
          else setStep('sent');
        });
      }}
    >
      <label className="min-w-0 text-gray-300">
        {t('ui.thesisCommunity.reportQuestion')}
        <select
          ref={select} value={reason} required disabled={pending}
          onChange={event => { setReason(event.target.value as ReportReason); setError(null); }}
          className="mt-1 block min-h-11 w-full min-w-0 rounded-lg border border-gray-700 bg-surface-1 px-2 text-base"
        >
          <option value="" disabled>…</option>
          {REPORT_REASONS.map(code => (
            <option key={code} value={code}>{t(`ui.thesisCommunity.${REPORT_KEYS[code]}`)}</option>
          ))}
        </select>
      </label>
      <button type="submit" className="min-h-11 px-2 text-teal-300 disabled:opacity-50" disabled={!reason || pending}>
        {t('ui.thesisCommunity.report')}
      </button>
      <button type="button" className="min-h-11 px-2 text-gray-300" disabled={pending} onClick={cancel}>
        {t('ui.thesisCommunity.cancel')}
      </button>
      {error && <span role="alert" className="basis-full text-red-300">{error}</span>}
    </form>
  );
}
