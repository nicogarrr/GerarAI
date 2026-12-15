import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { repairMojibake } from '@/lib/research/thesis-text';
import { translateMessage } from '@/lib/i18n/translate';
import { todayLocal } from '@/lib/format';

/**
 * thesis_service._catalysts manda la etiqueta del catalizador de resultados en
 * castellano; el catálogo en castellano guarda la misma frase. En inglés, si
 * coincide, se dice en inglés; otra etiqueta (tesis antiguas o redactadas) pasa tal cual.
 */
export function thesisCatalystLabel(label: string, locale: Locale, t: TranslateFn): string {
  const repaired = repairMojibake(label);
  return locale === 'en' && repaired.trim() === translateMessage('es', 'research.memo.catalystNextEarnings')
    ? t('research.memo.catalystNextEarnings')
    : repaired;
}

/** Fecha ISO (yyyy-mm-dd) de un catalizador, o null si no trae una legible. */
export function catalystDate(item: unknown): string | null {
  if (!item || typeof item !== 'object') return null;
  const date = (item as { date?: unknown }).date;
  if (typeof date !== 'string') return null;
  const day = date.trim().slice(0, 10);
  return /^\d{4}-\d{2}-\d{2}$/.test(day) ? day : null;
}

/**
 * Una sola verdad de fecha para catalizadores: un catalizador fechado en el
 * pasado (p. ej. mayo 2026 leído en diciembre) ya no es un catalizador, es
 * historia, y no se mezcla entre los próximos. Los fechados futuros van en
 * orden cronológico; los sin fecha, después, en su orden original.
 */
export function upcomingCatalysts<T>(items: readonly T[] | null | undefined, today = todayLocal()): T[] {
  return (items ?? [])
    .map((item, index) => ({ item, index, date: catalystDate(item) }))
    .filter(({ date }) => date === null || date >= today)
    .sort((a, b) => (a.date === null ? 1 : b.date === null ? -1 : a.date.localeCompare(b.date)) || a.index - b.index)
    .map(({ item }) => item);
}
