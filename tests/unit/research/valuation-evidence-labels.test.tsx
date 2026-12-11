import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ValuationSummaryCard } from '@/components/research/ValuationSummaryGrid';
import type { ValuationSummary } from '@/lib/research/valuation-summary';

// Auditoría 7, hallazgo 17: «capital circulante» en minúscula. La etiqueta
// del mapa (metric-labels) va en minúscula porque en mitad de frase así
// toca; pero en la lista de evidencias encabeza la fila, así que el
// componente la capitaliza al pintarla (sin tocar el mapa: el texto
// generado de la tesis usa el mismo token en mitad de frase).
const item: ValuationSummary = {
  ticker: 'DEMO',
  fair_value: { value: 100, currency: 'USD', label: 'Motor de valoración', as_of: '2026-10-29', publishable: true, stale: false },
  reverse_dcf: { status: 'ok', required_revenue_growth: 0.08, as_of: '2026-10-29', source: 'Modelo persistido', market_price: 80, model_version_id: 1 },
  health: {
    status: 'not_evaluable', notice: 'Indicadores contables.', period_end: '2025-12-31',
    piotroski: {
      score: null, evaluated: 1, total: 9, methodology_url: 'https://example.com/p',
      signals: [
        {
          id: 'roa', label: 'Rentabilidad positiva', formula: 'NI / A > 0', point: 1, missing_input: null,
          evidence: [{ fact_id: 7, metric: 'working_capital', value: 1000, unit: 'USD', period_end: '2025-12-31', source_type: 'yahoo_fundamentals', source_url: 'https://example.com/e' }],
        },
      ],
    },
    altman: { score: null, status: 'not_evaluable', variant: 'Z_double_prime', reason: undefined, methodology_url: 'https://example.com/a' },
  },
};
const quote = { symbol: 'DEMO', price: 80, currency: 'USD' };

describe('ValuationSummaryCard: etiqueta de evidencia con mayúscula inicial', () => {
  it('«Capital circulante: …» al encabezar la fila', () => {
    render(<ValuationSummaryCard item={item} quote={quote} />);
    expect(screen.getByText(/Capital circulante:/)).toBeInTheDocument();
    expect(screen.queryByText(/capital circulante:/)).toBeNull();
  });
});
