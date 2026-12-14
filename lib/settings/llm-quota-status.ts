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
    // Cualquier ventana agotada cuenta, aunque `state` venga en ok de un
    // backend viejo: la mensual al 100 % no avisaba (2026-12-14).
    const windows = [leg.quota?.rolling, leg.quota?.weekly, leg.quota?.monthly];
    const exhausted = windows.filter(
      (window) => window?.status === 'rate-limited'
        || (typeof window?.percent === 'number' && window.percent >= 100),
    );
    if (leg.active && (leg.state === 'limited' || exhausted.length > 0)) {
      const resets = exhausted
        .map((window) => window?.resetsAt)
        .filter((value): value is string => typeof value === 'string')
        .sort();
      return { kind: 'exhausted', label: leg.label, until: leg.limited_until ?? resets.at(-1) ?? null };
    }
  }
  for (const leg of usage.legs) {
    const percents = [leg.quota?.rolling?.percent, leg.quota?.weekly?.percent, leg.quota?.monthly?.percent]
      .filter((value): value is number => typeof value === 'number');
    const percent = percents.length > 0 ? Math.max(...percents) : undefined;
    if (leg.active && percent !== undefined && percent >= LLM_QUOTA_ALMOST_OUT_PERCENT) {
      return { kind: 'almost', label: leg.label, percent: Math.round(percent) };
    }
  }
  return null;
}
