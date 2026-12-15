'use client';

import Link from 'next/link';
import { useState } from 'react';

import { copySharedList } from '@/lib/actions/shared-lists.actions';
import { useT } from '@/lib/i18n/client';

export function SharedListCopyButton({ token }: { token: string }) {
  const t = useT();
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [signIn, setSignIn] = useState(false);
  return (
    <div>
      <button
        type="button"
        disabled={busy}
        className="inline-flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
        onClick={async () => {
          if (busy) return;
          setBusy(true);
          setSignIn(false);
          setFailed(false);
          setNotice(null);
          try {
            const result = await copySharedList(token);
            if (result.ok) {
              setNotice(t('research.sharedLists.copiedToWatchlist', {
                added: result.data.added, already: result.data.already,
              }));
              return;
            }
            setFailed(true);
            setSignIn(result.status === 401);
            if (result.status === 401) setNotice(t('research.sharedLists.copyRequiresSignIn'));
            else if (result.status === 404 || result.status === 410) setNotice(t('research.sharedLists.notFound'));
            else setNotice(result.message || t('research.sharedLists.unavailable'));
          } catch {
            setFailed(true);
            setNotice(t('research.sharedLists.unavailable'));
          } finally {
            setBusy(false);
          }
        }}
      >
        {t('research.sharedLists.copyToWatchlist')}
      </button>
      {notice ? (
        <p role={failed ? 'alert' : 'status'} className={failed ? 'mt-2 text-sm text-gray-300' : 'mt-2 text-sm text-teal-300'}>
          {notice}
        </p>
      ) : null}
      {signIn ? (
        // Mantén la lista abierta: sin token en la URL de acceso ni copia automática.
        <Link
          className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline"
          href="/sign-in" prefetch={false} target="_blank" rel="noopener noreferrer"
        >
          {t('landing.header.signIn')}
        </Link>
      ) : null}
    </div>
  );
}
