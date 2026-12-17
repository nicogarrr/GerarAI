import { fireEvent, render, screen } from '@testing-library/react';
import { prerender } from 'react-dom/static';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/headers', () => ({
  cookies: async () => ({ get: () => undefined }),
  headers: async () => ({ get: () => null }),
}));

import { TrackRecordMain } from '@/app/(root)/track-record/TrackRecordMain';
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
  horizon_counts: {},
  pending_sample: [],
  pending_total: 0,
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
  it('al volver recupera la decisión exacta y sus desplegables, incluso si cambia el orden del mismo ticker', async () => {
    const mount = async (ids: number[]) => {
      const panel = await DecisionLedgerPanel({
        data: { ...data, entries_total: ids.length, entries: ids.map(id => ({ ...data.entries[0], id })) },
      });
      return render(<TrackRecordMain>{panel}</TrackRecordMain>);
    };
    const links = () => screen.getAllByRole('link', { name: 'ASTS' });
    const first = await mount([1, 2, 3]);
    const details = first.container.querySelectorAll('details');
    fireEvent.click(details[0].querySelector('summary')!);
    fireEvent.click(details[2].querySelector('summary')!);
    expect(Array.from(details, d => d.open)).toEqual([true, false, true]);
    links()[2].addEventListener('click', event => event.preventDefault(), { once: true });
    fireEvent.click(links()[2]);
    expect(JSON.stringify(window.history.state)).not.toContain('Foso y caja');
    first.unmount();
    const back = await mount([3, 1, 2]);
    expect(links()[0]).toHaveFocus();
    expect(Array.from(back.container.querySelectorAll('details'), d => d.open)).toEqual([true, true, false]);
  });

  it('fila compacta con exceso a 30 d y detalle tras desplegable', async () => {
    const markup = await html(data);
    expect(markup).toContain('Libro de decisiones: qué dijimos y qué pasó');
    expect(markup).toContain('ASTS');
    expect(markup).toContain('Expertos');
    expect(markup).toContain('borrador');
    expect(markup).toMatch(/30d: \+10[,.]0\s*%/);
    expect(markup).toContain('90 d: pendiente hasta el 05/04/2026');
    expect(markup).toContain('30 d: 1 verificadas + 0 pendientes + 0 no verificables (sin precio para comprobarlas) = 1 decisiones');
    expect(markup).toContain('365 d: 0 verificadas + 1 pendientes + 0 no verificables (sin precio para comprobarlas) = 1 decisiones');
    expect(markup).toContain('Muestra pendiente de verificar');
    expect(markup).toContain('05/01/2026');
    // Detalle (tesis, disenso, invalidación, citas) dentro de <details>.
    expect(markup).toContain('<details>');
    expect(markup).toContain('Foso y caja');
    expect(markup).toContain('fiscal en contra');
    expect(markup).toContain('Sin lanzamientos en 2026');
    expect(markup).toContain('https://example.com/10k');
  });

  it('libro sin entradas pero con recomendaciones pendientes lista la muestra con vencimientos', async () => {
    const markup = await html({
      ...data, status: 'pending', entries_total: 0, entries: [],
      pending_total: 1,
      pending_sample: [{
        ticker: 'DEMO', decision_type: 'recommendation', decision_date: '2026-01-05',
        stance: 'estudiar', registered: false,
        horizons: [30, 90, 365].map((days) => ({
          days, status: 'pending',
          target_date: { 30: '2026-02-04', 90: '2026-04-05', 365: '2027-01-05' }[days as 30 | 90 | 365],
        })),
      }],
      horizon_counts: {
        '30': { total: 1, verified: 0, pending: 1, unverifiable: 0 },
        '90': { total: 1, verified: 0, pending: 1, unverifiable: 0 },
        '365': { total: 1, verified: 0, pending: 1, unverifiable: 0 },
      },
    } as DecisionLedger);
    expect(markup).not.toContain('Todavía no hay decisiones registradas');
    expect(markup).toContain('DEMO');
    expect(markup).toContain('30 d: pendiente hasta el 04/02/2026');
    expect(markup).toContain('90 d: pendiente hasta el 05/04/2026');
    expect(markup).toContain('365 d: pendiente hasta el 05/01/2027');
    expect(markup).toContain('Estudiar');
  });

  it('los conteos por horizonte cuadran: verificadas + pendientes + no verificables = total', async () => {
    // Auditoría: 780 predicciones y verificadas+pendientes sumaban 767;
    // las 13 no verificables no salían en la etiqueta.
    const markup = await html({
      ...data,
      horizon_counts: {
        '30': { total: 780, verified: 700, pending: 67, unverifiable: 13 },
        '90': { total: 780, verified: 600, pending: 167, unverifiable: 13 },
        '365': { total: 780, verified: 0, pending: 767, unverifiable: 13 },
      },
    } as DecisionLedger);
    expect(markup).toContain('30 d: 700 verificadas + 67 pendientes + 13 no verificables (sin precio para comprobarlas) = 780 decisiones');
    expect(markup).toContain('365 d: 0 verificadas + 767 pendientes + 13 no verificables (sin precio para comprobarlas) = 780 decisiones');
  });

  it('sin datos declara el vacío; sin respuesta declara el fallo', async () => {
    const empty = await html({ ...data, status: 'no_data', entries_total: 0, entries: [] });
    expect(empty).toContain('Todavía no hay decisiones registradas');
    const unavailable = await html(null);
    expect(unavailable).toContain('No se pudo cargar el libro de decisiones');
  });

  it('identifica cada desplegable y el significado de las cifras sin pasar el ratón', async () => {
    const markup = await html({
      ...data,
      entries_total: 2,
      entries: [data.entries[0], { ...data.entries[0], id: 2, ticker: 'DEMO', conviction: 0 }],
    });
    const doc = new DOMParser().parseFromString(markup, 'text/html');
    const labels = Array.from(doc.querySelectorAll('summary'), (el) => el.textContent);
    expect(labels).toHaveLength(2);
    expect(labels[0]).toMatch(/Qué dijimos.*ASTS.*2026.*Expertos/);
    expect(labels[1]).toMatch(/Qué dijimos.*DEMO.*2026.*Expertos/);
    expect(doc.body.textContent).toContain('Exceso frente a SPY');
    expect(doc.body.textContent).not.toContain('Convicción N/D');
    expect(doc.body.textContent).toMatch(/Convicción 0,0\s*%/);
  });

  it('citas sin título: conserva el enlace completo y evita imprimir la URL larga', async () => {
    const url = `https://example.invalid/reports/${'0123456789abcdef'.repeat(4)}/annual.pdf`;
    const markup = await html({
      ...data,
      entries: [{
        ...data.entries[0],
        citations: [
          { title: '10-K', url }, { url }, { title: url, url: ` ${url} ` },
          { title: 'Informe sin enlace', url: 'http-malformado' },
        ],
      }],
    });
    const doc = new DOMParser().parseFromString(markup, 'text/html');
    const links = Array.from(doc.querySelectorAll('details a'));
    expect(links.map((el) => el.textContent)).toEqual(['10-K', 'example.invalid', 'example.invalid']);
    expect(links.map((el) => el.getAttribute('href'))).toEqual([url, url, url]);
    expect(links[1].getAttribute('aria-label')).toMatch(/example.invalid, ASTS, .*Citas 2/);
    expect(links[2].getAttribute('aria-label')).toMatch(/example.invalid, ASTS, .*Citas 3/);
    expect(doc.body.textContent).toContain('Informe sin enlace');
    expect(doc.body.textContent).not.toContain(url);
  });

  it('no inventa un precio ausente ni oculta un precio reportado como cero', async () => {
    const entry = data.entries[0];
    const absent = await html({ ...data, entries: [{ ...entry, price_at_decision: undefined }] });
    const zero = await html({ ...data, entries: [{ ...entry, price_at_decision: 0 }] });
    expect(absent).not.toContain('Precio al decidir');
    expect(zero).toContain('Precio al decidir: 0,00 US$');
  });

  it('muestra pendiente: un estado desconocido no es pendiente y el truncado se declara', async () => {
    const entry = {
      ...data.entries[0],
      evaluations: [
        { horizon_days: 30, status: 'no_benchmark' },
        { horizon_days: 90, status: 'pending' },
        { horizon_days: 365, status: 'matured', realized_return: 0.1, excess_return: 0.05 },
      ],
    };
    const markup = await html({ ...data, entries: [entry] });
    // Solo el horizonte 90 d entra en la muestra pendiente; el desconocido
    // cuenta como no verificable en los conteos, no como pendiente eterno.
    expect(markup).toContain('Decisiones en seguimiento: 1.');
    expect(markup).toContain('90 d: pendiente hasta el 05/04/2026');
    expect(markup).not.toContain('30 d: pendiente');
    expect(markup).toContain('30 d: 0 verificadas + 0 pendientes + 1 no verificables (sin precio para comprobarlas) = 1 decisiones');

    const truncated = await html({
      ...data, status: 'pending', entries_total: 0, entries: [],
      pending_total: 3,
      pending_sample: [{
        ticker: 'DEMO', decision_type: 'recommendation', decision_date: '2026-01-05',
        stance: 'estudiar', registered: false,
        horizons: [{ days: 30, status: 'pending', target_date: '2026-02-04' }],
      }],
    } as DecisionLedger);
    expect(truncated).toContain('Decisiones en seguimiento: 3.');
    expect(truncated).toContain('Se muestran 1 de 3.');
  });
});
