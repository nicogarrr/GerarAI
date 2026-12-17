import { cache } from 'react';

import { researchRequest } from '@/lib/research/client';

export type FairValueSource = 'tesis' | 'motor' | 'motor_orientativo';

/**
 * Lectura canónica del valor justo de una empresa.
 *
 * El backend (app/services/fair_value_service.py) aplica UNA precedencia:
 * tesis publicada vigente > motor publicable > tesis publicada antigua >
 * motor orientativo. La ficha consume esta misma lectura para que el Resumen,
 * la valoración y el informe no muestren cifras distintas como «valor justo».
 *
 * `value: null` es una respuesta VÁLIDA (no hay cifra publicable) con su
 * `reason`; `null` como respuesta completa solo significa que la lectura falló.
 */
export type CanonicalFairValue = {
  value: number | null;
  /** Rango bajista–alcista de la MISMA tesis/corrida que da la cifra, en la
   *  misma base por acción cotizada; null si la fuente no trae ambos
   *  extremos. Nunca se reconstruye en el cliente. */
  scenario_range?: { low: number; high: number } | null;
  /** Base y esperado de la MISMA corrida/tesis que da `value`, misma base
   *  por acción cotizada. `value` es el esperado si existe; si el esperado
   *  está retenido, expected_value es null y el base no se disfraza. */
  base_value?: number | null;
  expected_value?: number | null;
  /** Bloqueos de publicación de la corrida que da la cifra (orientativo). */
  publication_blockers?: string[];
  source: FairValueSource | null;
  label: string;
  publishable: boolean;
  as_of: string | null;
  thesis_version: number | null;
  stale: boolean;
  rule: string | null;
  reason: string | null;
  missing_inputs?: string[];
  warnings?: unknown;
  /** Aviso de banda 0,2x-5x del motor, si la cifra cae fuera (A22). */
  plausibility_warning?: { code?: string; message_es?: string; ratio_to_price?: number; band?: number[] } | null;
  estimated_inputs?: string[];
  method_label?: string | null;
  currency?: string | null;
  ticker?: string;
  share_basis?: 'ordinary_share' | 'adr' | null;
  precedence?: string;
};

/** Misma lectura canónica que el resto de consumidores (A21): el parámetro
 *  decision_units ya no cambia la respuesta; se conserva por compatibilidad. */
export const getDecisionFairValue = cache(async (ticker: string): Promise<CanonicalFairValue | null> => {
  try {
    return await researchRequest<CanonicalFairValue>(
      `/api/valuation/${encodeURIComponent(ticker)}/fair-value?decision_units=true`,
      { cache: 'no-store' },
    );
  } catch {
    return null;
  }
});

export const getCanonicalFairValue = cache(
  async (ticker: string): Promise<CanonicalFairValue | null> => {
    try {
      const reading = await researchRequest<CanonicalFairValue>(
        `/api/valuation/${encodeURIComponent(ticker)}/fair-value`,
        { cache: 'no-store' },
      );
      if (!reading || typeof reading !== 'object') return null;
      return reading;
    } catch {
      // Bloque opcional: si el motor no responde, la ficha sigue sin inventar
      // una cifra. El resto de secciones conserva su propio estado honesto.
      return null;
    }
  },
);
