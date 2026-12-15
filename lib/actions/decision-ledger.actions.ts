'use server';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type DecisionLedger = components['schemas']['DecisionLedgerOut'];
export type DecisionLedgerEntry = components['schemas']['DecisionLedgerEntryOut'];

/** Libro de decisiones (30/90/365 d); null si el backend no responde. */
export async function getDecisionLedger(): Promise<DecisionLedger | null> {
  try {
    // Sin timeoutMs propio: el cliente da a esta ruta 20 s sin reintento (carga fría).
    return await researchRequest<DecisionLedger>('/api/decision-ledger?limit=50');
  } catch {
    return null;
  }
}
