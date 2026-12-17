import type { View } from '@/lib/research/research-views';
import { splitSettleByEntry, type ResearchEntry, type ResearchSettled } from '@/lib/research/parallel-fetch';

/**
 * Workspace de la seccion de ENTRADA de cada pestana: solo su caida reconocida
 * del motor degrada la pagina entera a BackendOffline; el resto de secciones
 * muestran un aviso inline.
 *
 * Ninguna pestaña alcanzable tiene entrada: Valoración la tenía y era el
 * bug de ASTS —su sección ya era diferida (<DeferredResearchSection>),
 * pero la página esperaba su workspace antes de devolver la carcasa, así
 * que pulsar la pestaña dejaba «Cargando…» más de 20 s (todo el
 * presupuesto) y solo la URL directa entraba, porque loading.tsx
 * streamea la carcasa. Sin entrada, la carcasa (identidad, pestañas,
 * precio) sale al instante y cada sección espera dentro de su Suspense
 * con presupuesto y reintento; si una falla, aviso inline con Reintentar
 * en esa sección, no la pestaña entera caída. Las claves heredadas
 * (thesis/financials/changes) ya no llegan como vista: asView las
 * resuelve a su pestaña contenedora.
 */
export const ENTRY_WORKSPACE: Partial<Record<View, string>> = {};

/** Parte las lecturas de la vista activa: solo la de ENTRADA bloquea el primer arbol. */
export function splitViewReads<T>(
  view: View,
  tasks: Array<ResearchEntry<T>>,
  budgetMs?: number,
) {
  const entryKey = ENTRY_WORKSPACE[view];
  return { entryKey, ...splitSettleByEntry(tasks, entryKey, budgetMs) };
}

/** Lecturas de entrada de la vista ya resueltas, las unicas que pueden tumbar la pagina a BackendOffline. */
export function entrySettledFor<T>(view: View, settled: ResearchSettled<T>[]): ResearchSettled<T>[] {
  const entryKey = ENTRY_WORKSPACE[view];
  return settled.filter((entry) => entry.key === entryKey);
}
