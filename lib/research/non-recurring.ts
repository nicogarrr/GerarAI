/**
 * Partidas no recurrentes etiquetadas por el emisor
 * (GET /api/companies/{ticker}/non-recurring).
 * Contrato del backend: data-engine/app/services/non_recurring_service.py
 * (build_non_recurring). Solo lo que el emisor etiqueta en su 10-K, con
 * fuente y fecha; lo no etiquetado no aparece y no significa que no exista.
 * El fact_id interno no se pinta en la UI.
 */
import { naFor } from '@/lib/format';
import type { TranslationKey } from '@/lib/i18n/t';


export type NonRecurringDirection = 'cargo' | 'plusvalia' | 'minusvalia' | 'signo_inesperado' | 'nulo';

export type NonRecurringItem = {
  date: string;
  metric: string;
  label: string;
  kind: 'charge' | 'gain_loss';
  direction: NonRecurringDirection;
  amount: number;
  unit: string;
  pct_of_net_income: number | null;
  pct_status: 'DERIVADO' | 'SIN_DATOS';
  status: 'OFICIAL';
  fact_id: number;
  source: string;
  source_url: string;
  reported_on: string | null;
};

export type NonRecurringResponse = {
  ticker: string;
  status: 'OFICIAL' | 'SIN_DATOS';
  as_of: string;
  coverage_note: string;
  items: NonRecurringItem[];
};

export function nonRecurringMetricKey(metric: string): TranslationKey {
  switch (metric) {
    case 'restructuring_charges':
      return 'research.nonRecurring.restructuring';
    case 'goodwill_impairment':
      return 'research.nonRecurring.goodwill';
    case 'asset_impairment':
      return 'research.nonRecurring.asset';
    case 'gain_on_sale_business':
      return 'research.nonRecurring.saleBusiness';
    default:
      return 'research.nonRecurring.other';
  }
}

export function nonRecurringDirectionKey(direction: NonRecurringDirection): TranslationKey {
  switch (direction) {
    case 'cargo':
      return 'research.nonRecurring.directionCharge';
    case 'plusvalia':
      return 'research.nonRecurring.directionGain';
    case 'minusvalia':
      return 'research.nonRecurring.directionLoss';
    case 'signo_inesperado':
      return 'research.nonRecurring.directionUnexpected';
    case 'nulo':
    default:
      return 'research.nonRecurring.directionZero';
  }
}

export function formatPct(value: number | null | undefined, locale: 'es' | 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return naFor(locale);
  return `${new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)} %`;
}

export function formatPlain(value: number | null | undefined, locale: 'es' | 'en', digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return naFor(locale);
  return new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}
