import { prerender } from 'react-dom/static';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => ({ get: () => null }),
}));

import { DecisionLedgerPanel } from '@/components/research/DecisionLedgerPanel';
import type { DecisionLedger } from '@/lib/actions/decision-ledger.actions';

const summary = {
  samples: 1, distinct_companies: 1, median_realized_return: 0.2,
  excess_samples: 1, median_excess_return: 0.1,
  directional_samples: 1, directional_hit_rate: 1,
};
const emptySummary = { ...summary, samples: 0, excess_samples: 0, directional_samples: 0 };

const data: DecisionLedger = {
  status: 'ready',
  entries_total: 1,
  counts_by_type: { thesis: 0, recommendation: 0, expert: 1 },
  benchmark_ticker: 'SPY',
  horizon_days: [30, 90, 365],
  first_decision_date: '2026-01-05',
  first_maturity_date: '2026-02-04',
  summary: {
    thesis: { '30': emptySummary, '90': emptySummary, '365': emptySummary },
    recommendation: { '30': emptySummary, '90': emptySummary, '365': emptySummary },
    expert: { '30': summary, '90': emptySummary, '365': emptySummary },
  },
  biases: ['survivorship', 'lookahead', 'selection', 'overlap', 'benchmark_currency'],
  entries: [
    {
      id: 1, ticker: 'ASTS', decision_type: 'expert', source_status: 'draft',
      decision_date: '2026-01-05', stance: 'positive', conviction: null,
      conviction_basis: 'not_declared', declared_horizon_days: null,
      thesis_summary: 'Foso y caja', dissent: 'fiscal en contra',
      invalidation: ['Sin lanzamientos en 2026'],
      citations: [{ title: '10-K', url: 'https://example.com/10k', source: '', date: '' }],
      price_at_decision: 100, price_currency: 'USD', price_as_of: '2026-01-05',
      benchmark_ticker: 'SPY', benchmark_price_at_decision: 500,
      evaluations: [
        { horizon_days: 30, status: 'matured', realized_return: 0.2, excess_return: 0.1 },
        { horizon_days: 90, status: 'pending' },
        { horizon_days: 365, status: 'pending' },
      ],
      outcome: 'measured',
    },
  ],
};

const html = async (ledger: DecisionLedger | null) => {
  const panel = await DecisionLedgerPanel({ data: ledger });
  const { prelude } = await prerender(panel);
  return new Response(prelude).text();
};

describe('libro de decisiones', () => {
  it('fila compacta con exceso a 30 d y detalle tras desplegable', async () => {
    const markup = await html(data);
    expect(markup).toContain('Libro de decisiones: qué dijimos y qué pasó');
    expect(markup).toContain('ASTS');
    expect(markup).toContain('Expertos');
    expect(markup).toContain('borrador');
    expect(markup).toMatch(/30d: \+10[,.]0\s*%/);
    expect(markup).toContain('90d: N/D');
    // Detalle (tesis, disenso, invalidación, citas) dentro de <details>.
    expect(markup).toContain('<details>');
    expect(markup).toContain('Foso y caja');
    expect(markup).toContain('fiscal en contra');
    expect(markup).toContain('Sin lanzamientos en 2026');
    expect(markup).toContain('https://example.com/10k');
  });

  it('sin datos declara el vacío; sin respuesta declara el fallo', async () => {
    const empty = await html({ ...data, status: 'no_data', entries_total: 0, entries: [] });
    expect(empty).toContain('Todavía no hay decisiones registradas');
    const unavailable = await html(null);
    expect(unavailable).toContain('No se pudo cargar el libro de decisiones');
  });
});
