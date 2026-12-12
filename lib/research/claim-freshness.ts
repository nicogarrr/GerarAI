/**
 * Frescura de las afirmaciones vivas
 * (GET /api/companies/{ticker}/claim-freshness).
 * Contrato del backend: data-engine/app/services/claim_freshness_service.py
 * (build_claim_freshness). Antiguedad desde la ultima revision registrada;
 * las nunca revisadas se miden desde su creacion. La antiguedad no dice si
 * la afirmacion es cierta, solo si toca revisarla. El claim_id interno no
 * se pinta en la UI (solo como clave React).
 */
import type { TranslationKey } from '@/lib/i18n/t';

export type ClaimFreshnessState = 'al_dia' | 'caducada' | 'nunca_revisada';

export type ClaimFreshnessItem = {
  claim_id: number;
  statement: string;
  status: string;
  last_reviewed_at: string | null;
  age_days: number;
  age_basis: 'last_reviewed_at' | 'created_at';
  state: ClaimFreshnessState;
};

export type ClaimFreshnessResponse = {
  ticker: string;
  as_of: string;
  threshold_months: number;
  counts: { al_dia: number; caducada: number; nunca_revisada: number };
  needs_review: number;
  claims: ClaimFreshnessItem[];
  note: string;
};

export function claimFreshnessStateKey(state: ClaimFreshnessState): TranslationKey {
  switch (state) {
    case 'caducada':
      return 'research.claimFreshness.stateStale';
    case 'nunca_revisada':
      return 'research.claimFreshness.stateNever';
    case 'al_dia':
    default:
      return 'research.claimFreshness.stateFresh';
  }
}
