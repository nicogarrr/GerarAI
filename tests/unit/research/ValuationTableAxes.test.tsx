import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ValuationHistoryPanel } from '@/components/research/ValuationHistoryPanel';
import { ShareholderIrrPanel } from '@/components/research/ShareholderIrrPanel';
import { ThesisProjectionPanel } from '@/components/research/ThesisProjectionPanel';
import type { ValuationHistoryResponse } from '@/lib/research/valuation-history';
import type { ShareholderIrrResponse } from '@/lib/research/shareholder-irr';
import type { ProjectionRate, ProjectionTarget, ThesisProjectionResponse } from '@/lib/research/thesis-5y';

const stats = { median: 7.5, percentile_10: null, percentile_25: null, percentile_75: null, percentile_90: null };
const historyData: ValuationHistoryResponse = {
  ticker: 'SYN', currency: 'USD', adr_ratio: null, years_requested: 2,
  series: [2024, 2025].map((year) => ({
    year, price: 123.45, eps: 3.2, fcf_per_share: null, revenue_per_share: 21,
    pe: 38.58, ev_to_ebitda: null, price_to_fcf: null, price_to_revenue: null, price_to_book: null, ev_to_fcf: null, ev_to_revenue: year === 2024 ? 6 : 9, source_ids: {},
  })),
  statistics: { pe: { ...stats, median: 38.58 }, ev_to_ebitda: stats, price_to_fcf: stats, price_to_revenue: stats, price_to_book: stats, ev_to_fcf: { ...stats, median: null }, ev_to_revenue: stats },
  coverage: { points: 2, complete_valuation_points: 0, missing_by_metric: { ev_to_fcf: [2024, 2025] } },
  split_basis: { rule: '', splits: [], price_basis_unknown_years: [] },
  point_in_time: { as_of: '2026-03-10', price_rule: '', fact_rule: '', restatements: '', excluded_not_public: [] },
  definitions: { price: '', fcf_per_share: '', revenue_per_share: '', pe: 'P/E', ev_to_ebitda: 'EV/EBITDA', price_to_fcf: 'P/FCF', price_to_revenue: 'P/Sales', price_to_book: 'P/B', ev_to_fcf: 'EV/FCF', ev_to_revenue: 'EV/Revenue' },
};
const sensitivityData: ShareholderIrrResponse = {
  ticker: 'SYN', status: 'ok', weighted_value_per_share: 25.5,
  sensitivity: { years: 5, growths: [-0.05, 0, 0.05], multiples: [10, 15, 20, 25, 30], irr: [
    [null, 0.02, 0.03, 0.04, 0.05], [null, 0.03, 0.04, 0.05, 0.07], [0.02, 0.04, 0.05, 0.06, 0.09],
  ] },
};
const rate = (valor: number | null): ProjectionRate => ({ valor, etiqueta: '', base: null, fuente_url: null, fuente_fecha: null });
const fact = { valor: null, ejercicio: null, etiqueta: '', fuente: null, fuente_url: null, fuente_fecha: null };
const scenario = (margin: number) => ({
  proyecciones: [2026, 2027].map((ejercicio) => ({
    ejercicio, ingresos: 10000000, fcf: null, bps: null, etiqueta: '', etiquetas: { ingresos: '', fcf: '', bps: '' },
    crecimiento: rate(null), margen_fcf: rate(ejercicio === 2026 ? null : margin),
  })),
  precio_objetivo_5y: { valor: null, etiqueta: '', base: null, mos: null, bloqueos: [], precio_actual: 30, precio_fecha: '2026-03-10' },
});
const projections: ThesisProjectionResponse = {
  ticker: 'SYN', model_type: 'fixture', model_version: '1', generado_en: '2026-03-10', as_of: '2026-03-10',
  horizonte_anos: 5, ejercicio_base: 2025, disclaimer: '', ancla_precio_objetivo: null, aviso_coherencia: null, persistido: null,
  base: {
    ingresos: fact, fcf: fact, resultado_neto: fact, acciones: fact,
    crecimiento_base: rate(null), margen_fcf_base: rate(null), margen_neto_base: rate(null),
  },
  escenarios: { bear: scenario(0.02), base: scenario(0.04), bull: scenario(0.08) },
};

function expectAxis(name: string, rows: string[], lastColumn: string[]) {
  const panel = screen.getByRole('region', { name });
  expect(panel).toHaveAttribute('tabindex', '0');
  expect(panel).toHaveClass('scroll-affordance-x', 'overflow-x-auto');
  const table = within(panel).getByRole('table');
  const corner = within(table).getAllByRole('columnheader')[0];
  const headers = within(table).getAllByRole('rowheader');
  expect(headers.map((h) => h.textContent)).toEqual(rows);
  for (const header of [corner, ...headers]) {
    expect(header).toHaveClass('sticky', 'left-0', 'bg-gray-900');
    expect(header).toHaveAttribute('scope', header === corner ? 'col' : 'row');
    expect(header.parentElement?.firstElementChild).toBe(header);
  }
  expect(headers.map((h) => h.parentElement?.lastElementChild?.textContent)).toEqual(lastColumn);
}

