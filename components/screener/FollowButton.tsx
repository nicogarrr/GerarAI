'use client';

import { useLayoutEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Check, Loader2, Plus } from 'lucide-react';
import { addToWatchlist, removeFromWatchlist } from '@/lib/actions/watchlist.actions';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { useT } from '@/lib/i18n/client';

/**
 * Botón seguir/dejar de seguir con estado persistente.
 *
 * - `isFollowed` refleja la última lectura del servidor; `membershipSnapshot`
 *   distingue otra lectura con el mismo resultado de un rerender local.
 * - El toggle persiste en el backend (POST/DELETE /api/watchlist) y refresca
 *   la caché de /watchlist.
 * - Duplicados ("Ya sigues este ticker") y caídas del motor (toast con
 *   "Reintentar") se resuelven con showErrorToast.
 * - Contrato: `company` es solo etiqueta visual; la identidad del
 *   seguimiento es `symbol` (el backend lo normaliza a mayúsculas).
 */
export default function FollowButton({
  symbol,
  company,
  isFollowed = false,
  membershipSnapshot,
  stateUnknown = false,
  compact = false,
}: {
  symbol: string;
  company?: string;
  isFollowed?: boolean;
  /** Identidad estable de una lectura: token del servidor o promesa del slot. */
  membershipSnapshot?: string | Promise<boolean | null>;
  /** El servidor no pudo leer la watchlist: no se sabe si se sigue. Botón deshabilitado, no un "Seguir" que podría ser falso. */
  stateUnknown?: boolean;
  /** Etiqueta corta por debajo de sm (cabecera de la ficha); desde sm, el texto completo. El nombre accesible sale del texto visible de cada breakpoint (sin aria-label: WCAG 2.5.3, label-content-name-mismatch). */
  compact?: boolean;
}) {
  const t = useT();
  const [followed, setFollowed] = useState(isFollowed);
  const [observed, setObserved] = useState({ symbol, isFollowed, stateUnknown, membershipSnapshot });
  if (observed.symbol !== symbol || observed.isFollowed !== isFollowed ||
      observed.stateUnknown !== stateUnknown || observed.membershipSnapshot !== membershipSnapshot) {
    setObserved({ symbol, isFollowed, stateUnknown, membershipSnapshot });
    if (!stateUnknown) setFollowed(isFollowed);
  }
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const activeAttempt = useRef<symbol | null>(null);
  useLayoutEffect(() => () => { activeAttempt.current = null; }, [symbol, isFollowed, stateUnknown, membershipSnapshot]);

  const onClick = async () => {
    if (sending.current || stateUnknown) return;
    const action = followed ? 'remove' : 'add';
    const attempt = Symbol();
    activeAttempt.current = attempt;
    sending.current = true;
    setBusy(true);
    const retry = () => activeAttempt.current === attempt ? onClick() : undefined;
    try {
      const res =
        action === 'remove'
          ? await removeFromWatchlist(symbol)
          : await addToWatchlist(symbol, company);

      if (activeAttempt.current !== attempt) return;
      if (res.success) {
        setFollowed(action === 'add');
        toast.success(
          action === 'add'
            ? t('screener.follow.added', { symbol })
            : t('screener.follow.removed', { symbol }),
        );
      } else {
        // Duplicado: el ticker ya estaba seguido; sincronizamos el estado visible.
        if (res.code === 'duplicate') setFollowed(true);
        showErrorToast(
          res.message ??
            (action === 'add'
              ? t('screener.follow.addError')
              : t('screener.follow.removeError')),
          {
            duplicateMessage: t('screener.follow.duplicate'),
            onRetry: retry,
          },
        );
      }
    } catch (error) {
      if (activeAttempt.current === attempt) showErrorToast(error, { onRetry: retry });
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  return (
    <Button
      variant="ghost"
      size="sm"
      onClick={onClick}
      disabled={busy || stateUnknown}
      title={stateUnknown ? t('screener.follow.unknownTitle') : undefined}
      aria-busy={busy}
      aria-pressed={stateUnknown ? undefined : followed}
      className={compact ? 'min-h-11 gap-1.5 px-3 text-gray-300 hover:text-teal-300' : 'min-h-11 px-3 py-2 text-sm text-gray-300 hover:text-teal-300'}
    >
      {busy ? (
        <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin sm:h-3.5 sm:w-3.5" />
      ) : stateUnknown ? null : followed ? (
        <Check aria-hidden="true" className="h-4 w-4 text-teal-400 sm:h-3.5 sm:w-3.5" />
      ) : (
        <Plus aria-hidden="true" className="h-4 w-4 sm:h-3.5 sm:w-3.5" />
      )}
      {(() => {
        const text = busy ? t('screener.follow.saving') : stateUnknown ? t('screener.follow.unavailable') : followed ? t('screener.follow.unfollow') : t('screener.follow.follow');
        if (!compact) return text;
        // En móvil una ✓ sola no dice que el estado es «siguiendo» ni que el
        // toque lo quita (informe UX 29-oct, punto 12): etiqueta corta visible.
        // Sin aria-label: con «Siguiendo» visible y nombre «Dejar de seguir»
        // axe-core lo marca label-content-name-mismatch (serio) a 375 px; el
        // nombre accesible es el texto visible de cada breakpoint y el estado
        // lo da aria-pressed.
        const short = busy ? t('screener.follow.saving') : stateUnknown ? t('screener.follow.unavailableShort') : followed ? t('screener.follow.following') : t('screener.follow.follow');
        return <><span className="sm:hidden">{short}</span><span className="hidden sm:inline">{text}</span></>;
      })()}
    </Button>
  );
}
