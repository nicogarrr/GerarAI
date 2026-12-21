'use client';

import { useEffect, useRef, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import { Button } from '@/components/ui/button';
import { Trash2 } from 'lucide-react';
import { removeFromWatchlist } from '@/lib/actions/watchlist.actions';
import { useRouter } from 'next/navigation';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { showErrorToast } from '@/lib/toast';
import { ConfirmDialog } from '@/components/ui/confirm-dialog';
import { useConfirmWatchlistRemoval } from '@/components/watchlist/WatchlistMembership';

interface WatchlistRemoveButtonProps {
    symbol: string;
    /** 'icon' (icono solo, como antes) o 'menu-item' (fila de menú con etiqueta, para el menú único de acciones). */
    variant?: 'icon' | 'menu-item';
}

export default function WatchlistRemoveButton({ symbol, variant = 'icon' }: WatchlistRemoveButtonProps) {
    const router = useRouter();
    const t = useT();
    const confirmRemoval = useConfirmWatchlistRemoval();
    const [pendingSymbol, setPendingSymbol] = useState<string | null>(null);
    const loading = pendingSymbol === symbol;
    const [confirmOpen, setConfirmOpen] = useState(false);

    const attemptRef = useRef<{ pending: boolean } | null>(null);
    useEffect(() => () => { attemptRef.current = null; }, [symbol]);

    const handleRemove = async () => {
        if (attemptRef.current?.pending) return;
        const attempt = { pending: true };
        attemptRef.current = attempt;
        // Un aviso antiguo no puede borrar otra vez tras un éxito o al cambiar de pantalla.
        const onRetry = () => {
            if (attemptRef.current === attempt && !attempt.pending) return handleRemove();
        };
        setPendingSymbol(symbol);
        try {
            const res = await removeFromWatchlist(symbol);
            if (attemptRef.current !== attempt) return;
            if (res.success) {
                attemptRef.current = null;
                setPendingSymbol(null);
                confirmRemoval(symbol);
                toast.success(t('watchlist.remove.removed', { symbol }));
                router.refresh();
            } else {
                showErrorToast(res.message ?? t('watchlist.remove.failed'), { onRetry });
            }
        } catch (error) {
            if (attemptRef.current === attempt) showErrorToast(error, { onRetry });
        } finally {
            if (attemptRef.current === attempt) {
                attempt.pending = false;
                setPendingSymbol(null);
            }
        }
    };

    return (
        <>
            <Button
                variant="ghost"
                size={variant === 'menu-item' ? undefined : 'icon'}
                onClick={() => setConfirmOpen(true)}
                disabled={loading}
                aria-busy={loading}
                aria-label={t('watchlist.remove.label', { symbol })}
                className={variant === 'menu-item'
                    ? 'flex min-h-11 w-full items-center justify-start gap-2 px-3 py-2 text-xs text-red-300 hover:bg-red-900/20 hover:text-red-200'
                    : 'inline-flex min-h-[44px] min-w-[44px] items-center justify-center text-gray-500 hover:text-red-400 hover:bg-red-900/20'}
                title={t('watchlist.remove.label', { symbol })}
            >
                <Trash2 aria-hidden="true" className="w-4 h-4" />
                {variant === 'menu-item' ? t('watchlist.remove.label', { symbol }) : null}
            </Button>
            <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title={t('watchlist.remove.confirmTitle', { symbol })}
                description={t('watchlist.remove.confirmDescription')}
                confirmLabel={t('watchlist.remove.confirmCta')}
                onConfirm={handleRemove}
            />
        </>
    );
}
