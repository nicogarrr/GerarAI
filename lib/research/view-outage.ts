/**
 * Decision pura para la vista activa de /research/[ticker]: que lectura fallida
 * cuenta como caida del motor. El predicado se inyecta (isBackendUnavailableError)
 * para que solo la caida reconocida degrade; todo lo demas se relanza.
 */
export type ViewSettledEntry =
  | { key: string; ok: true; value?: unknown }
  | { key: string; ok: false; reason: string; error?: unknown };

/**
 * Motivos de presupuesto sin `error` que cuentan como motor no disponible
 * (ver `findUnavailableViewFailure`): `settleResearchBatch` corta la lectura
 * colgada y la registra solo con el motivo.
 */
const BUDGET_TIMEOUT_REASONS = new Set(['timeout', 'abort']);

export function findUnavailableViewFailure(
  settled: readonly ViewSettledEntry[],
  isUnavailable: (error: unknown) => boolean,
): { key: string; reason: string } | null {
  for (const entry of settled) {
    // Un timeout de presupuesto (`settleResearchBatch`, 20 s) llega SIN
    // `error`: la lectura colgada no devolvió nada que clasificar, así que
    // el predicado no puede reconocerla. Para la ficha es la misma caída del
    // motor que un timeout de red (el guard ya lo pedía: «red/timeout y 5xx
    // degradan»): degrada a BackendOffline con reintento a la pestaña pedida
    // en vez de dejar que `viewData` relance un Error genérico y tumbe el
    // render RSC — con la navegación suave sin confirmar, el usuario se queda
    // en Resumen sin aviso y con la URL vieja (auditorías 6 §5 y 7 §8: el
    // backend no estaba caído del todo, estaba lento/colgado por el pool
    // agotado, así que la entrada de Tesis/Finanzas agotaba el presupuesto
    // mientras el snapshot rápido sí llegaba). Solo `timeout`/`abort`: un
    // fallo sin error y con otro motivo sigue sin degradar (se relanza).
    if (!entry.ok && (BUDGET_TIMEOUT_REASONS.has(entry.reason) || isUnavailable(entry.error))) {
      return { key: entry.key, reason: entry.reason };
    }
  }
  return null;
}

// El reintento apunta a la URL canónica de la pestaña (una fila de seis,
// 29-oct-2026), no al ?view= de módulo histórico.
import { MODULES, moduleHref } from '@/lib/research/research-views';
import { canonicalResearchCompanyHref } from '@/lib/research/canonical-ticker';

export function viewRetryHref(ticker: string, activeView: string, query: Record<string, unknown> = {}): string {
  const mod = MODULES.find((m) => m.key === activeView);
  const href = mod ? moduleHref(ticker, mod) : `/research/${encodeURIComponent(ticker)}`;
  const [target, anchor] = href.split('#', 2);
  const view = new URLSearchParams(target.split('?', 2)[1]).get('view') ?? undefined;
  // La pestaña canónica gana al parámetro histórico; la lista común sólo
  // reenvía selectores de lectura admitidos y descarta parámetros repetidos.
  const retry = canonicalResearchCompanyHref(ticker, { ...query, view });
  const hasTerminalFilters = view === 'valoracion' && ['metrics', 'years', 'periodicity'].some((key) =>
    typeof query[key] === 'string' && query[key].trim() !== '');
  const targetAnchor = anchor ?? (hasTerminalFilters ? 'terminal' : null);
  return `${retry}${targetAnchor ? `#${targetAnchor}` : ''}`;
}
