import { Suspense, type ReactNode } from 'react';

/**
 * Plazo de un bloque diferido de la ficha: sin él, una lectura colgada
 * dejaba el esqueleto para siempre (carga por bloques sin plazo,
 * auditoría 5ab72dc7). 45 s queda dentro del techo de 60 s de la ruta
 * (ver RESEARCH_RENDER_MAX_DURATION_MS) y muy por encima del presupuesto
 * de lecturas en paralelo (20 s): solo corta lo colgado, no lo lento.
 */
export const RESEARCH_SECTION_DEADLINE_MS = 45_000;

export async function ResearchSectionContent({ build, onError, deadlineMs = RESEARCH_SECTION_DEADLINE_MS }: { build: () => Promise<ReactNode>; onError?: (error: unknown) => ReactNode; deadlineMs?: number }) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        return await Promise.race([
            build(),
            new Promise<never>((_, reject) => {
                timer = setTimeout(() => reject(new Error('section-deadline')), deadlineMs);
            }),
        ]);
    } catch (error) {
        if (onError) return onError(error);
        throw error;
    } finally {
        if (timer) clearTimeout(timer);
    }
}

/**
 * Reserva de una sección diferida: un panel genérico, nunca el esqueleto
 * de la cotización de cabecera. Reutilizar CompanyHeaderQuoteSkeleton en
 * cada sección apilaba al cambiar de pestaña varias falsas cabeceras
 * (precio, variación, tira OHLC y gráfico de ~690 px) que colapsaban al
 * llegar cada bloque: la pestaña parecía cargar a medias y el scroll
 * conservado (scroll={false}) aterrizaba en otro sitio. Se conserva una
 * reserva de altura comparable (40 rem) para no empeorar el CLS, sin
 * fingir la forma de una cotización que la sección no va a pintar.
 */
export function ResearchSectionSkeleton() {
    return (
        <div
            aria-busy="true"
            className="min-h-[40rem] space-y-3 rounded-xl border border-gray-800 bg-surface-1 p-4"
            data-testid="research-section-skeleton"
            role="status"
        >
            <div aria-hidden="true" className="space-y-3">
                <div className="h-4 w-40 max-w-full animate-pulse rounded bg-gray-800" />
                {[92, 81, 70, 59].map((width) => (
                    <div
                        aria-hidden="true"
                        className="h-4 animate-pulse rounded bg-gray-800"
                        key={width}
                        style={{ width: `${width}%` }}
                    />
                ))}
            </div>
        </div>
    );
}

/** Do not await a section while constructing the company shell. */
export function DeferredResearchSection(props: Parameters<typeof ResearchSectionContent>[0]) {
    return <Suspense fallback={<ResearchSectionSkeleton />}><ResearchSectionContent {...props} /></Suspense>;
}
