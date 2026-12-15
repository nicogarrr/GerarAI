'use client';

import { useRouter } from 'next/navigation';
import { AlertTriangle, RefreshCcw } from 'lucide-react';

import { Button } from '@/components/ui/button';

/**
 * Aviso de dato guardado: se pinta ENCIMA del contenido en caché (no en
 * lugar de él) cuando el motor no responde. Mismo acento ámbar que
 * DegradedState/BackendOffline, pero es un aviso, no un error: el dato
 * que se ve es real, solo que viejo. El texto ya viene traducido con su
 * fecha («Datos del {fecha}. El motor no responde.», ui.system.staleData).
 *
 * Reintento: `onRetry` (recarga en cliente, p. ej. AlertsManager) o
 * `retryHref` (enlace a la misma página). Sin ninguno, `router.refresh()`
 * vuelve a ejecutar las lecturas del servidor conservando la URL.
 */
export function StaleDataBanner({
    cachedAtText,
    retryLabel,
    retryHref,
    onRetry,
    retryDisabled,
}: {
    /** Texto ya traducido con la fecha de la copia («Datos del …»). */
    cachedAtText: string;
    /** Texto del botón de reintento. */
    retryLabel: string;
    /** Destino explícito del reintento (la propia página). */
    retryHref?: string;
    /** Reintento en cliente; si viene, manda sobre `router.refresh()`. */
    onRetry?: () => void;
    /** Reintento en curso: botón bloqueado hasta que la lectura responda o venza. */
    retryDisabled?: boolean;
}) {
    const router = useRouter();
    return (
        <div
            className="flex flex-col items-start gap-3 rounded-xl border border-gray-700/60 bg-gray-800/20 p-4 text-sm sm:p-5"
            role="status"
        >
            <p className="flex items-center gap-2 font-semibold text-gray-300">
                <AlertTriangle aria-hidden="true" className="h-4 w-4 shrink-0" />
                {cachedAtText}
            </p>
            <div className="flex flex-wrap items-center gap-3">
                {retryHref ? (
                    <a
                        className="inline-flex min-h-[44px] items-center gap-2 rounded-lg bg-gray-700/40 px-4 py-2 font-medium text-gray-200 hover:bg-gray-700/60"
                        href={retryHref}
                    >
                        <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                        {retryLabel}
                    </a>
                ) : (
                    <Button
                        aria-busy={retryDisabled || undefined}
                        className="min-h-[44px]"
                        disabled={retryDisabled}
                        onClick={onRetry ?? (() => router.refresh())}
                        type="button"
                    >
                        <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                        {retryLabel}
                    </Button>
                )}
            </div>
        </div>
    );
}
