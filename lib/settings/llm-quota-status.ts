import type { LlmUsage } from '@/lib/actions/llm-settings.actions';

/** Cuota semanal a partir de la que se avisa de que está casi agotada. */
export const LLM_QUOTA_ALMOST_OUT_PERCENT = 80;

export type LlmQuotaAlert =
  | { kind: 'exhausted'; label: string; until: string | null }
  | { kind: 'almost'; label: string; percent: number };

/**
 * Primera pata activa con la cuota agotada (o casi) de la cadena de la
 * plataforma, en lenguaje claro. Null si la IA va por clave propia (el consumo
 * lo gestiona su proveedor) o no hay dato de uso.
 */
export function llmQuotaAlert(usage: LlmUsage | null): LlmQuotaAlert | null {
  if (!usage || usage.source === 'tenant') return null;
  for (const leg of usage.legs) {
    if (leg.active && leg.state === 'limited') {
      return { kind: 'exhausted', label: leg.label, until: leg.limited_until };
    }
  }
  for (const leg of usage.legs) {
    const percent = leg.quota?.weekly?.percent;
    if (leg.active && typeof percent === 'number' && percent >= LLM_QUOTA_ALMOST_OUT_PERCENT) {
      return { kind: 'almost', label: leg.label, percent: Math.round(percent) };
    }
  }
  return null;
}
