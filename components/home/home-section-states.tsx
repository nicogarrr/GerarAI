'use client';
import { Skeleton } from '@/components/ui/skeleton';
import { useT } from '@/lib/i18n/client';

/**
 * Estados de carga/error compartidos por las secciones de /inicio.
 *
 * Vivían dentro de PersonalizedOverview; al sacar la sección de
 * oportunidades a su propio chunk (dynamic(), presupuesto JS por ruta)
 * las dos secciones necesitan el mismo esqueleto y el mismo aviso, y el
 * componente principal los sigue usando para cartera, alertas y watchlist.
 */

/**
 * Estado de carga por sección con el patrón de components/LoadingState.tsx: el
 * texto vive en un nodo `sr-only` y el esqueleto va `aria-hidden`. Antes cada
 * sección escribía su propio `role="status"` con `aria-label` (que no se
 * anuncia) y cuatro variantes distintas de `animate-pulse`.
 */
export function SectionSkeleton({ rows = 3, className }: { rows?: number; className?: string }) {
    const t = useT();
    return (
        <div className={className}>
            <span className="sr-only" role="status">{t('common.states.loading')}</span>
            <div aria-hidden="true" className="space-y-3">
                {Array.from({ length: rows }).map((_, index) => (
                    <Skeleton className="h-12 w-full" key={index} />
                ))}
            </div>
        </div>
    );
}

export function InlineSectionError({ message, onRetry }: { message: string; onRetry: () => void }) {
    const t = useT();
    const text = message.startsWith('ui.sectionError.') ? t(message as Parameters<typeof t>[0]) : message;
    return (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-900/60 bg-amber-950/20 p-3 text-sm text-amber-200" role="status">
            <span>{text}</span>
            <button type="button" onClick={onRetry} className="inline-flex min-h-11 min-w-11 items-center justify-center underline hover:text-amber-100">{t('common.actions.retry')}</button>
        </div>
    );
}
