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

// Claves literales (no plantilla): el guard check:i18n las cuenta como usadas
// y una clave de recorrido borrada del diccionario falla en el guard, no en pantalla.
const JOURNEY_KEYS: Record<HelpJourneyId, Record<'title' | 'goal' | 'step1' | 'step2' | 'step3' | 'cta', TranslationKey>> = {
  importar: { title: 'help.journeys.importar.title', goal: 'help.journeys.importar.goal', step1: 'help.journeys.importar.step1', step2: 'help.journeys.importar.step2', step3: 'help.journeys.importar.step3', cta: 'help.journeys.importar.cta' },
  tesis: { title: 'help.journeys.tesis.title', goal: 'help.journeys.tesis.goal', step1: 'help.journeys.tesis.step1', step2: 'help.journeys.tesis.step2', step3: 'help.journeys.tesis.step3', cta: 'help.journeys.tesis.cta' },
  aviso_tesis: { title: 'help.journeys.aviso_tesis.title', goal: 'help.journeys.aviso_tesis.goal', step1: 'help.journeys.aviso_tesis.step1', step2: 'help.journeys.aviso_tesis.step2', step3: 'help.journeys.aviso_tesis.step3', cta: 'help.journeys.aviso_tesis.cta' },
  fiscalidad: { title: 'help.journeys.fiscalidad.title', goal: 'help.journeys.fiscalidad.goal', step1: 'help.journeys.fiscalidad.step1', step2: 'help.journeys.fiscalidad.step2', step3: 'help.journeys.fiscalidad.step3', cta: 'help.journeys.fiscalidad.cta' },
  dca: { title: 'help.journeys.dca.title', goal: 'help.journeys.dca.goal', step1: 'help.journeys.dca.step1', step2: 'help.journeys.dca.step2', step3: 'help.journeys.dca.step3', cta: 'help.journeys.dca.cta' },
  alertas: { title: 'help.journeys.alertas.title', goal: 'help.journeys.alertas.goal', step1: 'help.journeys.alertas.step1', step2: 'help.journeys.alertas.step2', step3: 'help.journeys.alertas.step3', cta: 'help.journeys.alertas.cta' },
  whatif: { title: 'help.journeys.whatif.title', goal: 'help.journeys.whatif.goal', step1: 'help.journeys.whatif.step1', step2: 'help.journeys.whatif.step2', step3: 'help.journeys.whatif.step3', cta: 'help.journeys.whatif.cta' },
  propicks: { title: 'help.journeys.propicks.title', goal: 'help.journeys.propicks.goal', step1: 'help.journeys.propicks.step1', step2: 'help.journeys.propicks.step2', step3: 'help.journeys.propicks.step3', cta: 'help.journeys.propicks.cta' },
  cerebro: { title: 'help.journeys.cerebro.title', goal: 'help.journeys.cerebro.goal', step1: 'help.journeys.cerebro.step1', step2: 'help.journeys.cerebro.step2', step3: 'help.journeys.cerebro.step3', cta: 'help.journeys.cerebro.cta' },
};

export function journeyKeys(id: HelpJourneyId) {
  return JOURNEY_KEYS[id];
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
