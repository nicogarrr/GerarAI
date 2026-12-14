'use client';

import { useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { moderateCompanyPost } from '@/lib/actions/company-forum.actions';
import {
  moderateThesisComment,
  type ThesisModerationItem,
} from '@/lib/actions/thesis-community.actions';

const REASON_KEYS: Record<string, 'reasonSpam' | 'reasonAbuse' | 'reasonFalseData' | 'reasonPersonalData' | 'reasonReturnPromise' | 'reasonOther'> = {
  spam: 'reasonSpam',
  abuso: 'reasonAbuse',
  datos_falsos: 'reasonFalseData',
  datos_personales: 'reasonPersonalData',
  promesa: 'reasonReturnPromise',
  otro: 'reasonOther',
};

/**
 * Cola de moderación de tesis o foro (acciones y listas independientes): solo el propietario (el
 * backend da 403 al resto y la página lo dice). Restaurar deja el comentario
 * visible y desarma los reportes previos; retirar lo borra para siempre.
 * Las acciones son del backend; aquí solo se quita la fila al confirmarse.
 */
export function ThesisModerationQueue({ items, forum = false }: {
  items: (ThesisModerationItem & {
    ticker?: string; author?: string; author_points?: number;
    author_removed?: number; suspended_until?: string | null;
    created_at?: string; reports_total?: number;
  })[]; forum?: boolean;
}) {
  const t = useT();
  const [queue, setQueue] = useState(items);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const [confirmingRemoveId, setConfirmingRemoveId] = useState<number | null>(null);
  const [confirmingSuspendId, setConfirmingSuspendId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const act = async (id: number, action: 'restore' | 'remove' | 'suspend') => {
    if (pendingId !== null) return;
    setPendingId(id);
    setError(null);
    const moderate = forum
      ? moderateCompanyPost
      : (itemId: number, itemAction: 'restore' | 'remove' | 'suspend') =>
          moderateThesisComment(itemId, itemAction === 'suspend' ? 'remove' : itemAction);
    const result = await moderate(id, action).catch(() => ({
      ok: false as const, status: null, message: t('ui.rootError.unexpected'),
    }));
    if (result.ok) {
      setQueue((prev) => prev.filter((item) => item.id !== id));
      setConfirmingRemoveId(null);
      setConfirmingSuspendId(null);
    } else {
      setError(result.status === 401 ? t('ui.thesisCommunity.signIn') : result.message);
    }
    setPendingId(null);
  };

  const scope = forum ? 'forum-moderation' : 'thesis-moderation';
  return (
    <div data-testid={scope}>
      {queue.length === 0 ? (
        <p className="text-sm text-gray-400" data-testid={`${scope}-empty`}>{t(forum ? 'research.forum.reviewEmpty' : 'ui.thesisModeration.empty')}</p>
      ) : (
        <>
        {forum ? (
          <p className="mb-3 text-sm text-gray-400">{t('research.forum.reviewPriority')}</p>
        ) : null}
        <ul className="space-y-3" data-testid={`${scope}-list`}>
          {queue.map((item) => (
            <li key={item.id} className="rounded-lg border border-gray-800 p-3" data-testid={`${scope}-${item.id}`}>
              <p className="whitespace-pre-line text-sm text-gray-200 [overflow-wrap:anywhere]">{item.body}</p>
              <p className="mt-1 text-sm text-gray-400">
                {item.ticker ?? t('ui.thesisModeration.company', { id: item.company_id })}
                {forum && item.reports_total
                  ? ` · ${t('research.forum.reviewReportsTotal', { count: item.reports_total })}`
                  : ''}
                {Object.keys(item.reports).length > 0
                  ? ` · ${Object.entries(item.reports)
                      .map(([reason, count]) => `${t(`ui.thesisCommunity.${REASON_KEYS[reason] ?? 'reasonOther'}`)} ${count}`)
                      .join(', ')}`
                  : ''}
                {forum && item.created_at ? ` · ${item.created_at.slice(0, 10)}` : ''}
              </p>
              {forum && item.author ? (
                <p className="mt-1 text-sm text-gray-400">
                  {t('research.forum.authorContext', {
                    author: item.author, points: item.author_points ?? 0,
                    removed: item.author_removed ?? 0,
                  })}
                  {item.suspended_until
                    ? ` · ${t('research.forum.suspendedUntil', {
                        date: item.suspended_until.slice(0, 10) })}`
                    : ''}
                </p>
              ) : null}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={pendingId !== null}
                  onClick={() => act(item.id, 'restore')}
                  className="flex min-h-11 items-center rounded-lg border border-teal-700 px-4 text-sm font-medium text-teal-200 hover:border-teal-500 disabled:opacity-50"
                  data-testid={`${scope}-restore-${item.id}`}
                >
                  {t(forum && !item.hidden_reason ? 'research.forum.dismiss' : 'ui.thesisModeration.restore')}
                </button>
                {confirmingRemoveId === item.id ? (
                  <>
                    <span className="text-xs text-gray-400">{t('ui.thesisModeration.removeConfirm')}</span>
                    <button
                      type="button"
                      disabled={pendingId !== null}
                      onClick={() => act(item.id, 'remove')}
                      className="flex min-h-11 items-center rounded-lg border border-red-800 px-3 text-sm text-red-300 disabled:opacity-50"
                      data-testid={`${scope}-remove-yes-${item.id}`}
                    >
                      {t('ui.thesisModeration.removeYes')}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmingRemoveId(null)}
                      className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                    >
                      {t('ui.thesisCommunity.cancel')}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={pendingId !== null}
                    onClick={() => setConfirmingRemoveId(item.id)}
                    className="flex min-h-11 items-center rounded-lg border border-gray-700 px-4 text-sm text-gray-300 hover:border-gray-500 disabled:opacity-50"
                    data-testid={`${scope}-remove-${item.id}`}
                  >
                    {t('ui.thesisModeration.remove')}
                  </button>
                )}
                {forum && (confirmingSuspendId === item.id ? (
                  <>
                    <span className="text-sm text-gray-400">{t('research.forum.suspendConfirm')}</span>
                    <button
                      type="button"
                      disabled={pendingId !== null}
                      onClick={() => act(item.id, 'suspend')}
                      className="flex min-h-11 items-center rounded-lg border border-amber-800 px-3 text-sm text-amber-300 disabled:opacity-50"
                      data-testid={`${scope}-suspend-yes-${item.id}`}
                    >
                      {t('research.forum.suspend')}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmingSuspendId(null)}
                      className="flex min-h-11 items-center rounded-lg px-3 text-sm text-gray-400"
                    >
                      {t('ui.thesisCommunity.cancel')}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={pendingId !== null}
                    onClick={() => setConfirmingSuspendId(item.id)}
                    className="flex min-h-11 items-center rounded-lg border border-gray-700 px-4 text-sm text-gray-300 hover:border-gray-500 disabled:opacity-50"
                    data-testid={`${scope}-suspend-${item.id}`}
                  >
                    {t('research.forum.suspend')}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ul>
        </>
      )}
      {error ? (
        <p role="alert" className="mt-3 text-sm text-red-300" data-testid={`${scope}-error`}>{error}</p>
      ) : null}
    </div>
  );
}
