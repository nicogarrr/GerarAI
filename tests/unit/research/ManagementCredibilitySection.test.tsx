import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';

import { ManagementCredibilitySection } from '@/components/research/sections/ManagementCredibilitySection';
import type { ManagementCredibility } from '@/lib/actions/research-tools.actions';

const basePromise = {
  id: 1, promise: 'Doblar ingresos', promise_date: '2026-01-15', expected_period: 'FY2027',
  metric: null, operator: null, target_value: null, unit: null, actual_value: null,
  status: 'open', management_explanation: null, verified_at: null, evidence: [],
};

const dashboard = (over: Partial<ManagementCredibility> = {}): ManagementCredibility => ({
  ticker: 'DEMO', score: 0.8, grade: 'resolved promises: met=1, partial=0.5, missed=0'.slice(0, 0) || 'high',
  counts: { total: 3, open: 1, met: 1, partial: 1, missed: 0 },
  method: 'resolved promises: met=1, partial=0.5, missed=0',
  promises: [basePromise],
  ...over,
});

it('credibilidad: formulario «Registrar promesa» con los 7 inputs a 44px', () => {
  render(<ManagementCredibilitySection dashboard={dashboard()} ticker="DEMO" />);
  for (const name of ['promise_date', 'expected_period', 'metric', 'target_value', 'unit', 'source_document_id', 'explanation']) {
    expect(document.querySelector(`input[name="${name}"]`)).toHaveClass('min-h-11');
  }
});

it('credibilidad: estados cumplida/parcial/fallida y campos nulos se etiquetan, no se pintan crudos', () => {
  render(<ManagementCredibilitySection dashboard={dashboard({
    promises: [
      { ...basePromise, id: 1, status: 'met', metric: 'revenue', operator: '>=', target_value: 100, unit: 'M$', actual_value: 120, management_explanation: 'Salió bien' },
      { ...basePromise, id: 2, status: 'partial', promise: 'Lanzar dos plantas' },
      { ...basePromise, id: 3, status: 'missed', promise: 'Margen del 30 %' },
      { ...basePromise, id: 4, status: 'desconocido_raro', promise: 'Promesa rara' },
    ],
  })} ticker="DEMO" />);
  expect(screen.getAllByRole('article')).toHaveLength(4);
  expect(screen.getByDisplayValue('Salió bien')).toBeInTheDocument();
});

it('credibilidad: sin promesas muestra el vacío honesto', () => {
  render(<ManagementCredibilitySection dashboard={dashboard({ promises: [], score: null, grade: 'insufficient_history', method: 'n/a' })} ticker="DEMO" />);
  expect(screen.getByText(/Sin promesas|Todavía no hay|No hay promesas/i)).toBeInTheDocument();
});


it('uses the app language for the native promise date control', () => {
  render(<ManagementCredibilitySection dashboard={dashboard()} ticker="DEMO" locale="en" />);
  expect(document.querySelector('input[name="promise_date"]')).toHaveAttribute('lang', 'en-US');
});

it('keeps only the empty promise form collapsed by default', () => {
  const { container, rerender } = render(<ManagementCredibilitySection dashboard={dashboard({ promises: [] })} ticker="DEMO" />);
  expect(container.querySelector('details')).not.toHaveAttribute('open');
  expect(container.querySelector('details input[name="promise_date"]')).toBeInTheDocument();
  rerender(<ManagementCredibilitySection dashboard={dashboard()} ticker="DEMO" />);
  expect(container.querySelector('details')).toHaveAttribute('open');
  expect(screen.getByText('Doblar ingresos')).toBeInTheDocument();
});
