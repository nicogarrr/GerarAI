import { formatNumber } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';

/**
 * Red flags contables (GET /api/companies/{ticker}/red-flags).
 * Contrato del backend: data-engine/app/services/red_flags_service.py
 * (compute_red_flags). Cada flag trae formula, inputs con fuente y huecos
 * declarados (sin_datos); nunca un 0 inventado.
 */
export type RedFlagStatus = 'alerta' | 'ok' | 'sin_datos' | 'no_aplica';

export type RedFlagInput = {
  fiscal_year: number | null;
  value: number | null;
  source: string | null;
  filed: string | null;
};

export type RedFlag = {
  key: string;
  label: string;
  status: RedFlagStatus;
  value: number | null;
  threshold: number | null;
  formula: string;
  inputs: Record<string, RedFlagInput>;
  missing_inputs: string[];
  detail: string | null;
};

export type RedFlagsResponse = {
  ticker: string;
  flags: RedFlag[];
  summary: { total: number; alertas: number; sin_datos: number; no_aplica: number };
  sector_model?: {
    key: string;
    complete: boolean | null;
    missing_core_metrics: string[];
    note: string | null;
  };
};

/**
 * Número sin formato compacto ni moneda, con separadores del locale
 * (1.234,56 en es, 1,234.56 en en). Sin valor pinta «N/D», nunca un 0.
 */
export function formatPlain(value: number | null, locale: Locale = DEFAULT_LOCALE): string {
  return formatNumber(value, {}, undefined, locale);
}

const STATUS_KEY: Record<RedFlagStatus, TranslationKey> = {
  alerta: 'research.redFlags.statusAlert',
  ok: 'research.redFlags.statusOk',
  no_aplica: 'research.redFlags.statusNotApplicable',
  sin_datos: 'research.redFlags.statusMissing',
};

export function redFlagStatusKey(status: RedFlagStatus): TranslationKey {
  return STATUS_KEY[status];
}
