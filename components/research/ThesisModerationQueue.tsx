'use client';

import { useState } from 'react';
import { useT } from '@/lib/i18n/client';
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
 * Cola de moderación de comentarios de tesis: solo el propietario (el
 * backend da 403 al resto y la página lo dice). Restaurar deja el comentario
 * visible y desarma los reportes previos; retirar lo borra para siempre.
 * Las acciones son del backend; aquí solo se quita la fila al confirmarse.
 */
export function ThesisModerationQueue({ items }: { items: ThesisModerationItem[] }) {
  const t = useT();
  const [queue, setQueue] = useState(items);
  const [pendingId, setPendingId] = useState<number | null>(null);
  const [confirmingRemoveId, setConfirmingRemoveId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const act = async (id: number, action: 'restore' | 'remove') => {
    if (pendingId !== null) return;
    setPendingId(id);
    setError(null);
    const result = await moderateThesisComment(id, action);
    if (result.ok) {
      setQueue((prev) => prev.filter((item) => item.id !== id));
      setConfirmingRemoveId(null);
    } else {
      setError(result.status === 401 ? t('ui.thesisCommunity.signIn') : result.message);
    }
    setPendingId(null);
  };

  return (
    <div data-testid="thesis-moderation">
      {queue.length === 0 ? (
        <p className="text-sm text-gray-400" data-testid="thesis-moderation-empty">{t('ui.thesisModeration.empty')}</p>
      ) : (
        <ul className="space-y-3" data-testid="thesis-moderation-list">
          {queue.map((item) => (
            <li key={item.id} className="rounded-lg border border-gray-800 p-3" data-testid={`thesis-moderation-${item.id}`}>
              <p className="whitespace-pre-line text-sm text-gray-200">{item.body}</p>
              <p className="mt-1 text-xs text-gray-500">
                {t('ui.thesisModeration.company', { id: item.company_id })}
                {Object.keys(item.reports).length > 0
                  ? ` · ${Object.entries(item.reports)
                      .map(([reason, count]) => `${t(`ui.thesisCommunity.${REASON_KEYS[reason] ?? 'reasonOther'}`)} ${count}`)
                      .join(', ')}`
                  : ''}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={pendingId !== null}
                  onClick={() => act(item.id, 'restore')}
                  className="flex min-h-11 items-center rounded-lg border border-teal-700 px-4 text-sm font-medium text-teal-200 hover:border-teal-500 disabled:opacity-50"
                  data-testid={`thesis-moderation-restore-${item.id}`}
                >
                  {t('ui.thesisModeration.restore')}
                </button>
                {confirmingRemoveId === item.id ? (
                  <>
                    <span className="text-xs text-gray-400">{t('ui.thesisModeration.removeConfirm')}</span>
                    <button
                      type="button"
                      disabled={pendingId !== null}
                      onClick={() => act(item.id, 'remove')}
                      className="flex min-h-11 items-center rounded-lg border border-red-800 px-3 text-sm text-red-300 disabled:opacity-50"
                      data-testid={`thesis-moderation-remove-yes-${item.id}`}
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
                    data-testid={`thesis-moderation-remove-${item.id}`}
                  >
                    {t('ui.thesisModeration.remove')}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {error ? (
        <p role="alert" className="mt-3 text-sm text-red-300" data-testid="thesis-moderation-error">{error}</p>
      ) : null}
    </div>
  );
}
