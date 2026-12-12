/**
 * Recorridos guiados de la ayuda: cada uno termina en la pantalla real
 * donde se hace la tarea (nada de muros de texto). Los textos viven en
 * i18n `help.journeys.<id>`; aquí solo id, destino y sinónimos de búsqueda
 * (es/en) para que el buscador encuentre «extracto», «720» o «promediar».
 */
import type { TranslationKey } from '@/lib/i18n/t';

export type HelpJourneyId =
  | 'importar' | 'tesis' | 'aviso_tesis' | 'fiscalidad' | 'dca'
  | 'alertas' | 'whatif' | 'propicks' | 'cerebro';

export interface HelpJourney {
  id: HelpJourneyId;
  /** Ruta real del recorrido (verificada contra app/(root)). */
  href: string;
  keywords: string;
}

export const HELP_JOURNEYS: HelpJourney[] = [
  { id: 'importar', href: '/portfolio', keywords: 'importar extracto broker ibkr conciliar posiciones efectivo duplicar statement import reconcile cash' },
  { id: 'tesis', href: '/research', keywords: 'tesis crear publicar generar supuestos escenarios invalidacion thesis publish assumptions' },
  { id: 'aviso_tesis', href: '/alerts', keywords: 'aviso tesis cambio supuesto decision peso fuente reapertura alert thesis change decide' },
  { id: 'fiscalidad', href: '/taxes', keywords: 'fiscalidad impuestos hacienda modelo 720 dividendos ganancias irpf taxes spain' },
  { id: 'dca', href: '/propicks?tab=oportunidades', keywords: 'dca compras periodicas promediar niveles zona compra periodic buying averaging' },
  { id: 'alertas', href: '/alerts', keywords: 'alertas notificaciones materialidad canal entrega ruido alerts notifications delivery' },
  { id: 'whatif', href: '/portfolio/what-if', keywords: 'what-if escenarios divisa concentracion tipos estres atribucion scenario currency rates' },
  { id: 'propicks', href: '/propicks', keywords: 'propicks score motivos backtest indice comparable candidatos picks reasons' },
  { id: 'cerebro', href: '/research/assistant', keywords: 'cerebro chat preguntas fuentes citas biblioteca pausa cuota brain ask citations quota' },
];

export function journeyKeys(id: HelpJourneyId): Record<'title' | 'goal' | 'step1' | 'step2' | 'step3' | 'cta', TranslationKey> {
  return {
    title: `help.journeys.${id}.title`,
    goal: `help.journeys.${id}.goal`,
    step1: `help.journeys.${id}.step1`,
    step2: `help.journeys.${id}.step2`,
    step3: `help.journeys.${id}.step3`,
    cta: `help.journeys.${id}.cta`,
  } as Record<'title' | 'goal' | 'step1' | 'step2' | 'step3' | 'cta', TranslationKey>;
}

/** Normaliza para buscar sin acentos ni mayúsculas («fiscalidad» = «Fiscalidad»). */
export function normalizeHelpQuery(value: string): string {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim();
}

/** Coincidencia por tokens: todas las palabras deben aparecer en el texto. */
export function helpMatches(query: string, haystack: string): boolean {
  const q = normalizeHelpQuery(query);
  if (!q) return true;
  const text = normalizeHelpQuery(haystack);
  return q.split(/\s+/).every((token) => text.includes(token));
}