describe.each(['es', 'en'] as const)('Valoración: ejes al desplazar la tabla (%s)', (locale) => {
  const es = locale === 'es';

  it('conserva ejercicio y mediana junto a EV/ventas', () => {
    render(<ValuationHistoryPanel data={historyData} locale={locale} />);
    expectAxis(es ? 'Historial de valoración' : 'Valuation history', ['2024', '2025', es ? 'Mediana' : 'Median'],
      es ? ['6,00', '9,00', '7,50'] : ['6.00', '9.00', '7.50']);
    // La fila Mediana tiene una celda por columna, como cada ejercicio:
    // sin colSpan que la desalinee de sus multiplos.
    const table = screen.getByRole('table');
    const rows = within(table).getAllByRole('row');
    const widths = rows.map((row) => row.children.length);
    expect(new Set(widths).size).toBe(1);
  });

  it('mantiene cada crecimiento junto a la TIR del último múltiplo', () => {
    render(<ShareholderIrrPanel data={sensitivityData} locale={locale} />);
    expectAxis(es ? 'Sensibilidad de la TIR a 5 años' : '5-year IRR sensitivity',
      es ? ['-5,00 %', '0,00 %', '5,00 %'] : ['-5.00 %', '0.00 %', '5.00 %'],
      es ? ['5,00 %', '7,00 %', '9,00 %'] : ['5.00 %', '7.00 %', '9.00 %']);
  });

  it('distingue el margen y el año de cada escenario sin rellenar el dato ausente', () => {
    render(<ThesisProjectionPanel data={projections} locale={locale} />);
    const labels = es ? ['Pesimista', 'Base', 'Optimista'] : ['Bear', 'Base', 'Bull'];
    const values = es ? ['2,00 %', '4,00 %', '8,00 %'] : ['2.00 %', '4.00 %', '8.00 %'];
    labels.forEach((name, i) => expectAxis(name, ['2026', '2027'], [es ? 'N/D' : 'N/A', values[i]]));
  });

  it('no crea tablas vacías ni regiones de scroll sin datos', () => {
    render(<>
      <ValuationHistoryPanel data={null} locale={locale} />
      <ShareholderIrrPanel data={null} locale={locale} />
      <ThesisProjectionPanel data={null} locale={locale} />
    </>);
    expect(screen.queryByRole('region')).toBeNull();
    expect(screen.queryByRole('table')).toBeNull();
  });
  const priceLabel = es ? 'Precio actual' : 'Current price';
  const mosLabel = es ? 'Margen de seguridad' : 'Margin of safety';
  const accepted: ProjectionTarget = { ...projections.escenarios.bear.precio_objetivo_5y, mos: 0, valor: 30 };
  function withBearTarget(target: ProjectionTarget) {
    // Keep the other axis fixtures undated so this exercise asserts only the tested scenario.
    const noPrice = { ...projections.escenarios.base, precio_objetivo_5y: {
      ...projections.escenarios.base.precio_objetivo_5y, precio_actual: null, precio_fecha: null,
    } };
    return { ...projections, escenarios: { bear: { ...projections.escenarios.bear, precio_objetivo_5y: target }, base: noPrice, bull: noPrice } };
  }

  it.each([null, 'garbage', '2026-02-30', '2026-03-11', '0'])('does not show a price or safety margin with an unusable date (%s)', priceDate => {
    render(<ThesisProjectionPanel data={withBearTarget({ ...accepted, mos: 0.15, precio_fecha: priceDate })} locale={locale} />);
    expect(screen.queryByText(new RegExp(priceLabel))).not.toBeInTheDocument();
    expect(screen.queryByText(new RegExp(mosLabel))).not.toBeInTheDocument();
    const targetLabel = es ? 'Precio objetivo a 5 años' : '5-year target price';
    expect(screen.getAllByText(new RegExp(`${targetLabel}: ${es ? 'N/D' : 'N/A'}$`))).toHaveLength(3);
  });

  it('preserves a genuine zero margin and the quoted calendar day', () => {
    render(<ThesisProjectionPanel data={withBearTarget(accepted)} locale={locale} />);
    expect(screen.getByText(new RegExp(`${priceLabel}.*(?:10 mar|Mar 10).*2026`))).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`${mosLabel} ${es ? '0,00' : '0[.]00'} %`))).toBeInTheDocument();
  });

  it('does not draw the safety margin if the quoted price is zero', () => {
    render(<ThesisProjectionPanel data={withBearTarget({ ...accepted, precio_actual: 0 })} locale={locale} />);
    expect(screen.queryByText(new RegExp(mosLabel))).not.toBeInTheDocument();
  });

  it('retains the saved version without rendering empty date parentheses', () => {
    const data = { ...projections, persistido: { valuation_model_id: 2, version: 3, status: 'saved', created_at: 'bad date' } };
    render(<ThesisProjectionPanel data={data} locale={locale} />);
    expect(screen.getByText(es ? 'Proyección guardada v3 (N/D)' : 'Saved projection v3 (N/A)')).toBeInTheDocument();
  });

});
