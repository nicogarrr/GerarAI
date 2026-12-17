/**
 * Historial de valoracion (GET /api/valuation/{ticker}/history).
 * Contrato del backend:
 * data-engine/app/services/historical_valuation_service.py
 * (HistoricalValuationService.build). Multiplos anuales point-in-time: solo
 * lo conocible en cada fecha (sin rellenar con cifras reexpresadas). Un
 * ano sin precio o sin fundamental es N/D, nunca un multiplo inventado.
 */
import { naFor } from '@/lib/format';

export type ValuationHistoryPoint = {
  year: number;
  price: number | null;
  eps: number | null;
  fcf_per_share: number | null;
  revenue_per_share: number | null;
  pe: number | null;
  ev_to_ebitda: number | null;
  price_to_fcf: number | null;
  price_to_revenue: number | null;
  price_to_book: number | null;
  ev_to_fcf: number | null;
  ev_to_revenue: number | null;
  source_ids: Record<string, number | null>;
};

export type ValuationHistoryStats = {
  median: number | null;
  percentile_10: number | null;
  percentile_25: number | null;
  percentile_75: number | null;
  percentile_90: number | null;
};

export type ValuationHistoryResponse = {
  ticker: string;
  currency: string;
  adr_ratio: number | null;
  years_requested: number;
  series: ValuationHistoryPoint[];
  statistics: {
    pe: ValuationHistoryStats;
    ev_to_ebitda: ValuationHistoryStats;
    price_to_fcf: ValuationHistoryStats;
    price_to_revenue: ValuationHistoryStats;
    price_to_book: ValuationHistoryStats;
    ev_to_fcf: ValuationHistoryStats;
    ev_to_revenue: ValuationHistoryStats;
  };
  coverage: {
    points: number;
    complete_valuation_points: number;
    missing_by_metric: Record<string, number[]>;
  };
  split_basis: {
    rule: string;
    splits: { effective_date: string; ratio: string }[];
    price_basis_unknown_years: number[];
  };
  point_in_time: {
    as_of: string;
    price_rule: string;
    fact_rule: string;
    restatements: string;
    excluded_not_public: { metric: string; fiscal_year: number; known_on: string | null; filed_known: boolean }[];
  };
  definitions: {
    price: string;
    fcf_per_share: string;
    revenue_per_share: string;
    pe: string;
    ev_to_ebitda: string;
    price_to_fcf: string;
    price_to_revenue: string;
    price_to_book: string;
    ev_to_fcf: string;
    ev_to_revenue: string;
  };
};

export function formatPct(value: number | null | undefined, locale: 'es' | 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return naFor(locale);
  return `${new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)} %`;
}

export function formatPlain(value: number | null | undefined, locale: 'es' | 'en', digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return naFor(locale);
  return new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}
