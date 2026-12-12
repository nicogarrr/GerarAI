/**
 * Deuda neta canónica de la ficha (GET /api/companies/{ticker}/debt-leases).
 *
 * Una sola fuente para la cifra: deuda total − (caja + inversiones a corto
 * plazo) del mismo cierre oficial más reciente (trimestral o FY), con
 * fecha, tipo de cierre y URL por partida. Es la
 * misma fuente que usa la tesis por dentro (marcadores
 * `deuda.neta_sin_alquileres` / `deuda.neta_con_alquileres` en
 * `thesis_v2.py`): la cifra de Finanzas y la de la tesis coinciden por
 * construcción. La cifra que mostraba el TTM (`net_debt` = deuda − caja del
 * último trimestre, sin inversiones CP) ya no se pinta en la ficha.
 *
 * Funciones puras: sin inventar nada. Un valor ausente es N/D, nunca cero,
 * y un estado distinto de OFICIAL es «sin datos» con su motivo.
 */

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';
import { isoDateEs } from './ttm-display';

export type DebtLeasesPartKey =
  | 'total_debt'
  | 'cash_and_equivalents'
  | 'short_term_investments'
  | 'operating_lease_liabilities';

export type DebtLeasesPart = {
  value: number;
  fact_id?: number | null;
  source?: string | null;
  source_url?: string | null;
  reported_on?: string | null;
};

export type DebtLeasesReason = 'sin_deuda_total' | 'sin_caja_del_mismo_cierre';

/**
 * Respuesta del endpoint. Las claves `net_debt_*` NO existen cuando el
 * estado es SIN_DATOS (el backend no las emite), así que son opcionales.
 */
export type DebtLeasesResponse = {
  ticker: string;
  as_of?: string | null;
  unit: string;
  status: string;
  date?: string | null;
  /** Tipo del cierre elegido: 'FY' | 'Q1'..'Q4' (backend A17); ausente en respuestas viejas. */
  period_kind?: string | null;
  parts?: Partial<Record<DebtLeasesPartKey, DebtLeasesPart>> | null;
  net_debt_ex_operating_leases?: number | null;
  operating_lease_liabilities?: number | null;
  net_debt_with_operating_leases?: number | null;
  operating_leases_may_be_partial?: boolean | null;
  short_term_investments_included?: boolean | null;
  reason?: DebtLeasesReason | string | null;
  note?: string | null;
};

/** Partidas en el orden en que se enseñan (la de deuda primero). */
export const DEBT_LEASES_PART_ORDER: readonly DebtLeasesPartKey[] = [
  'total_debt',
  'cash_and_equivalents',
  'short_term_investments',
  'operating_lease_liabilities',
] as const;

const PART_LABEL_KEY: Record<DebtLeasesPartKey, TranslationKey> = {
  total_debt: 'research.debtLeases.partTotalDebt',
  cash_and_equivalents: 'research.debtLeases.partCash',
  short_term_investments: 'research.debtLeases.partShortTermInvestments',
  operating_lease_liabilities: 'research.debtLeases.partOperatingLeases',
};

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/** Hay cifra que enseñar solo con estado OFICIAL y deuda neta finita. */
type VerifiedDebtLeases = DebtLeasesResponse & { net_debt_ex_operating_leases: number };

export function debtLeasesHasData(data: DebtLeasesResponse | null | undefined): data is VerifiedDebtLeases {
  return (
    data !== null &&
    data !== undefined &&
    data.status === 'OFICIAL' &&
    isFiniteNumber(data.net_debt_ex_operating_leases)
  );
}

/**
 * Cifra principal: la deuda neta SIN arrendamientos, la misma que imprime
 * la tesis (`deuda.neta_sin_alquileres`). La cifra CON arrendamientos va
 * como línea secundaria cuando existe; si es null no se supone cero.
 */
export function debtLeasesHeadline(
  data: DebtLeasesResponse | null | undefined,
): { value: number; withLeases: number | null } | null {
  if (!debtLeasesHasData(data)) return null;
  return {
    value: data.net_debt_ex_operating_leases,
    withLeases: isFiniteNumber(data.net_debt_with_operating_leases)
      ? data.net_debt_with_operating_leases
      : null,
  };
}

/** Partidas presentes, en el orden fijo del panel. */
export function debtLeasesParts(
  data: DebtLeasesResponse | null | undefined,
): { key: DebtLeasesPartKey; part: DebtLeasesPart }[] {
  if (!data?.parts) return [];
  return DEBT_LEASES_PART_ORDER.filter((key) => {
    const part = data.parts?.[key];
    return part !== undefined && part !== null && isFiniteNumber(part.value);
  }).map((key) => ({ key, part: data.parts?.[key] as DebtLeasesPart }));
}

export function debtLeasesPartLabelKey(key: DebtLeasesPartKey): TranslationKey {
  return PART_LABEL_KEY[key];
}

/** Fecha del cierre: dd/mm/aaaa en español, aaaa-mm-dd en inglés. */
export function debtLeasesCloseDate(
  data: DebtLeasesResponse | null | undefined,
  locale: Locale = DEFAULT_LOCALE,
): string | null {
  if (!data?.date) return null;
  if (locale === 'es') return isoDateEs(data.date);
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(data.date);
  return match ? match[1] : null;
}

/** Motivo legible del SIN_DATOS; null si no hay motivo conocido. */
export function debtLeasesReasonKey(
  reason: DebtLeasesResponse['reason'],
): TranslationKey | null {
  if (reason === 'sin_deuda_total') return 'research.debtLeases.reasonNoTotalDebt';
  if (reason === 'sin_caja_del_mismo_cierre') return 'research.debtLeases.reasonNoCashSameClose';
  return null;
}

/** Tipo de cierre declarado (FY/Q1..Q4); null si el backend no lo trae o no es válido. */
export function debtLeasesPeriodKind(
  data: DebtLeasesResponse | null | undefined,
): string | null {
  const kind = data?.period_kind?.trim().toUpperCase();
  return kind && ['FY', 'Q1', 'Q2', 'Q3', 'Q4'].includes(kind) ? kind : null;
}
