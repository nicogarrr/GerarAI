import type { View } from '@/lib/research/research-views';
import { splitSettleByEntry, type ResearchSettled } from '@/lib/research/parallel-fetch';

/**
 * Workspace de la seccion de ENTRADA de cada pestana: solo su caida reconocida
 * del motor degrada la pagina entera a BackendOffline; el resto de secciones
 * muestran un aviso inline. Overview no tiene entrada (todo va a `rest`).
 */
export const ENTRY_WORKSPACE: Partial<Record<View, string>> = {
  thesis: 'thesis',
  financials: 'financials',
  valuation: 'valuation',
  changes: 'changes',
  documents: 'documents',
};

/** Parte las lecturas de la vista activa: solo la de ENTRADA bloquea el primer arbol. */
export function splitViewReads<T>(
  view: View,
  tasks: Array<{ key: string; promise: Promise<T> }>,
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
