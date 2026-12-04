import type { ResearchIndexScope, ResearchIndexSort } from '@/lib/research/index-filter';

/**
 * ¿Necesita el render del índice /research la clasificación de snapshots de
 * TODAS las empresas con tesis antes de pintar? Solo si el resultado visible
 * depende de ella: el ámbito «valuable» filtra por ella y cualquier orden
 * distinto de «relevance» (margen, valoración, cobertura) ordena por campos del
 * snapshot. En el resto (defecto: mine + relevance, y all + relevance) solo la
 * necesita el contador de la pestaña «valuable», que llega en su propio
 * <Suspense> (medido en prod, 3-dic-2026: la clasificación eran 14 s de 15,4 s).
 */
export function classificationBlocksRender(scope: ResearchIndexScope, sort: ResearchIndexSort): boolean {
    return scope === 'valuable' || sort !== 'relevance';
}
