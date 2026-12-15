'use client';

import { useState } from 'react';

import { copySharedList } from '@/lib/actions/shared-lists.actions';
import { useT } from '@/lib/i18n/client';

export function SharedListCopyButton({ token }: { token: string }) {
  const t = useT();
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div>
      <button
        type="button"
        disabled={busy}
        className="inline-flex min-h-11 items-center rounded-lg bg-teal-800 px-4 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
        onClick={async () => {
          setBusy(true);
          setNotice(null);
          try {
            const result = await copySharedList(token);
            setNotice(result.ok
              ? t('research.sharedLists.copiedToWatchlist', { added: result.data.added, already: result.data.already })
              : t(result.status === 401 ? 'research.sharedLists.copyRequiresSignIn' : 'research.sharedLists.unavailable'));
          } catch {
            setNotice(t('research.sharedLists.unavailable'));
          } finally {
            setBusy(false);
          }
        }}
      >
        {t('research.sharedLists.copyToWatchlist')}
      </button>
      <p role="status" className="mt-2 text-sm text-teal-300 empty:hidden">{notice}</p>
    </div>
  );
}
