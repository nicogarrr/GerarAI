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
};

export const IRR_SCENARIOS: IrrScenario[] = ['bear', 'base', 'bull'];

export function irrScenarioKey(scenario: IrrScenario): string {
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

export function irrStatusKey(status: 'insufficient' | 'not_meaningful' | 'not_applicable'): string {
  switch (status) {
    case 'not_meaningful':
      return 'research.shareholderIrr.status-not_meaningful';
    case 'not_applicable':
      return 'research.shareholderIrr.status-not_applicable';
    case 'insufficient':
    default:
      return 'research.shareholderIrr.status-insufficient';
  }
}

export function formatPct(value: number | null | undefined, locale: 'es' | 'en'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return locale === 'en' ? 'N/A' : 'N/D';
  return `${new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(value)} %`;
}

export function formatPlain(value: number | null | undefined, locale: 'es' | 'en', digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return locale === 'en' ? 'N/A' : 'N/D';
  return new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}
