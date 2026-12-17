/**
 * Valoracion por TIR para el accionista
 * (GET /api/companies/{ticker}/shareholder-irr).
 * Contrato del backend: data-engine/app/services/shareholder_irr_service.py
 * (value_company). Valoracion determinista: escenarios bear/base/bull con
 * TIR, valor por accion a la tasa exigida, valor ponderado (el oficial de
 * este motor, con su reconciliacion) y sensibilidad crecimiento x multiplo.
 * La tesis usa este motor y la ficha el DCF: dos metodos pueden dar valores
 * justos distintos de forma legitima. Estados no-ok (insufficient,
 * not_meaningful, not_applicable) se declaran con su motivo, nunca con
 * cifras inventadas.
 */
import { naFor } from '@/lib/format';
import type { TranslationKey } from '@/lib/i18n/t';

export type IrrScenario = 'bear' | 'base' | 'bull';

export type ShareholderIrrResponse = {
  status: 'ok' | 'insufficient' | 'not_meaningful' | 'not_applicable';
  ticker: string;
  as_of?: string;
  reason?: string;
  discount_rate?: number | null;
  discount_rate_source?: string | null;
  value_per_share?: Partial<Record<IrrScenario, number | null>>;
  weighted_value_per_share?: number | null;
  base_irr_10?: number | null;
  base_frozen_multiple_irr_10?: number | null;
  probabilities?: { choice: string; values: Partial<Record<IrrScenario, number>> };
  sensitivity?: { years: number; growths: number[]; multiples: number[]; irr: (number | null)[][] };
  warnings?: string[];
  method?: { chosen?: string; kind_reason?: string };
  /** Unidades verificadas del valor por acción. Ausente en corridas antiguas. */
  starting_point?: { price?: number | null; currency?: string | null; share_basis?: 'ordinary_share' | 'adr' | null } | null;
  /** Horizontes por escenario del backend: el exit_price base a 10 años es
   * el valor terminal que, con el precio de entrada, sostiene la TIR. */
  scenarios?: Partial<Record<IrrScenario, { horizons?: Record<string, { exit_price?: number | null; irr?: number | null }> }>>;
  /** Reconciliación interna del backend (scenario_model.build_reconciliation):
   * el ponderado cuadra con Σ p·valor de SUS escenarios. Viaja en la
   * respuesta desde H5 pero el tipo la descartaba y el panel no la pintaba. */
  reconciliation?: {
    engine?: string;
    official_key?: string;
    official_fair_value?: number | null;
    base_value?: number | null;
    expected_note?: string | null;
  } | null;
};

export const IRR_SCENARIOS: IrrScenario[] = ['bear', 'base', 'bull'];

export function irrScenarioKey(scenario: IrrScenario): TranslationKey {
  switch (scenario) {
    case 'bear':
      return 'research.shareholderIrr.scenarioBear';
    case 'bull':
      return 'research.shareholderIrr.scenarioBull';
    case 'base':
    default:
      return 'research.shareholderIrr.scenarioBase';
  }
}

export function irrStatusKey(status: 'insufficient' | 'not_meaningful' | 'not_applicable'): TranslationKey {
  switch (status) {
    case 'not_meaningful':
      return 'research.shareholderIrr.statusNotMeaningful';
    case 'not_applicable':
      return 'research.shareholderIrr.statusNotApplicable';
    case 'insufficient':
    default:
      return 'research.shareholderIrr.statusInsufficient';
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
