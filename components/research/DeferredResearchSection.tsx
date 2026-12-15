import { Suspense, type ReactNode } from 'react';
import { CompanyHeaderQuoteSkeleton } from './CompanyHeaderQuoteSkeleton';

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

/** Do not await a section while constructing the company shell. */
export function DeferredResearchSection(props: Parameters<typeof ResearchSectionContent>[0]) {
    return <Suspense fallback={<CompanyHeaderQuoteSkeleton />}><ResearchSectionContent {...props} /></Suspense>;
}
