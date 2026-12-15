'use client';

import { useT } from '@/lib/i18n/client';
import { reloadPage } from '@/lib/reload-page';

/** Sin prop de token ni reintento automático: recarga la URL original solo al pulsar. */
export function PublicShareRetry({ limited }: { limited: boolean }) {
  const t = useT();
  return (
    <main id="content" className="container max-w-3xl py-8 sm:py-12">
      <h1 className="text-2xl font-bold text-gray-100">{t('common.states.backendOfflineTitle')}</h1>
      <p role="status" className="mt-3 text-sm text-gray-300">
        {limited ? t('errors.friendly.rateLimit') : t('errors.friendly.offline')}
      </p>
      <button
        type="button"
        className="mt-5 inline-flex min-h-11 items-center rounded-lg bg-teal-400 px-5 text-sm font-semibold text-gray-950 hover:bg-teal-300"
        onClick={reloadPage}
      >
        {t('common.actions.retry')}
      </button>
    </main>
  );
}
