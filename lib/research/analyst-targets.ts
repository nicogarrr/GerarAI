import { cache } from 'react';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type AnalystTargets = components['schemas']['AnalystTargets'];

/**
 * Consenso de analistas (agregado Yahoo) de una empresa, deduplicado por
 * render con React `cache`: la cabecera de la ficha, el panel de vistazo
 * rápido y el panel diferido de analistas piden lo mismo y comparten una
 * sola llamada al motor por render.
 *
 * Antes había dos fetchers del mismo endpoint: `getAnalystTargets`
 * (`?press=1`, 14 s) para el panel diferido y `getAnalystConsensus` (sin
 * press, 6 s) para Vistazo: dos instantáneas distintas del mismo consenso
 * en la misma ficha. Las notas de prensa (`press=1`) no las pintaba ningún
 * panel (AnalystTargetsView no las usa), así que el fetcher con press solo
 * añadía 3–7 s de latencia. Queda un solo fetcher; el panel diferido
 * reutiliza además la promesa SSR de Vistazo (`initial`) cuando existe.
 * null = no disponible (nunca un dato inventado).
 */
export const getAnalystConsensus = cache(async (symbol: string): Promise<AnalystTargets | null> => {
  try {
    return await researchRequest<AnalystTargets>(`/api/companies/${encodeURIComponent(symbol)}/analyst-targets`, { timeoutMs: 6000 });
  } catch {
    return null;
  }
});

/**
 * Alias histórico del fetcher único: `AnalystTargetsSection` y sus tests
 * importan este nombre. No es un segundo fetcher: es el mismo consenso,
 * sin `?press=1` (las notas de prensa no las pinta ningún panel).
 */
export const getAnalystTargets = getAnalystConsensus;
