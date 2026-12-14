'use server';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type DecisionLedger = components['schemas']['DecisionLedgerOut'];
export type DecisionLedgerEntry = components['schemas']['DecisionLedgerEntryOut'];

/** Libro de decisiones (30/90/365 d); null si el backend no responde. */
export async function getDecisionLedger(): Promise<DecisionLedger | null> {
  try {
    return await researchRequest<DecisionLedger>('/api/decision-ledger?limit=50', {
      timeoutMs: 8_000,
    });
  } catch {
    return null;
  }
}
