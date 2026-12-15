'use server';

import { researchRequest } from '@/lib/research/client';

export interface TrackRecordPick {
  ticker: string;
  name: string;
  currency: string | null;
  currency_source?: 'snapshot' | 'company' | 'listing_suffix' | 'undeclared';
  entry_month: string;
  entry_price: number | null;
  entry_price_date: string | null;
  status: 'activo' | 'salio';
  exit_month: string | null;
  exit_price: number | null;
  exit_price_date: string | null;
  exit_pct: number | null;
  /** Retorno convertido a USD con FX fechado entrada/salida; null = no comparable con SPY. */
  exit_pct_usd?: number | null;
  spy_pct_exit: number | null;
  current_price: number | null;
  current_price_date: string | null;
  current_stale: boolean;
  pct_since_entry: number | null;
  pct_since_entry_usd?: number | null;
  spy_pct_since_entry: number | null;
  horizon_date: string | null;
  pct_90d: number | null;
  pct_90d_usd?: number | null;
  company_id?: number | null;
  spy_pct_90d: number | null;
  score?: number | null;
  rank?: number | null;
  entry_price_age_days?: number | null;
  pct_90d_net_est?: number | null;
  spy_pct_90d_net_est?: number | null;
}

export interface TrackRecordSummary90d {
  /** Moneda de comparacion del resumen (USD, como SPY). */
  currency?: string;
  picks_total: number;
  picks_matured_90d: number;
  picks_pending_90d?: number;
  first_horizon_date?: string | null;
  next_horizon_date?: string | null;
  picks_measured_90d: number;
  picks_missing_outcome_90d: number;
  /** Maduros con retorno local pero sin FX fechado: fuera de toda afirmacion vs SPY. */
  picks_missing_fx_90d?: number;
  /** Maduros con precio de entrada de mas de 7 dias: fuera de la cifra 90d. */
  picks_stale_entry_90d?: number;
  cohorts_matured_90d?: number;
  cohorts_measured_90d?: number;
  min_cohorts_for_claim?: number;
  evidence_status?: 'no_matured_measured' | 'insufficient_sample' | 'descriptive_history';
  distinct_tickers_measured_90d: number;
  median_pct_90d: number | null;
  mean_pct_90d?: number | null;
  median_spy_pct_90d: number | null;
  median_excess_vs_spy_90d: number | null;
  share_beating_spy_90d: number | null;
  share_negative_90d: number | null;
  median_pct_90d_net_est: number | null;
  median_excess_vs_spy_90d_net_est: number | null;
}

export interface TrackRecordCohort {
  month: string;
  as_of: string;
  funnel_version: string;
  universe_size: number;
  passed_count: number;
  picks_with_entry_price: number;
  entry_price_stale_gt_7d: number;
  non_usd_picks: number;
  rules_fingerprint?: string | null;
  completeness?: { price_coverage?: number; funnel_passed_count?: number } | null;
}

export interface TrackRecordCounts {
  registered_picks: number;
  without_ticker: number;
  duplicates_collapsed: number;
  table_rows: number;
  passed_count_total: number;
  currency_undeclared_rows: number;
}

export interface TrackRecordSummaryResponse {
  generated_at?: string | null;
  snapshots_count: number;
  horizon_days: number;
  counts?: TrackRecordCounts | null;
  summary_90d?: TrackRecordSummary90d;
  first_horizon_date?: string | null;
  next_horizon_date?: string | null;
  has_matured_history: boolean;
}

export interface TrackRecordResponse {
  /** Cuándo se calculó (caché fechada del backend, TTL 15 min); ausente en backends antiguos. */
  generated_at?: string | null;
  snapshots_count: number;
  history_label: string;
  months: string[];
  stale_threshold_days: number;
  horizon_days: number;
  spy: { available: boolean; source: string; latest_date: string | null };
  /** Alcance del historial: "all_picks" (todas las selecciones del embudo, no solo las ganadoras); ausente en backends antiguos. */
  history_scope?: 'all_picks';
  picks: TrackRecordPick[];
  counts?: TrackRecordCounts;
  /** Avisos fijos de medición (NO_MEDIDO PIT, sin retraso de ejecución, brutas, todas las selecciones); ausente en backends antiguos. */
  avisos_pit?: string[];
  cohorts?: TrackRecordCohort[];
  summary_90d?: TrackRecordSummary90d;
  summary_90d_top20?: TrackRecordSummary90d;
  selection_scope?: string;
  benchmark?: { symbol: string; currency: string; fx_applied: boolean; comparison_currency?: string; fx_basis?: string };
  cost_model?: {
    version: string;
    basis: string;
    round_trip_bps_usd?: number;
    round_trip_bps_non_usd_incl_fx?: number;
    round_trip_bps_benchmark?: number;
  };
}

export async function getTrackRecordSummary(): Promise<TrackRecordSummaryResponse | { error: string }> {
  try {
    return await researchRequest<TrackRecordSummaryResponse>('/api/propicks/track-record/summary');
  } catch (error) {
    console.error('getTrackRecordSummary error:', error);
    return { error: 'No se pudo cargar el resumen del histórico.' };
  }
}

/** Selecciones anteriores: track record vivo desde los snapshots mensuales congelados. */
export async function getTrackRecord(): Promise<TrackRecordResponse | { error: string }> {
  try {
    // Sin fast: el cliente da a esta ruta su presupuesto frío (30 s, sin reintento).
    return await researchRequest<TrackRecordResponse>('/api/propicks/track-record');
  } catch (error) {
    console.error('getTrackRecord error:', error);
    return { error: 'No se pudo cargar el histórico de selecciones.' };
  }
}
