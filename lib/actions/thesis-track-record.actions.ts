'use server';

import { researchRequest } from '@/lib/research/client';
import type { components } from '@/lib/research/openapi.generated';

export type ThesisTrackRecord = components['schemas']['CompanyTrackRecordOut'];
export type TenantTrackRecord = components['schemas']['TenantTrackRecordOut'];

/** «Nuestro acierto» de una empresa; null si el backend no responde (la tesis no cae por ello). */
export async function getThesisTrackRecord(ticker: string): Promise<ThesisTrackRecord | null> {
  try {
    return await researchRequest<ThesisTrackRecord>(
      `/api/companies/${encodeURIComponent(ticker)}/track-record`,
      { timeoutMs: 8_000 },
    );
  } catch {
    return null;
  }
}

/** Acierto agregado del tenant (6 y 12 meses), por empresa. */
export async function getTenantTrackRecord(): Promise<TenantTrackRecord | null> {
  try {
    // Sin timeoutMs propio: el cliente da a esta ruta 20 s sin reintento (carga fría).
    return await researchRequest<TenantTrackRecord>('/api/thesis-track-record');
  } catch {
    return null;
  }
}
