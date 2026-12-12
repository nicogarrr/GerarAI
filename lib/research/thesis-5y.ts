/**
 * Proyeccion de tesis a 5 ejercicios (GET /api/companies/{ticker}/thesis-5y).
 * Contrato del backend: data-engine/app/services/thesis_projection_service.py
 * (ThesisProjectionService.project). Calculo determinista, sin LLM: tres
 * escenarios (bear/base/bull) con precio objetivo a 5 anos, margen de
 * seguridad contra el precio fechado y bloqueos declarados. Un objetivo
 * incoherente o fuera de rango pasa a N/D con razon, nunca se reordena.
 * El POST .../recalcular (cuota diaria, escritura) NO se cablea aqui: es
 * trabajo del sistema, no del usuario final.
 */
import { naFor } from '@/lib/format';
import type { TranslationKey } from '@/lib/i18n/t';

export type ProjectionFact = {
  valor: number | null;
  ejercicio: number | null;
  etiqueta: string;
  fuente: string | null;
  fuente_url: string | null;
  fuente_fecha: string | null;
};

export type ProjectionRate = {
  valor: number | null;
  etiqueta: string;
  base: string | null;
  fuente_url: string | null;
  fuente_fecha: string | null;
  source_urls?: string[];
};

export type ProjectionRow = {
  ejercicio: number;
  ingresos: number | null;
  fcf: number | null;
  bps: number | null;
  etiqueta: string;
  etiquetas: { ingresos: string; fcf: string; bps: string };
  crecimiento: ProjectionRate;
  margen_fcf: ProjectionRate;
};

export type ProjectionTarget = {
  valor: number | null;
  etiqueta: string;
  base: string | null;
  mos: number | null;
  bloqueos: unknown[];
  precio_actual: number | null;
  precio_fecha: string | null;
};

export type ProjectionScenario = {
  proyecciones: ProjectionRow[];
  precio_objetivo_5y: ProjectionTarget;
};

export type ThesisProjectionResponse = {
  ticker: string;
  model_type: string;
  model_version: string;
  generado_en: string;
  as_of: string;
  horizonte_anos: number;
  ejercicio_base: number | null;
  disclaimer: string;
  base: {
    ingresos: ProjectionFact;
    fcf: ProjectionFact;
    resultado_neto: ProjectionFact;
    acciones: ProjectionFact;
    crecimiento_base: ProjectionRate;
    margen_fcf_base: ProjectionRate;
    margen_neto_base: ProjectionRate;
  };
  ancla_precio_objetivo: string | null;
  escenarios: Record<'bear' | 'base' | 'bull', ProjectionScenario>;
  aviso_coherencia: string | null;
  persistido: {
    valuation_model_id: number;
    version: number;
    status: string;
    created_at: string | null;
  } | null;
};

export const PROJECTION_SCENARIOS: ('bear' | 'base' | 'bull')[] = ['bear', 'base', 'bull'];

export function projectionScenarioKey(scenario: 'bear' | 'base' | 'bull'): TranslationKey {
  switch (scenario) {
    case 'bear':
      return 'research.thesis5y.scenarioBear';
    case 'bull':
      return 'research.thesis5y.scenarioBull';
    case 'base':
    default:
      return 'research.thesis5y.scenarioBase';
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
