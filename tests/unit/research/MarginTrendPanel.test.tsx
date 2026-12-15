import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { MarginTrendPanel } from '@/components/research/MarginTrendPanel';
import type { MarginPoint, MarginTrendResponse } from '@/lib/research/margin-trend';

function point(metric: string, pct: number | null, change: number | null): MarginPoint {
  return {
    label: metric,
    pct,
    prior_pct: pct !== null && change !== null ? pct - change : null,
    change_pp: change,
    status: pct !== null ? 'DERIVADO' : 'SIN_DATOS',
    change_status: change !== null ? 'DERIVADO' : 'SIN_DATOS',
    evidence: pct === null ? null : {
      [metric]: { value: 100, source: 'SEC', source_url: `https://example.invalid/${metric}`, fact_id: 1, reported_on: null },
    },
  };
}

function fixture(): MarginTrendResponse {
  return {
    ticker: 'DEMO', status: 'DERIVADO', unit: 'USD', unit_change: 'pp', as_of: '2026-03-01', note: '',
    series: [{
      date: '2025-12-31', prior_date: '2024-12-31',
      margins: {
        gross_margin: point('gross_profit', 42.5, 2.5),
        operating_margin: point('operating_income', 17.2, -1.2),
        net_margin: point('net_income', 11, 0),
      },
    }],
  };
}

describe('Finanzas: evolución de márgenes', () => {
  it.each([
    ['es', '42,50 %', '+2,50 pp', '-1,20 pp', '0,00 pp'],
    ['en', '42.50 %', '+2.50 pp', '-1.20 pp', '0.00 pp'],
  ] as const)('distingue el porcentaje de la variación en puntos (%s)', (locale, pct, up, down, flat) => {
    render(<MarginTrendPanel data={fixture()} locale={locale} />);
    const [gross, operating, net] = screen.getAllByRole('cell');
    expect(gross).toHaveTextContent(pct);
    expect(gross).toHaveTextContent(up);
    expect(operating).toHaveTextContent(down);
    expect(net).toHaveTextContent(flat);
    expect(net).not.toHaveTextContent('+' + flat);
  });

  it('mantiene una sola tabla y asocia cada enlace con su margen y fecha también al apilar', () => {
    render(<MarginTrendPanel data={fixture()} />);
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader')).toHaveLength(4);
    expect(within(table).getByRole('rowheader')).toHaveTextContent('31 dic 2025');
    const cells = within(table).getAllByRole('cell');
    for (const [index, label] of ['Margen bruto', 'Margen operativo', 'Margen neto'].entries()) {
      const cell = within(cells[index]);
      expect(cell.getByText(label)).toHaveAttribute('aria-hidden', 'true');
      const link = cell.getByRole('link', { name: `SEC, ${label}, 31 dic 2025` });
      const metric = ['gross_profit', 'operating_income', 'net_income'][index];
      expect(link).toHaveAttribute('href', `https://example.invalid/${metric}`);
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    }
    expect(within(table).getAllByRole('link')).toHaveLength(3);
  });

  it('no inventa un signo si la variación redondea a cero', () => {
    const data = fixture();
    data.series[0].margins.operating_margin = point('operating_income', 17.2, -0.0001);
    render(<MarginTrendPanel data={data} />);
    const cell = screen.getAllByRole('cell')[1];
    expect(cell).toHaveTextContent('0,00 pp');
    expect(cell).not.toHaveTextContent('-0,00 pp');
  });

  it('no confunde un margen sin base con la ausencia de cierre previo', () => {
    const data = fixture();
    data.series[0].margins.operating_margin = point('operating_income', 17.2, null);
    data.series[0].margins.net_margin = point('net_income', null, null);
    render(<MarginTrendPanel data={data} />);
    expect(screen.getByRole('rowheader')).toHaveTextContent('Anterior: 31 dic 2024');
    expect(screen.queryByText('Sin ejercicio anterior consecutivo')).not.toBeInTheDocument();
    const [, operating, net] = screen.getAllByRole('cell');
    expect(operating).toHaveTextContent('17,20 %');
    expect(operating).toHaveTextContent('N/D');
    expect(net).toHaveTextContent('N/D');
    expect(net).not.toHaveTextContent('0,00');
    expect(within(net).queryByRole('link')).not.toBeInTheDocument();
  });

  it('explica un salto de ejercicio una vez por cierre, no tres veces más', () => {
    const data = fixture();
    data.series[0].prior_date = null;
    data.series[0].margins = {
      gross_margin: point('gross_profit', 42.5, null),
      operating_margin: point('operating_income', 17.2, null),
      net_margin: point('net_income', 11, null),
    };
    render(<MarginTrendPanel data={data} locale="en" />);
    expect(screen.getByText('No consecutive prior year')).toBeInTheDocument();
    expect(screen.queryByText(/Δ vs prior/)).not.toBeInTheDocument();
  });

  it('rechaza fuentes no HTTPS y conserva la falta de dato, incluso si el cambio no es finito', () => {
    const data = fixture();
    const gross = data.series[0].margins.gross_margin;
    gross.change_pp = Number.NaN;
    gross.evidence!.gross_profit!.source_url = 'http://example.invalid/annual';
    render(<MarginTrendPanel data={data} locale="en" />);
    const cell = screen.getAllByRole('cell')[0];
    expect(within(cell).queryByRole('link')).not.toBeInTheDocument();
    expect(cell).toHaveTextContent('N/A');
    expect(cell).not.toHaveTextContent('N/A pp');
  });

  it('sin cierres calculables muestra la nota localizada, no la prosa cruda del backend', () => {
    render(<MarginTrendPanel data={{ ...fixture(), series: [], note: 'Sin informes' }} />);
    expect(screen.getByText(/Sin márgenes calculables/)).toBeInTheDocument();
    expect(screen.queryByText('Sin informes')).not.toBeInTheDocument();
    expect(screen.getByText(/Margen = beneficio \/ ingresos/)).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });
});
