import type { ResearchLongTermModel } from '@/lib/actions/research.actions';

type Opportunity = ResearchLongTermModel['market_opportunity'];

const amount = (value: unknown) => value === null || Number.isFinite(value);
const strings = (value: unknown) => Array.isArray(value) && value.every((item) => typeof item === 'string');

// El GET recompone JSON histórico sin un esquema cerrado. La presencia de
// persistence (o incluso status=final) no garantiza un modelo renderizable.
export function hasModelPanel(model: ResearchLongTermModel): boolean {
  return !!model.scenarios && Object.values(model.scenarios).every((item) => item != null)
    && !!model.assumptions && !!model.source_coverage && !!model.historical_review
    && strings(model.missing_inputs) && typeof model.framework?.label === 'string'
    && strings(model.framework.revenue_drivers) && strings(model.framework.kpis)
    && !!model.quality_of_growth?.revenue_cagr && !!model.quality_of_growth?.fcf_margin_change
    && !!model.owner_earnings && !!model.reverse_dcf
    && (model.owner_earnings.missing_inputs == null || strings(model.owner_earnings.missing_inputs))
    && (model.reverse_dcf.missing_inputs == null || strings(model.reverse_dcf.missing_inputs))
    && Array.isArray(model.what_must_be_true) && model.what_must_be_true.every((item) => item != null)
    && Array.isArray(model.timeline) && model.timeline.every((item) => item != null);
}

// La tarjeta de valoración solo usa TAM y el total ascendente. No exigir
// SAM, SOM ni fórmulas aquí: pueden faltar sin invalidar los escenarios.
export function hasMarketSummary(market: Opportunity): boolean {
  return amount(market?.top_down?.tam?.value) && amount(market?.bottom_up?.value)
    && !!market.constraints
    && (market.constraints.binding_constraint == null || typeof market.constraints.binding_constraint === 'string')
    && typeof market.verdict?.label === 'string' && typeof market.verdict.conclusion === 'string';
}

export function hasMarketDetail(market: Opportunity): boolean {
  if (!hasMarketSummary(market)) return false;
  const { tam, sam, som } = market.top_down;
  // Coherencia TAM ≥ SAM ≥ SOM: un mercado atendible mayor que el total
  // (o negativo) es un dato roto, no una oportunidad; pintarlo como tres
  // tarjetas lo presentaba como hecho. Solo se ordena dentro de la misma
  // unidad: con unidades distintas no se compara ni se inventa conversión.
  const ordered = [tam, sam, som].every((metric) => metric?.value === null || (typeof metric?.value === 'number' && metric.value >= 0))
    && (!tam?.value || !sam?.value || tam.unit !== sam.unit || sam.value <= tam.value)
    && (!sam?.value || !som?.value || sam.unit !== som.unit || som.value <= sam.value)
    && (!tam?.value || !som?.value || tam.unit !== som.unit || som.value <= tam.value);
  if (!ordered) return false;
  return [tam, sam, som].every((metric) => amount(metric?.value) && (metric.value === null || typeof metric.unit === 'string'))
    && typeof market.verdict.confidence === 'string'
    && Array.isArray(market.bottom_up.formulas)
    && market.bottom_up.formulas.every((item) =>
      typeof item?.label === 'string' && amount(item.value)
      && (item.value !== null || typeof item.status === 'string')
      && (item.unit == null || typeof item.unit === 'string')
      && (item.missing_inputs == null || strings(item.missing_inputs)),
    );
}
