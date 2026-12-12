/**
 * Evolucion de margenes anuales (GET /api/companies/{ticker}/margin-trend).
 * Contrato del backend: data-engine/app/services/margin_trend_service.py
 * (build_margin_trend). Un margen usa ingresos y beneficio del MISMO cierre
 * y la MISMA divisa; el cambio en puntos solo compara con el ejercicio
 * anterior consecutivo. Sin alguno de los dos no hay margen (nunca cero).
 */
import { naFor } from '@/lib/format';
import type { TranslationKey } from '@/lib/i18n/t';


export type MarginKey = 'gross_margin' | 'operating_margin' | 'net_margin';

export type MarginEvidence = {
  value: number;
  fact_id: number;
  source: string;
  source_url: string | null;
  reported_on: string | null;
};

export type MarginPoint = {
  label: string;
  pct: number | null;
  prior_pct: number | null;
  change_pp: number | null;
  change_status: 'DERIVADO' | 'SIN_DATOS';
  status: 'DERIVADO' | 'SIN_DATOS';
  evidence: Record<string, MarginEvidence | null> | null;
};

export type MarginClose = {
  date: string;
  prior_date: string | null;
  margins: Record<MarginKey, MarginPoint>;
};

export type MarginTrendResponse = {
  ticker: string;
  status: 'DERIVADO' | 'SIN_DATOS';
  as_of: string;
  unit: string;
  unit_change: string;
  series: MarginClose[];
  note: string;
};

/** Hecho del numerador de cada margen (la evidencia trae revenue + numerador). */
export const MARGIN_NUMERATOR: Record<MarginKey, string> = {
  gross_margin: 'gross_profit',
  operating_margin: 'operating_income',
  net_margin: 'net_income',
};

export const MARGIN_KEYS: MarginKey[] = ['gross_margin', 'operating_margin', 'net_margin'];

export function marginLabelKey(key: MarginKey): TranslationKey {
  switch (key) {
    case 'gross_margin':
      return 'research.marginTrend.gross';
    case 'operating_margin':
      return 'research.marginTrend.operating';
    case 'net_margin':
    default:
      return 'research.marginTrend.net';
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
