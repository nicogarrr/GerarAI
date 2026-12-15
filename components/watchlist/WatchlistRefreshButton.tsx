'use client';

import { useCallback, useEffect, useRef, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useLocale, useT } from '@/lib/i18n/client';

/** Un minuto: suficiente para que una cotización intradía no envejezca en
 *  pantalla sin multiplicar las lecturas por símbolo de la página. */
const AUTO_REFRESH_MS = 60_000;

/**
 * Vuelve a pedir los datos de la watchlist sin recargar el documento.
 * `router.refresh()` conserva el estado de cliente (orden, dialogs) y vuelve
 * a resolver las server actions de la página; el botón manual usa la misma
 * transición para enseñar el estado pendiente. Con una lectura en vuelo no
 * se apila otra (ni el intervalo ni un doble clic). La hora que se muestra
 * es la de la última actualización COMPLETADA en este navegador; los
 * precios con cierre diario solo cambian una vez por sesión, lo que se
 * revalida cada minuto es la fecha y el resto de métricas.
 */
export default function WatchlistRefreshButton() {
    const router = useRouter();
    const t = useT();
    const locale = useLocale();
    const [pending, startTransition] = useTransition();
    // Espejo de `pending` legible desde el intervalo: su closure no ve el
    // estado nuevo. También registra cuándo TERMINA una lectura para la hora.
    const pendingRef = useRef(false);
    // Último refresco lanzado (o el montaje): al volver a la pestaña tras
    // más de un minuto oculta se refresca al momento, sin esperar al
    // siguiente tick del intervalo con precios ya viejos en pantalla.
    const lastRefreshAtRef = useRef(Date.now());
    const [lastUpdatedAt, setLastUpdatedAt] = useState<Date | null>(null);

    useEffect(() => {
        // Límite conocido: la hora se fija al TERMINAR la transición aunque el
        // backend haya fallado — router.refresh() no informa del resultado de
        // las lecturas que relanza. La hora dice «cuándo se revalidó», no
        // «cuándo hubo dato nuevo»; la fila sin dato ya declara su propio N/D.
        if (pendingRef.current && !pending) setLastUpdatedAt(new Date());
        pendingRef.current = pending;
    }, [pending]);

    const refresh = useCallback(() => {
        if (pendingRef.current) return;
        // Guarda síncrona: pendingRef no puede esperar al efecto de `pending`
        // o un doble clic / tick en el mismo frame apila dos lecturas.
        pendingRef.current = true;
        lastRefreshAtRef.current = Date.now();
        startTransition(() => router.refresh());
    }, [router]);

    useEffect(() => {
        const id = window.setInterval(() => {
            if (document.visibilityState === 'visible') refresh();
        }, AUTO_REFRESH_MS);
        const onVisible = () => {
            if (document.visibilityState === 'visible' && Date.now() - lastRefreshAtRef.current >= AUTO_REFRESH_MS) refresh();
        };
        document.addEventListener('visibilitychange', onVisible);
        return () => { window.clearInterval(id); document.removeEventListener('visibilitychange', onVisible); };
    }, [refresh]);

    const timeText = lastUpdatedAt
        ? new Intl.DateTimeFormat(locale === 'en' ? 'en-US' : 'es-ES', { hour: '2-digit', minute: '2-digit' }).format(lastUpdatedAt)
        : null;

    return (
        <div className="flex items-center gap-2">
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
            {timeText ? (
                <span role="status" className="text-xs text-gray-500">
                    {t('watchlist.page.lastUpdated', { time: timeText })}
                </span>
            ) : null}
        </div>
    );
}
