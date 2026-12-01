'use client';

import { useEffect, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

/** Un minuto: suficiente para que una cotización intradía no envejezca en
 *  pantalla sin multiplicar las lecturas por símbolo de la página. */
const AUTO_REFRESH_MS = 60_000;

/**
 * Vuelve a pedir los datos de la watchlist sin recargar el documento.
 * `router.refresh()` conserva el estado de cliente (orden, dialogs) y vuelve
 * a resolver las server actions de la página; el botón manual usa la misma
 * transición para enseñar el estado pendiente.
 */
export default function WatchlistRefreshButton() {
    const router = useRouter();
    const t = useT();
    const [pending, startTransition] = useTransition();

    const refresh = () => {
        startTransition(() => router.refresh());
    };

    useEffect(() => {
        const id = window.setInterval(() => {
            if (document.visibilityState === 'visible') {
                startTransition(() => router.refresh());
            }
        }, AUTO_REFRESH_MS);
        return () => window.clearInterval(id);
    }, [router, startTransition]);

    return (
        <Button
            type="button"
            variant="outline"
            onClick={refresh}
            disabled={pending}
            aria-busy={pending}
            title={t('watchlist.page.refreshHint')}
            className="min-h-11"
        >
            <RefreshCcw aria-hidden="true" className={`h-4 w-4 ${pending ? 'animate-spin' : ''}`} />
            {pending ? t('watchlist.page.refreshing') : t('watchlist.page.refresh')}
        </Button>
    );
}
