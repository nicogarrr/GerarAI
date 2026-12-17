'use client';

import { useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';
import { reloadPage } from '@/lib/reload-page';

/** Sin prop de token ni reintento automático: recarga la URL original solo al pulsar. */
export function PublicShareRetry({ limited, retryAfterSeconds = null }: { limited: boolean; retryAfterSeconds?: number | null }) {
  const t = useT();
  const [completedWait, setCompletedWait] = useState<number | null>(null);
  const waitSeconds = limited && retryAfterSeconds !== completedWait ? retryAfterSeconds : null;
  useEffect(() => {
    if (waitSeconds === null) return;
    let remainingMs = waitSeconds * 1000;
    let timer: number;
    const schedule = () => {
      // setTimeout desborda por encima de 2^31-1; no acortar la espera.
      const step = Math.min(remainingMs, 2_147_483_647);
      timer = window.setTimeout(() => {
        remainingMs -= step;
        if (remainingMs === 0) setCompletedWait(waitSeconds);
        else schedule();
      }, step);
    };
    schedule();
    return () => window.clearTimeout(timer);
  }, [waitSeconds]);
  return (
    <main id="content" className="container max-w-3xl py-8 sm:py-12">
      <h1 className="text-2xl font-bold text-gray-100">{t('common.states.backendOfflineTitle')}</h1>
      <p role="status" className="mt-3 text-sm text-gray-300">
        {waitSeconds !== null ? t('errors.friendly.rateLimitWait', { seconds: waitSeconds })
          : limited ? t('errors.friendly.rateLimit') : t('errors.friendly.offline')}
      </p>
      <button
        type="button"
        className="mt-5 inline-flex min-h-11 items-center rounded-lg bg-teal-400 px-5 text-sm font-semibold text-gray-950 hover:bg-teal-300 disabled:cursor-not-allowed disabled:opacity-50"
        disabled={waitSeconds !== null}
        onClick={reloadPage}
      >
        {t('common.actions.retry')}
      </button>
    </main>
  );
}
